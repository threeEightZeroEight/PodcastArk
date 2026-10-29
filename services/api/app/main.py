"""PodcastArk 最小只读 API（OP-021）。

- 复用 `session_factory_from_env`（进程级 `DATABASE_URL`）；只读 `SELECT`。
- 端点：`/health`（迁移版本）、`/episodes`（列表，可按 `podcast_id` 过滤）、
  `/episodes/{episode_id}/segments`（含当前有效 release 的 topic_ids）、
  `/search`（ES `segment_index` 别名，**仅 keyword/BM25**）。
- **只读**：无写操作。
- 检索能力边界：`mode=semantic|hybrid` 需要真实 embedding provider（查询向量），
  当前仅有规则式词袋向量，故显式返回 501，不冒充语义检索。
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import bindparam, text

from services.api.app.db.session import session_factory_from_env
from services.worker.search_index import SEGMENT_INDEX_ALIAS, SearchIndexError
from services.worker.search_query import build_segment_search_params, parse_search_response

app = FastAPI(title="PodcastArk API (minimal, read-only)")


def _open():
    return session_factory_from_env(os.environ)


def _open_search_client():
    """按 `ES_URL` 构造真实 ES 客户端；未配置 → 503（不静默回退 Fake）。"""
    url = (os.environ.get("ES_URL") or "").strip()
    if not url:
        raise HTTPException(status_code=503, detail="ES_URL 未配置：检索后端不可用")
    from services.worker.elasticsearch_index import ElasticsearchIndexClient

    return ElasticsearchIndexClient(url)


@app.get("/health")
def health() -> Dict:
    try:
        session_factory, engine = _open()
    except Exception as exc:  # noqa: BLE001
        return {"status": "degraded", "db": f"unavailable: {type(exc).__name__}"}
    try:
        with session_factory() as session:
            version = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return {"status": "ok", "migration": version}
    finally:
        engine.dispose()


@app.get("/episodes")
def list_episodes(podcast_id: Optional[str] = None, limit: int = 20) -> Dict:
    limit = max(1, min(limit, 100))
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            sql = (
                "SELECT e.id, e.podcast_id, e.title, e.status, e.duration_sec, "
                "(e.summary IS NOT NULL) AS has_summary "
                "FROM episodes e"
            )
            params: Dict[str, object] = {"limit": limit}
            if podcast_id:
                sql += " WHERE e.podcast_id = :p"
                params["p"] = podcast_id
            sql += " ORDER BY e.id LIMIT :limit"
            rows = session.execute(text(sql), params).fetchall()
        return {"count": len(rows), "items": [dict(row._mapping) for row in rows]}
    finally:
        engine.dispose()


@app.get("/episodes/{episode_id}/segments")
def episode_segments(episode_id: str, limit: int = 50) -> Dict:
    limit = max(1, min(limit, 200))
    session_factory, engine = _open()
    try:
        with session_factory() as session:
            episode = session.execute(
                text("SELECT id FROM episodes WHERE id = :e"), {"e": episode_id}
            ).scalar()
            if episode is None:
                raise HTTPException(status_code=404, detail="episode 不存在")
            active = session.execute(
                text("SELECT release_id FROM topic_active_release WHERE id = 'current'")
            ).scalar()
            rows = session.execute(
                text(
                    "SELECT s.id, s.start_ms, s.end_ms, s.text FROM segments s "
                    "WHERE s.episode_id = :e ORDER BY s.start_ms LIMIT :limit"
                ),
                {"e": episode_id, "limit": limit},
            ).fetchall()
            segment_ids = [row.id for row in rows]
            topic_map: Dict[str, List[str]] = {}
            if segment_ids and active:
                link_rows = session.execute(
                    text(
                        "SELECT segment_id, topic_id FROM segment_topics "
                        "WHERE release_id = :rel AND segment_id IN :ids"
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"rel": active, "ids": segment_ids},
                ).fetchall()
                for link in link_rows:
                    topic_map.setdefault(link[0], []).append(link[1])
        items: List[Dict] = []
        for row in rows:
            item = dict(row._mapping)
            item["topic_ids"] = topic_map.get(row.id, [])
            items.append(item)
        return {"count": len(items), "active_release": active, "items": items}
    finally:
        engine.dispose()

@app.get("/search")
def search(
    q: str,
    mode: Optional[str] = Query(None, pattern="^(keyword|semantic|hybrid)$"),
    top_k: int = 20,
    topic_ids: Optional[List[str]] = Query(None),
    podcast_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    page: int = 1,
) -> Dict:
    """片段检索（**仅 keyword/BM25**；详见模块 docstring 的能力边界）。"""
    query = (q or "").strip()
    if not query:
        raise HTTPException(status_code=422, detail="q 不能为空")
    effective = mode or "keyword"
    if effective in ("semantic", "hybrid"):
        raise HTTPException(
            status_code=501,
            detail=(
                f"mode={effective} 需要真实 embedding provider 生成查询向量；"
                "当前仅有规则式词袋向量（非语义模型），故不实现、不冒充语义检索。"
                "请使用 mode=keyword。"
            ),
        )
    size = max(1, min(top_k, 100))
    page = max(1, page)
    client = _open_search_client()
    try:
        params = build_segment_search_params(
            query,
            size=size,
            page=page,
            podcast_id=podcast_id,
            topic_ids=topic_ids,
            date_from=date_from,
            date_to=date_to,
        )
        response = client.search(SEGMENT_INDEX_ALIAS, params)
    except SearchIndexError as exc:
        raise HTTPException(status_code=503, detail=f"检索后端不可用：{exc}") from exc
    parsed = parse_search_response(response)
    total = parsed["total"]
    return {
        "query": query,
        "mode": "keyword",
        "took_ms": parsed["took_ms"],
        "total": total,
        "page": page,
        "page_size": size,
        "has_next": page * size < total,
        "items": parsed["items"],
    }