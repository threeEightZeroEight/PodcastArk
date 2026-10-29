"""片段检索的查询构造与响应解析（OP-013 检索）。

能力边界（**如实说明，禁止冒充**）：
- 本模块只实现 `keyword` 检索（ES `multi_match` + IK 分词，BM25 打分）。
- `semantic`/`hybrid` 需要**真实 embedding provider** 生成查询向量；当前仅有规则式
  词袋向量（`RuleEmbeddingProvider`，非语义模型），故**不在此实现、不冒充**，
  由 API 层显式拒绝（HTTP 501）。
- 字段名严格对齐 `services.worker.search_index.SEGMENT_INDEX_MAPPINGS`；只读取
  `segment_index` 别名，不新增业务字段。
- 输出结构对齐 `packages/contracts/openapi.yaml` 的 `SearchHit`。
"""
from __future__ import annotations

from typing import Dict, List, Optional

# 检索字段与权重：text 为主（^3），标题辅助。字段名来自 SEGMENT_INDEX_MAPPINGS。
SEGMENT_SEARCH_FIELDS: List[str] = ["text^3", "episode_title", "podcast_title"]

KEYWORD_REASON = "BM25 关键词命中（IK 分词）"

_PRE_TAG = "<em>"
_POST_TAG = "</em>"


def jump_url(episode_id: str, start_ms: int) -> str:
    """契约统一格式：`/episode/{episode_id}?t={floor(start_ms/1000)}`。"""
    return f"/episode/{episode_id}?t={int(start_ms or 0) // 1000}"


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
    """构造 ES `search` 参数（直接 `**params` 传给 elasticsearch 客户端）。

    仅做 keyword（BM25）检索；过滤条件为可选 `filter` 子句，不打分。
    """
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
    }
    if highlight:
        params["highlight"] = {
            "fields": {"text": {"fragment_size": 120, "number_of_fragments": 1}},
            "pre_tags": [_PRE_TAG],
            "post_tags": [_POST_TAG],
        }
    return params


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


def parse_search_response(response: Dict) -> Dict:
    """把 ES 响应解析为 `{total, took_ms, items:[SearchHit...]}`。"""
    hits_block = (response or {}).get("hits", {}) or {}
    items: List[Dict] = []
    for hit in hits_block.get("hits", []) or []:
        source = hit.get("_source", {}) or {}
        fragments = (hit.get("highlight", {}) or {}).get("text") or []
        text = source.get("text", "") or ""
        start_ms = int(source.get("start_ms", 0) or 0)
        episode_id = source.get("episode_id", "") or ""
        items.append(
            {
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
                "scores": {"bm25": hit.get("_score"), "vector": None, "rrf": None},
                "reason": KEYWORD_REASON,
            }
        )
    return {
        "total": _total_from(hits_block),
        "took_ms": int((response or {}).get("took", 0) or 0),
        "items": items,
    }