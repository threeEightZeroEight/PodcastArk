"""Evaluate all search modes on the SAME labeled queries with full segment IDs.

The bundled labels cover one historical episode only. They are useful for
regressions, not a statistically valid estimate of whole-corpus relevance.
Every mode gets identical queries and relevance labels; no substring matching.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEFAULT_QUERIES = Path(__file__).resolve().parent / "eval" / "queries.json"
SEARCH_MODES = ("keyword", "semantic", "hybrid")


def _load_env_file(path: str = ".env") -> None:
    fp = Path(path)
    if not fp.exists():
        return
    for line in fp.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#") and "=" in entry:
            key, value = entry.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _make_get(api_url: Optional[str]):
    if api_url:
        import httpx

        base = api_url.rstrip("/")

        def get(path: str, **params):
            response = httpx.get(f"{base}{path}", params=params or None, timeout=120)
            response.raise_for_status()
            return response.json()

        return get

    from fastapi.testclient import TestClient
    from services.api.app import main as api_main

    client = TestClient(api_main.app)

    def get(path: str, **params):
        response = client.get(path, params=params or None)
        response.raise_for_status()
        return response.json()

    return get


def _relevant_ids(labels: Sequence[str], episode_id: Optional[str]) -> set[str]:
    """Expand old segN labels ONLY with the explicitly named source episode."""
    relevant: set[str] = set()
    for label in labels:
        if not isinstance(label, str) or not label:
            raise ValueError("relevant labels must be non-empty segment IDs")
        if re.fullmatch(r"seg[0-9]+", label):
            if not episode_id:
                raise ValueError("legacy segN label requires _meta.episode_id")
            label = f"{episode_id}_{label}"
        relevant.add(label)
    return relevant


def _ndcg_at_k(ranked: List[str], relevant: set[str], k: int) -> Optional[float]:
    if not relevant:
        return None
    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, sid in enumerate(ranked[:k], start=1)
        if sid in relevant
    )
    ideal = sum(
        1.0 / math.log2(rank + 1)
        for rank in range(1, min(len(relevant), k) + 1)
    )
    return dcg / ideal if ideal else 0.0


def _evaluate(
    get, spec: Dict, top_k: int, *,
    mode: Optional[str] = None, episode_id: Optional[str] = None,
) -> Dict:
    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    selected = mode or spec.get("mode")
    if selected not in SEARCH_MODES:
        raise ValueError(f"unsupported mode: {selected}")
    started = perf_counter()
    resp = get("/search", q=spec["query"], mode=selected, top_k=top_k)
    elapsed_ms = round((perf_counter() - started) * 1000, 2)
    if not isinstance(resp, dict) or resp.get("mode") != selected or not isinstance(resp.get("items"), list):
        raise ValueError(f"invalid search response for {selected}: missing mode/items")
    ranked = [hit["segment_id"] for hit in resp["items"]]
    if len(ranked) != len(set(ranked)):
        raise ValueError(f"search returned duplicate segment IDs for {selected}")
    relevant = _relevant_ids(spec.get("relevant") or [], episode_id)
    first = next((idx + 1 for idx, sid in enumerate(ranked) if sid in relevant), None)
    recall = len(set(ranked[:top_k]) & relevant) / len(relevant) if relevant else None
    return {
        "id": spec["id"], "mode": selected, "query": spec["query"],
        "ranked": ranked, "relevant": sorted(relevant),
        "first_relevant_rank": first, "hit": first is not None,
        "recall": recall, "rr": (1.0 / first) if first else 0.0,
        "ndcg": _ndcg_at_k(ranked, relevant, top_k),
        "took_ms": elapsed_ms, "es_took_ms": resp.get("took_ms"), "total": resp.get("total"),
        "status": resp.get("mode"),
    }


def _validate_corpus_labels(get, data: Dict) -> None:
    """Verify labeled IDs exist in the current database transcript before scoring.

    This checks DB availability, not ES index completeness; callers must still
    verify their active search index matches the handover dataset.
    """
    meta = data.get("_meta") or {}
    episode_id = meta.get("episode_id")
    if not episode_id:
        raise ValueError("evaluation dataset requires _meta.episode_id")
    labels = set().union(*(
        _relevant_ids(spec.get("relevant") or [], episode_id)
        for spec in data["queries"]
    ))
    offset = 0
    available: set[str] = set()
    while True:
        payload = get(
            f"/episodes/{episode_id}/transcript", limit=5000, offset=offset
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("segments"), list):
            raise ValueError("cannot verify labels: invalid transcript response")
        segments = payload["segments"]
        available.update(segment["segment_id"] for segment in segments)
        if not payload.get("has_next", False):
            break
        if not segments:
            raise ValueError("cannot verify labels: empty transcript page with has_next")
        offset += len(segments)
    missing = sorted(labels - available)
    if missing:
        raise ValueError(
            f"{len(missing)} labeled IDs absent from current transcript: "
            + ", ".join(missing[:8])
        )


def _evaluate_all_modes(get, data: Dict, top_k: int) -> List[Dict]:
    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    episode_id = (data.get("_meta") or {}).get("episode_id")
    results: List[Dict] = []
    for spec in data["queries"]:
        labels = _relevant_ids(spec.get("relevant") or [], episode_id)
        for mode in SEARCH_MODES:
            try:
                results.append(_evaluate(
                    get, spec, top_k, mode=mode, episode_id=episode_id
                ))
            except Exception as exc:
                results.append({
                    "id": spec["id"], "mode": mode, "query": spec["query"],
                    "ranked": [], "relevant": sorted(labels),
                    "first_relevant_rank": None, "hit": False,
                    "recall": None, "rr": None, "ndcg": None,
                    "took_ms": None, "total": None,
                    "error": f"{type(exc).__name__}: {exc}",
                })
    return results


def _summarize(results: List[Dict]) -> Dict:
    summary = {}
    for mode in SEARCH_MODES:
        candidates = [r for r in results if r["mode"] == mode]
        failed = [r for r in candidates if "error" in r]
        # Negative/unlabeled queries are not positive-relevance quality data.
        rows = [r for r in candidates if "error" not in r and r["relevant"]]
        latencies = [r["took_ms"] for r in rows if isinstance(r["took_ms"], (int, float))]
        summary[mode] = {
            "n": len(rows), "failed": len(failed),
            "hit_rate": round(sum(bool(r["hit"]) for r in rows) / len(rows), 3) if rows else None,
            "mrr": round(sum(r["rr"] for r in rows) / len(rows), 3) if rows else None,
            "recall@k": round(sum(r["recall"] for r in rows) / len(rows), 3) if rows else None,
            "ndcg@k": round(sum(r["ndcg"] for r in rows) / len(rows), 3) if rows else None,
            "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        }
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="eval_search", description=__doc__)
    parser.add_argument("--queries", default=str(DEFAULT_QUERIES))
    parser.add_argument("--api-url", default=os.environ.get("PODCASTARK_API_URL") or None)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.top_k < 1 or args.top_k > 100:
        parser.error("--top-k must be between 1 and 100")

    _load_env_file()
    os.environ.setdefault("ES_URL", "http://127.0.0.1:9200")
    data = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    get = _make_get(args.api_url)

    _validate_corpus_labels(get, data)
    results = _evaluate_all_modes(get, data, args.top_k)
    summary = _summarize(results)
    payload = {"meta": data.get("_meta", {}), "top_k": args.top_k,
               "results": results, "summary": summary}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"episode={data.get('_meta', {}).get('episode_id')} top_k={args.top_k}")
        for row in results:
            error = f" ERROR={row['error']}" if row.get("error") else ""
            print(f"[{row['mode']:<8}] {row['id']:<18} rank={row['first_relevant_rank']} "
                  f"recall={row['recall']} nDCG={row['ndcg']}{error}")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print("LIMITATION: labels cover only one episode. Unlabeled hits may be relevant; "
              "do not treat these numbers as whole-corpus quality.")
    return 1 if any("error" in r for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
