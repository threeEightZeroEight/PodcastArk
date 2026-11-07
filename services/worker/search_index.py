"""Elasticsearch 索引抽象、文档构建、版本与别名管理（OP-012）。

- **不引入 ES 客户端依赖**：定义 `SearchIndexClient` 协议 + `FakeSearchIndexClient`（离线内存实现）。
  真实 ES 接线留待批准新增依赖后进行（保留扩展点）。
- 索引映射严格对齐设计：`episode_index`（实现文档 §4.2）、`segment_index`（规格书 §2.2）。
- **不发明业务字段**：文档只使用上述映射中已有的字段。
- 版本与别名（实现文档 §4.2 Q7）：两个索引**共用版本号 `vN`**；切换时用**单次 `update_aliases`**
  请求对 `episode_index` 与 `segment_index` 两个别名同时 `remove vN-1` + `add vN`，保证原子；
  **不删除生产索引**。
- 写入以确定性文档 id（`episode_id` / `segment_id`）覆盖 → 重复任务不产生重复文档（幂等）。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Protocol, Tuple, runtime_checkable

from services.worker.index_types import IndexEpisodeMeta, IndexSnapshot

EPISODE_INDEX_ALIAS = "episode_index"
SEGMENT_INDEX_ALIAS = "segment_index"

# 映射对齐实现文档 §4.2 / 规格书 §2.2（仅结构，不新增业务字段）
EPISODE_INDEX_MAPPINGS: Dict = {
    "properties": {
        "episode_id": {"type": "keyword"},
        "podcast_id": {"type": "keyword"},
        "title": {"type": "text", "analyzer": "ik_max_word", "fields": {"keyword": {"type": "keyword"}}},
        "description": {"type": "text", "analyzer": "ik_max_word"},
        "author": {"type": "text"},
        "category": {"type": "keyword"},
        "topic_ids": {"type": "keyword"},
        "published_at": {"type": "date"},
        "duration_sec": {"type": "integer"},
        "audio_url": {"type": "keyword", "index": False},
    }
}

SEGMENT_INDEX_MAPPINGS: Dict = {
    "properties": {
        "segment_id": {"type": "keyword"},
        "episode_id": {"type": "keyword"},
        "podcast_id": {"type": "keyword"},
        "text": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart"},
        "text_vector": {"type": "dense_vector", "dims": 1024, "index": True, "similarity": "cosine"},
        "start_ms": {"type": "integer"},
        "end_ms": {"type": "integer"},
        "topics": {"type": "keyword"},
        "topic_ids": {"type": "keyword"},
        "published_at": {"type": "date"},
        "duration_ms": {"type": "integer"},
        "audio_url": {"type": "keyword", "index": False},
        "episode_title": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
        "podcast_title": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
    }
}


class SearchIndexError(Exception):
    """索引客户端可重试错误（瞬时故障/依赖未就绪）。"""


@runtime_checkable
class SearchIndexClient(Protocol):
    """搜索索引客户端协议（真实实现为 ES；测试用 Fake）。"""

    def create_index(self, name: str, mappings: Optional[Dict] = None) -> None:
        ...

    def has_index(self, name: str) -> bool:
        ...

    def index_document(self, index: str, doc_id: str, document: Dict) -> None:
        ...

    def bulk_index(self, index: str, documents: List[Tuple[str, Dict]]) -> None:
        ...

    def refresh(self, index: str) -> None:
        """Make successful writes searchable before recording INDEXED."""
        ...

    def update_aliases(self, actions: List[Dict]) -> None:
        ...

    def resolve_alias(self, name: str) -> str:
        ...

    def documents_count(self, index: str) -> int:
        """物理索引的文档数（真实 ES 用 `count` API；Fake 为内存计数）。"""
        ...

    def search(self, index: str, params: Dict) -> Dict:
        """执行检索：`params` 为 ES `search` 参数（`query`/`size`/`from_`/`highlight` 等）。

        返回原始响应（含 `hits.hits[]._source/_score/highlight`）；Fake 为简化的子串匹配。
        """
        ...


class FakeSearchIndexClient:
    """离线内存实现：文档按 id 覆盖（幂等）、别名切换记录为单次请求。"""

    def __init__(self) -> None:
        self.indices: Dict[str, Dict] = {}
        self.aliases: Dict[str, str] = {}
        self.alias_requests: List[List[Dict]] = []
        self.index_calls: List[Tuple[str, str]] = []

    def create_index(self, name: str, mappings: Optional[Dict] = None) -> None:
        self.indices.setdefault(name, {"mappings": mappings or {}, "docs": {}})
        if mappings:
            self.indices[name]["mappings"] = mappings

    def has_index(self, name: str) -> bool:
        return name in self.indices

    def index_document(self, index: str, doc_id: str, document: Dict) -> None:
        self.indices.setdefault(index, {"mappings": {}, "docs": {}})
        self.indices[index]["docs"][doc_id] = document
        self.index_calls.append((index, doc_id))

    def bulk_index(self, index: str, documents: List[Tuple[str, Dict]]) -> None:
        for doc_id, document in documents:
            self.index_document(index, doc_id, document)

    def refresh(self, index: str) -> None:
        if index not in self.indices and index not in self.aliases:
            raise SearchIndexError(f"索引不存在：{index}")

    def update_aliases(self, actions: List[Dict]) -> None:
        self.alias_requests.append(list(actions))
        for action in actions:
            if "add" in action:
                self.aliases[action["add"]["alias"]] = action["add"]["index"]
            elif "remove" in action:
                self.aliases.pop(action["remove"]["alias"], None)

    def resolve_alias(self, name: str) -> str:
        return self.aliases.get(name, name)

    def documents(self, index: str) -> Dict:
        return self.indices.get(index, {}).get("docs", {})

    def documents_count(self, index: str) -> int:
        return len(self.indices.get(index, {}).get("docs", {}))

    # -- 检索（**简化离线实现**：子串匹配，仅用于测试/离线；真实检索走 ES BM25+IK） --
    def _matches_filters(self, document: Dict, filters: List[Dict]) -> bool:
        for clause in filters or []:
            if "term" in clause:
                field, value = next(iter(clause["term"].items()))
                if document.get(field) != value:
                    return False
            elif "terms" in clause:
                field, values = next(iter(clause["terms"].items()))
                current = document.get(field) or []
                if not isinstance(current, (list, tuple, set)):
                    current = [current]
                if not set(values) & set(current):
                    return False
            elif "range" in clause:
                field, bounds = next(iter(clause["range"].items()))
                value = document.get(field)
                if value is None:
                    return False
                if "gte" in bounds and str(value) < str(bounds["gte"]):
                    return False
                if "lte" in bounds and str(value) > str(bounds["lte"]):
                    return False
        return True

    def search(self, index: str, params: Dict) -> Dict:
        resolved = self.resolve_alias(index)
        docs = self.documents(resolved)
        bool_query = (params.get("query", {}) or {}).get("bool", {}) or {}
        text_query = ""
        for clause in bool_query.get("must", []) or []:
            if "multi_match" in clause:
                text_query = str(clause["multi_match"].get("query", ""))
        terms = [token for token in text_query.lower().split() if token]
        filters = bool_query.get("filter", []) or []

        scored: List[Tuple[float, str, Dict]] = []
        for doc_id, document in docs.items():
            if not self._matches_filters(document, filters):
                continue
            haystack = " ".join(
                str(document.get(field, "")) for field in ("text", "episode_title", "podcast_title", "title", "description", "author", "category")
            ).lower()
            score = float(sum(haystack.count(token) for token in terms))
            if score > 0:
                scored.append((score, doc_id, document))
        scored.sort(key=lambda item: (-item[0], item[1]))

        from_ = int(params.get("from_", 0) or 0)
        size = int(params.get("size", 10) or 10)
        window = scored[from_ : from_ + size]
        hits: List[Dict] = []
        for score, doc_id, document in window:
            hit: Dict = {"_id": doc_id, "_score": score, "_source": dict(document)}
            for token in terms:
                position = str(document.get("text", "")).lower().find(token)
                if position >= 0:
                    start = max(0, position - 40)
                    end = min(len(document["text"]), position + len(token) + 40)
                    hit["highlight"] = {
                        "text": [document["text"][start : position] + "<em>" + document["text"][position : position + len(token)] + "</em>" + document["text"][position + len(token) : end]]
                    }
                    break
            hits.append(hit)
        return {"took": 0, "hits": {"total": {"value": len(scored), "relation": "eq"}, "hits": hits}}


# ---------------------------------------------------------------------------
# 文档构建（只使用映射中已有字段）
# ---------------------------------------------------------------------------


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else value


def build_episode_document(episode: IndexEpisodeMeta, topic_ids: List[str]) -> Dict:
    """构建 `episode_index` 文档（`topic_ids` 为全段去重并集）。"""
    return {
        "episode_id": episode.episode_id,
        "podcast_id": episode.podcast_id,
        "title": episode.title,
        "description": episode.description,
        "author": episode.author,
        "category": episode.category,
        "topic_ids": list(topic_ids),
        "published_at": _iso(episode.published_at),
        "duration_sec": episode.duration_sec,
        "audio_url": episode.audio_url,
    }


def build_segment_documents(snapshot: IndexSnapshot) -> List[Tuple[str, Dict]]:
    """构建某 Episode 全部 `segment_index` 文档（带确定性 id）。"""
    episode = snapshot.episode
    duration_ms = (episode.duration_sec * 1000) if episode.duration_sec else None
    documents: List[Tuple[str, Dict]] = []
    for segment in snapshot.segments:
        documents.append(
            (
                segment.segment_id,
                {
                    "segment_id": segment.segment_id,
                    "episode_id": episode.episode_id,
                    "podcast_id": episode.podcast_id,
                    "text": segment.text,
                    "text_vector": list(segment.vector),
                    "start_ms": segment.start_ms,
                    "end_ms": segment.end_ms,
                    "topics": list(segment.topic_names),
                    "topic_ids": list(segment.topic_ids),
                    "published_at": _iso(episode.published_at),
                    "duration_ms": duration_ms,
                    "audio_url": episode.audio_url,
                    "episode_title": episode.title,
                    "podcast_title": episode.podcast_title,
                },
            )
        )
    return documents


# ---------------------------------------------------------------------------
# 版本与别名管理
# ---------------------------------------------------------------------------


def physical_index(alias: str, version: int) -> str:
    """物理索引名 = `{alias}_v{version}`（两索引共用同一版本号）。"""
    return f"{alias}_v{version}"


def ensure_physical_indexes(client: SearchIndexClient, *, version: int) -> None:
    """创建/补齐两个物理索引（幂等）。"""
    client.create_index(physical_index(EPISODE_INDEX_ALIAS, version), EPISODE_INDEX_MAPPINGS)
    client.create_index(physical_index(SEGMENT_INDEX_ALIAS, version), SEGMENT_INDEX_MAPPINGS)


def build_alias_actions(version: int, previous_version: Optional[int] = None) -> List[Dict]:
    """构造**单请求**别名切换动作：两个别名同时 `remove vN-1` + `add vN`。"""
    actions: List[Dict] = []
    for alias in (EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS):
        if previous_version is not None:
            actions.append(
                {"remove": {"index": physical_index(alias, previous_version), "alias": alias}}
            )
        actions.append({"add": {"index": physical_index(alias, version), "alias": alias}})
    return actions


def switch_aliases(
    client: SearchIndexClient, *, version: int, previous_version: Optional[int] = None
) -> List[Dict]:
    """原子别名切换（单次 `update_aliases`），返回本次动作。"""
    actions = build_alias_actions(version, previous_version)
    client.update_aliases(actions)
    return actions
