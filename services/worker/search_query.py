"""片段检索的查询构造与响应解析（OP-013 检索）。

三种模式：
- `keyword`：ES `multi_match` + IK 分词（BM25）——**已实现且默认**。
- `semantic`：BGE-M3 查询向量 → ES `knn`（`text_vector`，cosine）——**需真实 embedding provider**。
- `hybrid`：keyword 与 semantic 各取候选，用 **RRF（Reciprocal Rank Fusion）** 在应用侧融合。

能力边界（如实说明，禁止冒充）：
- semantic/hybrid 依赖**真实**语义向量；索引内 `text_vector` 必须与查询向量**同模型同语义空间**
  （`vector_embeddings.model` 记录来源）。规则式词袋向量**不得**用于此处，也不得与 BGE-M3 混比。
- 字段名严格对齐 `services.worker.search_index.SEGMENT_INDEX_MAPPINGS`；只读取 `segment_index` 别名。
- 输出结构对齐 `packages/contracts/openapi.yaml` 的 `SearchHit`。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

# 检索字段与权重：text 为主（^3），标题辅助。字段名来自 SEGMENT_INDEX_MAPPINGS。
SEGMENT_SEARCH_FIELDS: List[str] = ["text^3", "episode_title", "podcast_title"]
SEMANTIC_VECTOR_FIELD = "text_vector"

KEYWORD_REASON = "BM25 关键词命中（IK 分词）"
SEMANTIC_REASON = "BGE-M3 语义召回（cosine）"
HYBRID_REASON = "BM25 + BGE-M3 语义 RRF 融合"

RRF_K = 60
SEARCH_CANDIDATE_LIMIT = 200

_PRE_TAG = "<em>"
_POST_TAG = "</em>"


def jump_url(episode_id: str, start_ms: int) -> str:
    """契约统一格式：`/episode/{episode_id}?t={floor(start_ms/1000)}`。"""
    return f"/episode/{episode_id}?t={int(start_ms or 0) // 1000}"


def _build_filters(
    *,
    podcast_id: Optional[str] = None,
    topic_ids: Optional[List[str]] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> List[Dict]:
    filters: List[Dict] = []
    if podcast_id:
        filters.append({"term": {"podcast_id": podcast_id}})
    if topic_ids:
        filters.append({"terms": {"topic_ids": list(topic_ids)}})
    date_range: Dict[str, str] = {}
    if date_from:
        date_range["gte"] = date_from
    if date_to:
        date_range["lte"] = date_to
    if date_range:
        filters.append({"range": {"published_at": date_range}})
    return filters


def _highlight_block() -> Dict:
    return {
        "fields": {"text": {"fragment_size": 120, "number_of_fragments": 1}},
        "pre_tags": [_PRE_TAG],
        "post_tags": [_POST_TAG],
    }


def build_segment_search_params(
    query: str,
    *,
    size: int,
    page: int,
    podcast_id: Optional[str] = None,
    topic_ids: Optional[List[str]] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    highlight: bool = True,
) -> Dict:
    """keyword 检索参数（BM25）；过滤条件为 `filter` 子句，不打分。"""
    filters = _build_filters(
        podcast_id=podcast_id, topic_ids=topic_ids, date_from=date_from, date_to=date_to
    )
    bool_query: Dict = {
        "must": [
            {
                "multi_match": {
                    "query": query,
                    "fields": SEGMENT_SEARCH_FIELDS,
                    "type": "best_fields",
                }
            }
        ]
    }
    if filters:
        bool_query["filter"] = filters
    params: Dict = {
        "query": {"bool": bool_query},
        "from_": max(0, (page - 1) * size),
        "size": size,
        "track_total_hits": True,
        "sort": [{"_score": "desc"}, {"segment_id": "asc"}],
        "_source": {"excludes": [SEMANTIC_VECTOR_FIELD]},
    }
    if highlight:
        params["highlight"] = _highlight_block()
    return params


def build_knn_search_params(
    query_vector: List[float],
    *,
    size: int,
    num_candidates: Optional[int] = None,
    podcast_id: Optional[str] = None,
    topic_ids: Optional[List[str]] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    exclude_episode_ids: Optional[List[str]] = None,
) -> Dict:
    """semantic 检索参数（ES 顶层 `knn`，`text_vector` cosine）。

    分页调用方固定 `size` 候选窗口，再在应用侧切片，避免页码改变候选集。
    """
    filters = _build_filters(
        podcast_id=podcast_id, topic_ids=topic_ids, date_from=date_from, date_to=date_to
    )
    if exclude_episode_ids:
        filters.append({"bool": {"must_not": {"terms": {"episode_id": exclude_episode_ids}}}})
    knn: Dict = {
        "field": SEMANTIC_VECTOR_FIELD,
        "query_vector": [float(value) for value in query_vector],
        "k": max(1, size),
        "num_candidates": max(100, int(num_candidates or size * 10)),
    }
    if filters:
        knn["filter"] = filters
    return {
        "knn": knn,
        "size": max(1, size),
        "sort": [{"_score": "desc"}, {"segment_id": "asc"}],
        "_source": {"excludes": [SEMANTIC_VECTOR_FIELD]},
    }


def _total_from(hits_block: Dict) -> int:
    total_block = hits_block.get("total")
    if isinstance(total_block, dict):
        return int(total_block.get("value", 0) or 0)
    if isinstance(total_block, int):
        return int(total_block)
    return len(hits_block.get("hits", []) or [])


def _topics_of(source: Dict) -> List[Dict]:
    topic_ids = list(source.get("topic_ids", []) or [])
    topic_names = list(source.get("topics", []) or [])
    topics: List[Dict] = []
    for index, topic_id in enumerate(topic_ids):
        name = topic_names[index] if index < len(topic_names) else topic_id
        topics.append({"id": topic_id, "name": name})
    return topics


def _hit_to_item(hit: Dict) -> Dict:
    source = hit.get("_source", {}) or {}
    fragments = (hit.get("highlight", {}) or {}).get("text") or []
    text = source.get("text", "") or ""
    start_ms = int(source.get("start_ms", 0) or 0)
    episode_id = source.get("episode_id", "") or ""
    return {
        "segment_id": source.get("segment_id", hit.get("_id", "")) or "",
        "episode_id": episode_id,
        "podcast_id": source.get("podcast_id", "") or "",
        "episode_title": source.get("episode_title", "") or "",
        "podcast_title": source.get("podcast_title", "") or "",
        "text": text,
        "highlight": fragments[0] if fragments else text,
        "start_ms": start_ms,
        "end_ms": int(source.get("end_ms", 0) or 0),
        "audio_url": source.get("audio_url", "") or "",
        "jump_url": jump_url(episode_id, start_ms),
        "topics": _topics_of(source),
        "raw_score": hit.get("_score"),
    }


def parse_search_response(response: Dict, *, mode: str = "keyword") -> Dict:
    """把 ES 响应解析为 `{total, took_ms, items:[SearchHit...]}`（仅 keyword/semantic）。"""
    if mode not in ("keyword", "semantic"):
        raise ValueError(f"parse_search_response 仅支持 keyword/semantic，收到 mode={mode!r}")
    hits_block = (response or {}).get("hits", {}) or {}
    items: List[Dict] = []
    for hit in hits_block.get("hits", []) or []:
        item = _hit_to_item(hit)
        score = item.pop("raw_score")
        if mode == "semantic":
            item["scores"] = {"bm25": None, "vector": score, "rrf": None}
            item["reason"] = SEMANTIC_REASON
        else:
            item["scores"] = {"bm25": score, "vector": None, "rrf": None}
            item["reason"] = KEYWORD_REASON
        items.append(item)
    return {
        "total": _total_from(hits_block),
        "took_ms": int((response or {}).get("took", 0) or 0),
        "items": items,
    }


def rrf_fuse(
    keyword_items: List[Dict], semantic_items: List[Dict], *, k: int = RRF_K
) -> List[Dict]:
    """RRF 融合 keyword 与 semantic 结果（按 `segment_id` 归并，按 RRF 降序）。

    每个 `SearchHit.scores` 分别保留 keyword 的 `bm25`、semantic 的 `vector`，并写入融合分 `rrf`。
    """
    merged: Dict[str, Dict] = {}

    def _entry(segment_id: str) -> Dict:
        return merged.setdefault(segment_id, {"kw": None, "sm": None, "kw_rank": None, "sm_rank": None})

    for rank, item in enumerate(keyword_items):
        entry = _entry(item["segment_id"])
        entry["kw"] = item
        entry["kw_rank"] = rank
    for rank, item in enumerate(semantic_items):
        entry = _entry(item["segment_id"])
        entry["sm"] = item
        entry["sm_rank"] = rank

    results: List[Dict] = []
    for entry in merged.values():
        kw_item = entry["kw"]
        sm_item = entry["sm"]
        base = dict(kw_item if kw_item is not None else sm_item)
        rrf = 0.0
        if entry["kw_rank"] is not None:
            rrf += 1.0 / (k + entry["kw_rank"] + 1)
        if entry["sm_rank"] is not None:
            rrf += 1.0 / (k + entry["sm_rank"] + 1)
        base["scores"] = {
            "bm25": kw_item["scores"]["bm25"] if kw_item else None,
            "vector": sm_item["scores"]["vector"] if sm_item else None,
            "rrf": rrf,
        }
        base["reason"] = HYBRID_REASON
        if kw_item is not None and kw_item.get("highlight"):
            base["highlight"] = kw_item["highlight"]
        base.pop("raw_score", None)
        results.append(base)
    results.sort(key=lambda item: (-item["scores"]["rrf"], item["segment_id"]))
    return results

def primary_score(item: Dict) -> Optional[float]:
    """片段相关度主分数：优先 `rrf`，其次 `vector`，再次 `bm25`。"""
    scores = item.get("scores") or {}
    for key in ("rrf", "vector", "bm25"):
        value = scores.get(key)
        if value is not None:
            return float(value)
    return None


def group_by_episode(items: List[Dict], *, max_hits: int = 3) -> List[Dict]:
    """把（已按相关度排序的）片段按 episode 聚合成分组（契约 `EpisodeGroup`）。

    - 组顺序 = 组内最佳片段在 `items` 中的首次出现顺序（即相关度降序，跨 mode 可比）；
    - 每组保留 `max_hits` 个最相关片段（含 `jump_url`/`start_ms`/`scores`），并给出 `best_hit`/`max_score`。
    """
    groups: Dict[str, Dict] = {}
    order: List[str] = []
    for item in items:
        episode_id = item.get("episode_id") or ""
        group = groups.get(episode_id)
        if group is None:
            group = {
                "episode_id": episode_id,
                "episode_title": item.get("episode_title", ""),
                "podcast_id": item.get("podcast_id", ""),
                "podcast_title": item.get("podcast_title", ""),
                "hit_count": 0,
                "max_score": primary_score(item) or 0.0,
                "best_hit": item,
                "hits": [],
            }
            groups[episode_id] = group
            order.append(episode_id)
        group["hit_count"] += 1
        if len(group["hits"]) < max_hits:
            group["hits"].append(item)
    return [groups[episode_id] for episode_id in order]
