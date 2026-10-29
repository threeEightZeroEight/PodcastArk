"""PodcastArk 最小只读 API（OP-021）。

- 复用 `session_factory_from_env`（进程级 `DATABASE_URL`）；只读 `SELECT`。
- 端点：`/health`（迁移版本）、`/episodes`（列表，可按 `podcast_id` 过滤）、
  `/episodes/{episode_id}/segments`（含当前有效 release 的 topic_ids）。
- **只读**：无写操作；ES 查询留待 ES 部署后扩展。
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from sqlalchemy import bindparam, text

from services.api.app.db.session import session_factory_from_env

app = FastAPI(title="PodcastArk API (minimal, read-only)")


def _open():
    return session_factory_from_env(os.environ)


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