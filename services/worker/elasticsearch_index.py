"""真实 Elasticsearch 索引客户端（实现 `SearchIndexClient` 协议，OP-021）。

- 延迟导入 `elasticsearch`；`ES_URL` 缺失 → **拒绝构造**（不静默回退 Fake）。
- 位置参数 `client` 可注入（测试用 fake ES 客户端）。
- 所有 ES 异常统一包装为 `SearchIndexError`（可重试语义）。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from services.worker.search_index import SearchIndexClient, SearchIndexError


class ElasticsearchIndexClient:
    """基于官方 `elasticsearch` 客户端的真实实现。"""

    def __init__(self, url: str, *, timeout: float = 10.0, client=None) -> None:
        if not (url or "").strip():
            raise ValueError("ES_URL 未配置：拒绝构造真实 ES 客户端（不静默回退 Fake）")
        if client is not None:
            self._client = client
        else:
            from elasticsearch import Elasticsearch  # 延迟导入

            self._client = Elasticsearch(url, request_timeout=timeout)

    def create_index(self, name: str, mappings: Optional[Dict] = None) -> None:
        try:
            if not self._client.indices.exists(index=name):
                self._client.indices.create(index=name, mappings=mappings or {})
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 创建索引失败：{type(exc).__name__}") from exc

    def has_index(self, name: str) -> bool:
        try:
            return bool(self._client.indices.exists(index=name))
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 索引检查失败：{type(exc).__name__}") from exc

    def index_document(self, index: str, doc_id: str, document: Dict) -> None:
        try:
            self._client.index(index=index, id=doc_id, document=document)
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 写入失败：{type(exc).__name__}") from exc

    def bulk_index(self, index: str, documents: List[Tuple[str, Dict]]) -> None:
        try:
            from elasticsearch import helpers  # 延迟导入

            actions = [
                {"_index": index, "_id": doc_id, "_source": document}
                for doc_id, document in documents
            ]
            helpers.bulk(self._client, actions)
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 批量写入失败：{type(exc).__name__}") from exc

    def update_aliases(self, actions: List[Dict]) -> None:
        try:
            self._client.indices.update_aliases(actions=actions)
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 别名切换失败：{type(exc).__name__}") from exc

    def refresh(self, index: str) -> None:
        try:
            self._client.indices.refresh(index=index)
        except Exception as exc:
            raise SearchIndexError(f"ES 刷新失败：{type(exc).__name__}") from exc

    def resolve_alias(self, name: str) -> str:
        try:
            result = self._client.indices.get_alias(name=name)
            return next(iter(result.keys())) if result else name
        except Exception:  # noqa: BLE001 - 别名不存在 → 视为未建立
            return name
    def documents_count(self, index: str) -> int:
        """物理索引文档数：先 `refresh` 确保可见，再用 `_count`（供重建校验）。"""
        try:
            self._client.indices.refresh(index=index)
            return int(self._client.count(index=index)["count"])
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 计数失败：{type(exc).__name__}") from exc
    def search(self, index: str, params: Dict) -> Dict:
        """执行检索：`**params`（`query`/`size`/`from_`/`highlight` 等）传给 ES `search`。"""
        try:
            response = self._client.search(index=index, **params)
            return dict(response)
        except Exception as exc:  # noqa: BLE001
            raise SearchIndexError(f"ES 检索失败：{type(exc).__name__}") from exc
