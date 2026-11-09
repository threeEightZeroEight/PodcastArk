"""Content-based cold-start recommendations from actual segment vectors.

No user profiles, listens, or popularity scores are fabricated. The semantic
search service returns candidates; we deduplicate episodes and diversify across
podcasts when possible. Scores are the search backend's vector scores, not calibrated probabilities.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Dict, Iterable, List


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


def recommendation_items(
    hits: List[Dict],
    interests: List[str],
    limit: int,
    *,
    exclude_episode_ids: set[str] | None = None,
    recent_titles: List[str] | None = None,
    recent_searches: List[str] | None = None,
) -> List[Dict]:
    """Prefer one strong segment per episode; avoid one podcast monopolizing.

    The score is the backend vector score, not a calibrated relevance
    probability. Tie-breaking and second-pass filling make results stable.
    """
    excluded = exclude_episode_ids or set()
    ranked: List[tuple[float, Dict]] = []
    for hit in hits:
        episode_id = str(hit.get("episode_id") or "")
        segment_id = str(hit.get("segment_id") or "")
        raw_score = (hit.get("scores") or {}).get("vector")
        if not episode_id or not segment_id or raw_score is None:
            continue
        if episode_id in excluded:
            continue
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(score):
            continue
        ranked.append((score, hit))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["episode_id"], pair[1]["segment_id"]))

    # Keep best scoring segment for each episode.
    unique: List[tuple[float, Dict]] = []
    seen_episodes: set[str] = set()
    for score, hit in ranked:
        ep_id = hit["episode_id"]
        if ep_id in seen_episodes:
            continue
        seen_episodes.add(ep_id)
        unique.append((score, hit))

    available_podcasts = {hit.get("podcast_id") or hit["episode_id"] for _, hit in unique}
    per_podcast_cap = max(1, math.ceil(limit / 2)) if len(available_podcasts) > 1 else limit
    selected: List[tuple[float, Dict]] = []
    selected_eps: set[str] = set()
    counts: Counter[str] = Counter()
    for score, hit in unique:
        podcast = hit.get("podcast_id") or hit["episode_id"]
        if counts[podcast] >= per_podcast_cap:
            continue
        selected.append((score, hit))
        selected_eps.add(hit["episode_id"])
        counts[podcast] += 1
        if len(selected) >= limit:
            break
    # Fill remaining slots with strong candidates if diversity cap was too strict.
    for score, hit in unique:
        if len(selected) >= limit:
            break
        if hit["episode_id"] not in selected_eps:
            selected.append((score, hit))
            selected_eps.add(hit["episode_id"])

    labels = "、".join(interests)
    recent_searches = [item for item in (recent_searches or []) if item][:5]
    recent_titles = [item for item in (recent_titles or []) if item][:3]
    reasons: List[str] = []
    if labels:
        reasons.append(f"你选择的兴趣“{labels}”")
    if recent_searches:
        reasons.append(f"最近搜索“{'、'.join(recent_searches)}”")
    if recent_titles:
        reasons.append(f"最近收听《{'》《'.join(recent_titles)}》")
    reason = f"与{'、'.join(reasons)}语义相关（内容推荐，基于向量，不伪造行为画像）"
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
        for score, hit in selected
    ]
