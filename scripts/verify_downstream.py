"""Read-only acceptance checks for restored data, three search modes and citations."""
from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import parse_qs, quote, urlparse

import httpx


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def get(client: httpx.Client, path: str, **params) -> dict:
    response = client.get(path, params=params or None)
    response.raise_for_status()
    body = response.json()
    require(isinstance(body, dict), f"{path}: expected JSON object")
    return body


def validate_jump(item: dict) -> None:
    require(0 <= item["start_ms"] <= item["end_ms"], "invalid timestamp range")
    path = urlparse(item["jump_url"])
    require(not path.scheme and not path.netloc and path.path == f"/episode/{item['episode_id']}", "citation source mismatch")
    require(parse_qs(path.query).get("t") == [str(item["start_ms"] // 1000)], "jump timestamp mismatch")


def verify(api: httpx.Client, es: httpx.Client, query: str = "Python") -> dict:
    checks = []
    search_episodes = []

    def check(name, action):
        try:
            details = action()
            checks.append({"name": name, "ok": True, "details": details})
        except Exception as exc:
            checks.append({"name": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"})

    def health():
        body = get(api, "health")
        require(body.get("status") == "ok", "API database health is degraded")
        return body
    check("api_database", health)

    def coverage():
        episodes = get(es, "episode_index/_count")["count"]
        segments = get(es, "segment_index/_count")["count"]
        response = es.post("segment_index/_count", json={"query": {"exists": {"field": "text_vector"}}})
        response.raise_for_status()
        vectors = response.json()["count"]
        require(episodes > 0 and segments > 0, "restored indexes are empty")
        require(vectors == segments, f"incomplete vector coverage: {vectors}/{segments}")
        return {"episodes": episodes, "segments": segments, "with_vectors": vectors}
    check("index_vector_coverage", coverage)

    def search(mode):
        body = get(api, "search", q=query, mode=mode, top_k=5)
        require(body.get("mode") == mode and bool(body.get("items")), f"no real {mode} results")
        for item in body["items"]:
            validate_jump(item)
            require(bool(item["text"]) and bool(item["reason"]), "missing source text or reason")
        search_episodes.append(body["items"][0]["episode_id"])
        if mode != "keyword":
            require(body.get("total_is_exact") is False, "candidate total must be labeled approximate")
        return {"hits": len(body["items"]), "first_segment": body["items"][0]["segment_id"]}
    for mode in ("keyword", "semantic", "hybrid"):
        check(f"search_{mode}", lambda mode=mode: search(mode))

    def metadata():
        body = get(api, "search/episodes", q=query)
        require(body.get("mode") == "metadata" and bool(body.get("items")), "no metadata results")
        return {"matches": body["total"]}
    check("metadata_search", metadata)

    def transcript():
        candidates = list(dict.fromkeys(search_episodes))
        if not candidates:
            candidates = [get(api, "episodes", status="INDEXED", limit=1)["items"][0]["id"]]
        selected = []
        for episode in candidates:
            path = f"episodes/{quote(episode, safe='')}/transcript"
            first = get(api, path, limit=2)
            selected.append((first["total"], episode, path, first))
            if first["total"] > 500:
                break
        _, episode, path, first = max(selected, key=lambda item: item[0])
        require(first["total"] > 0 and bool(first["segments"]), "missing real transcript")
        tail = get(api, path, limit=2, offset=max(0, first["total"] - 2))
        last = tail["segments"][-1]
        located = get(api, path, limit=2, around_ms=last["start_ms"])
        require(any(item["segment_id"] == last["segment_id"] for item in located["segments"]), "late timestamp page does not contain the cited segment")
        require(len(located["segments"]) <= 2, "timestamp lookup downloaded an unbounded transcript")
        return {"episode": episode, "segments": first["total"], "late_page_offset": located["offset"],
                "covers_more_than_500_segments": first["total"] > 500}
    check("transcript_timestamp_page", transcript)

    def recommendation():
        body = get(api, "recommendations/home", interests=query, limit=5)
        require(bool(body.get("sections")), "no recommendation sections")
        items = body["sections"][0]["items"]
        require(bool(items), "no interest-based recommendations")
        require(len({item["episode_id"] for item in items}) == len(items), "duplicate episodes in recommendations")
        for item in items:
            validate_jump(item)
            require(bool(item["reason"]), "missing recommendation explanation")
        return {"items": len(items), "section": body["sections"][0]["type"]}
    check("interest_recommendation", recommendation)

    def opinions():
        topic = get(api, "topics")["items"][0]["id"]
        body = get(api, f"topics/{quote(topic, safe='')}/opinions", proposition=f"{query} helps developers build maintainable software")
        candidates = body.get("candidate_evidence", [])
        require(candidates or body.get("insufficient_evidence") is True, "no evidence without an insufficiency explanation")
        for item in candidates:
            validate_jump(item)
            page = get(api, f"episodes/{quote(item['episode_id'], safe='')}/transcript", around_ms=item["start_ms"])
            source = next((segment for segment in page["segments"] if segment["segment_id"] == item["segment_id"]), None)
            require(source is not None, "quoted segment cannot be retrieved")
            require(" ".join(item["evidence_text"].split()).casefold() in " ".join(source["text"].split()).casefold(), "quotation differs from transcript")
        if len({item["podcast_id"] for item in candidates}) < 2:
            require(body.get("insufficient_evidence") is True, "one podcast must not be presented as a cross-podcast comparison")
        return {"topic": topic, "verified_candidates": len(candidates), "insufficient_evidence": body.get("insufficient_evidence")}
    check("proposition_sources", opinions)

    check("admin_stats", lambda: get(api, "admin/stats"))
    return {"profile": "downstream", "query": query, "ok": all(item["ok"] for item in checks), "checks": checks}


def main(argv=None) -> int:
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--es-url", default="http://127.0.0.1:9200")
    parser.add_argument("--query", default="Python")
    args = parser.parse_args(argv)
    with httpx.Client(base_url=args.api_url.rstrip('/') + '/', timeout=120) as api, \
            httpx.Client(base_url=args.es_url.rstrip('/') + '/', timeout=30) as es:
        report = verify(api, es, args.query)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
