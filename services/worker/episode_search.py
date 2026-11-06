"""BM25 episode metadata search (works before transcription completes).

No text_vector is required, only the episode_index alias populated by the
metadata-first Kafka event or the full restore process.
"""
from __future__ import annotations

from typing import Dict, Optional

EPISODE_SEARCH_FIELDS = ["title^4", "description^2", "author", "category"]


def build_episode_search_params(
    query: str, *, page: int = 1, size: int = 20,
    podcast_id: Optional[str] = None,
    date_from: Optional[str] = None, date_to: Optional[str] = None,
) -> Dict:
    filters: list[Dict] = []
    if podcast_id:
        filters.append({"term": {"podcast_id": podcast_id}})
    bounds = {}
    if date_from:
        bounds["gte"] = date_from
    if date_to:
        bounds["lte"] = date_to
    if bounds:
        filters.append({"range": {"published_at": bounds}})
    body = {
        "must": [{
            "multi_match": {
                "query": query, "fields": EPISODE_SEARCH_FIELDS,
                "type": "best_fields",
            },
        }],
    }
    if filters:
        body["filter"] = filters
    return {
        "query": {"bool": body},
        "size": size,
        "from_": (page - 1) * size,
        "track_total_hits": True,
        "sort": [{"_score": "desc"}, {"episode_id": "asc"}],
    }


def parse_episode_search_response(raw: Dict, *, query: str, page: int, size: int) -> Dict:
    block = (raw or {}).get("hits", {}) or {}
    total = block.get("total", 0)
    if isinstance(total, dict):
        total_is_exact = total.get("relation", "eq") == "eq"
        total = int(total.get("value") or 0)
    else:
        total_is_exact = True
        total = int(total or 0)
    items = []
    for hit in block.get("hits", []) or []:
        doc = hit.get("_source") or {}
        episode_id = str(doc.get("episode_id") or hit.get("_id") or "")
        if not episode_id:
            continue
        items.append({
            "episode_id": episode_id,
            "podcast_id": doc.get("podcast_id") or "",
            "title": doc.get("title") or "",
            "description": doc.get("description") or "",
            "author": doc.get("author"),
            "category": doc.get("category"),
            "published_at": doc.get("published_at"),
            "duration_sec": doc.get("duration_sec"),
            "audio_url": doc.get("audio_url"),
            "jump_url": f"/episode/{episode_id}",
            "bm25_score": hit.get("_score"),
        })
    return {
        "query": query,
        "mode": "metadata",
        "total": total,
        "total_is_exact": total_is_exact,
        "took_ms": int((raw or {}).get("took") or 0),
        "page": page,
        "page_size": size,
        "has_next": page * size < total,
        "items": items,
    }
