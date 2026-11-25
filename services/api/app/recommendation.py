"""Content recommendations from manual interests and recent browser activity."""
from __future__ import annotations

import math
import struct
from collections import Counter
from typing import Dict, Iterable, List

from sqlalchemy import text
from sqlalchemy.orm import Session

from packages.contracts.models import ListenActivity, RecommendationActivity, SearchActivity
from services.worker.bge_embedder import DEFAULT_DIM

LISTEN_WINDOW_MS = 10_000


def recent_activities(activity: list[RecommendationActivity]) -> list[RecommendationActivity]:
    """Keep up to three distinct searches and listens, newest first."""
    recent: list[RecommendationActivity] = []
    seen: set[tuple[str, str]] = set()
    counts: Counter[str] = Counter()
    for entry in activity:
        key = entry.query.casefold() if isinstance(entry, SearchActivity) else entry.episode_id
        identity = (entry.kind, key)
        if counts[entry.kind] < 3 and identity not in seen:
            recent.append(entry)
            seen.add(identity)
            counts[entry.kind] += 1
    return recent


def listening_vector(session: Session, activity: ListenActivity, model: str) -> tuple[str, list[float]] | None:
    position = activity.position_ms
    window_start = max(0, position - LISTEN_WINDOW_MS)
    rows = session.execute(text(
        "SELECT e.title, s.start_ms, s.end_ms, v.embedding FROM segments s "
        "JOIN episodes e ON e.id = s.episode_id "
        "JOIN vector_embeddings v ON v.ref_id = s.id AND v.kind = 'SEGMENT' "
        "WHERE s.episode_id = :episode AND s.start_ms < :position AND s.end_ms > :window_start "
        "AND v.dim = :dim AND v.model = :model "
        "ORDER BY s.start_ms DESC, s.id LIMIT 8"
    ), {"episode": activity.episode_id, "position": position, "window_start": window_start,
        "dim": DEFAULT_DIM, "model": model}).all()

    # Short ASR segments can end with filler words. Weight each by how much was played.
    total = 0
    combined = [0.0] * DEFAULT_DIM
    for row in rows:
        overlap = min(position, row.end_ms) - max(window_start, row.start_ms)
        if overlap <= 0 or len(row.embedding) != 4 * DEFAULT_DIM:
            continue
        vector = struct.unpack(f"<{DEFAULT_DIM}f", row.embedding)
        if not all(map(math.isfinite, vector)) or not any(vector):
            continue
        for index, value in enumerate(vector):
            combined[index] += overlap * value
        total += overlap
    if not total or not any(combined):
        return None
    return rows[0].title, [value / total for value in combined]


def normalize_interests(values: Iterable[str]) -> List[str]:
    unique: List[str] = []
    keys: set[str] = set()
    for value in values:
        label = (value or "").strip()
        if not label:
            continue
        key = label.casefold()
        if key not in keys:
            keys.add(key)
            unique.append(label)
    if not unique or len(unique) > 8 or any(len(label) > 100 for label in unique):
        raise ValueError("interests must have 1–8 non-empty tags of at most 100 characters")
    return unique


RankedHit = tuple[float, Dict, str]


def _ranked_hits(hits: Iterable[Dict], reason: str, *, weight: float = 1.0, floor: float | None = None) -> list[RankedHit]:
    ranked: list[RankedHit] = []
    for hit in hits:
        episode_id = str(hit.get("episode_id") or "")
        segment_id = str(hit.get("segment_id") or "")
        raw_score = (hit.get("scores") or {}).get("vector")
        if not episode_id or not segment_id or raw_score is None:
            continue
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(score) or (floor is not None and score < floor):
            continue
        ranked.append((weight * (score - (floor or 0.0)), hit, reason))
    return ranked


def _select_items(ranked: list[RankedHit], limit: int) -> List[Dict]:
    """Prefer one strong segment per episode and diversify across podcasts."""
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["episode_id"], pair[1]["segment_id"]))

    # Keep best scoring segment for each episode.
    unique: list[RankedHit] = []
    seen_episodes: set[str] = set()
    for candidate in ranked:
        _, hit, _ = candidate
        ep_id = hit["episode_id"]
        if ep_id in seen_episodes:
            continue
        seen_episodes.add(ep_id)
        unique.append(candidate)

    available_podcasts = {hit.get("podcast_id") or hit["episode_id"] for _, hit, _ in unique}
    per_podcast_cap = max(1, math.ceil(limit / 2)) if len(available_podcasts) > 1 else limit
    selected: list[RankedHit] = []
    selected_eps: set[str] = set()
    counts: Counter[str] = Counter()
    for candidate in unique:
        _, hit, _ = candidate
        podcast = hit.get("podcast_id") or hit["episode_id"]
        if counts[podcast] >= per_podcast_cap:
            continue
        selected.append(candidate)
        selected_eps.add(hit["episode_id"])
        counts[podcast] += 1
        if len(selected) >= limit:
            break
    # Fill remaining slots with strong candidates if diversity cap was too strict.
    for candidate in unique:
        _, hit, _ = candidate
        if len(selected) >= limit:
            break
        if hit["episode_id"] not in selected_eps:
            selected.append(candidate)
            selected_eps.add(hit["episode_id"])

    return [
        {
            "item_type": "SEGMENT",
            "episode_id": hit["episode_id"],
            "segment_id": hit["segment_id"],
            "title": hit.get("episode_title") or "播客片段",
            "reason": reason,
            "score": round(score, 6),
            "start_ms": hit.get("start_ms"),
            "end_ms": hit.get("end_ms"),
            "jump_url": hit.get("jump_url"),
        }
        for score, hit, reason in selected
    ]


def interest_reason(interests: list[str]) -> str:
    return f"与你选择的兴趣“{'、'.join(interests)}”语义相关（内容推荐，非历史行为）"


def recommendation_items(hits: List[Dict], interests: List[str], limit: int) -> List[Dict]:
    return _select_items(_ranked_hits(hits, interest_reason(interests)), limit)


def history_recommendation_items(
    matches: Iterable[tuple[list[Dict], float, str]], listened: set[str], limit: int,
) -> list[Dict]:
    ranked: list[RankedHit] = []
    # ES cosine scores are scaled to [0, 1]. A floor of 0.72 requires cosine >= 0.44.
    for hits, weight, reason in matches:
        unheard = (hit for hit in hits if hit.get("episode_id") not in listened)
        ranked.extend(_ranked_hits(unheard, reason, weight=weight, floor=0.72))
    return _select_items(ranked, limit)
