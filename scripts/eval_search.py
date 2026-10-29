"""真实检索质量评测（小型、可解释）。

对 `scripts/eval/queries.json` 的查询分别跑 keyword / semantic / hybrid，记录 Top-K、命中片段、
排序（MRR）、召回与延迟。**cosine 相似度不是准确率**；样本仅 1 集 17 段，指标仅供回归对照，不具统计意义。

用法：
  python scripts/eval_search.py                        # 进程内 TestClient（需 ES_URL、EMBEDDING_PROVIDER=bge-m3）
  python scripts/eval_search.py --api-url http://127.0.0.1:8000
  python scripts/eval_search.py --top-k 5 --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEFAULT_QUERIES = Path(__file__).resolve().parent / "eval" / "queries.json"


def _load_env_file(path: str = ".env") -> None:
    """把 `.env` 注入进程环境（仅 `setdefault`，不打印任何值/密钥）。"""
    fp = Path(path)
    if not fp.exists():
        return
    for line in fp.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if text and not text.startswith("#") and "=" in text:
            key, value = text.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _make_get(api_url: Optional[str]):
    if api_url:
        import httpx

        base = api_url.rstrip("/")

        def get(path: str, **params):
            response = httpx.get(f"{base}{path}", params=params or None, timeout=30)
            return response.json()

        return get
    from fastapi.testclient import TestClient

    from services.api.app import main as api_main

    client = TestClient(api_main.app)

    def get(path: str, **params):
        return client.get(path, params=params or None).json()

    return get


def _seg(segment_id: str) -> str:
    return segment_id.split("_")[-1]


def _evaluate(get, spec: Dict, top_k: int) -> Dict:
    resp = get("/search", q=spec["query"], mode=spec["mode"], top_k=top_k)
    items = resp.get("items", []) if isinstance(resp, dict) else []
    ranked = [_seg(item["segment_id"]) for item in items]
    relevant = set(spec.get("relevant") or [])
    first = next((idx + 1 for idx, seg in enumerate(ranked) if seg in relevant), None)
    return {
        "id": spec["id"],
        "mode": spec["mode"],
        "query": spec["query"],
        "ranked": ranked,
        "relevant": sorted(relevant),
        "first_relevant_rank": first,
        "hit": first is not None,
        "recall": (len(set(ranked) & relevant) / len(relevant)) if relevant else None,
        "rr": (1.0 / first) if first else 0.0,
        "took_ms": resp.get("took_ms"),
        "total": resp.get("total"),
        "status": resp.get("mode") if isinstance(resp, dict) else None,
    }


def _summarize(results: List[Dict]) -> Dict:
    by_mode: Dict[str, List[Dict]] = {}
    for row in results:
        if row["relevant"]:  # 仅统计有正标注的查询
            by_mode.setdefault(row["mode"], []).append(row)
    summary = {}
    for mode, rows in by_mode.items():
        latencies = [r["took_ms"] for r in rows if isinstance(r["took_ms"], (int, float))]
        summary[mode] = {
            "n": len(rows),
            "hit_rate": round(sum(1 for r in rows if r["hit"]) / len(rows), 3),
            "mrr": round(sum(r["rr"] for r in rows) / len(rows), 3),
            "recall@k": round(sum(r["recall"] for r in rows) / len(rows), 3),
            "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        }
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="eval_search", description=__doc__)
    parser.add_argument("--queries", default=str(DEFAULT_QUERIES))
    parser.add_argument("--api-url", default=os.environ.get("PODCASTARK_API_URL") or None)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    _load_env_file()
    os.environ.setdefault("ES_URL", "http://127.0.0.1:9200")

    data = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    specs = data["queries"]
    get = _make_get(args.api_url)

    results: List[Dict] = []
    for spec in specs:
        try:
            results.append(_evaluate(get, spec, args.top_k))
        except Exception as exc:  # noqa: BLE001
            results.append(
                {"id": spec["id"], "mode": spec["mode"], "query": spec["query"],
                 "ranked": [], "relevant": sorted(spec.get("relevant") or []),
                 "first_relevant_rank": None, "hit": False, "recall": None, "rr": 0.0,
                 "took_ms": None, "total": None, "error": f"{type(exc).__name__}: {exc}"}
            )

    summary = _summarize(results)
    payload = {"meta": data.get("_meta", {}), "top_k": args.top_k, "results": results, "summary": summary}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"episode={data.get('_meta', {}).get('episode_id')}  top_k={args.top_k}")
    print("-" * 96)
    for row in results:
        rank = row.get("first_relevant_rank")
        mark = ("hit@" + str(rank)) if rank else ("no-hit" if row["relevant"] else "no-label")
        err = f"  ERROR={row['error']}" if row.get("error") else ""
        print(f"[{row['mode']:<8}] {row['id']:<18} {mark:<8} "
              f"ranked={row['ranked']} relevant={row['relevant']} took_ms={row['took_ms']}{err}")
    print("-" * 96)
    print("summary（仅含正标注查询；小样本，不代表统计意义）:")
    for mode, stats in summary.items():
        print(f"  {mode:<8} n={stats['n']} hit_rate={stats['hit_rate']} "
              f"MRR={stats['mrr']} recall@k={stats['recall@k']} avg_latency_ms={stats['avg_latency_ms']}")
    print("-" * 96)
    print("限制: " + str(data.get("_meta", {}).get("limitations", "")))
    print("说明: semantic 的 total 为候选上限近似（ES knn 无深度分页）；cosine 相似度不是准确率。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())