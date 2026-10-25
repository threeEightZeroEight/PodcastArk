"""Indexer 结果持久化（双时间戳，OP-012）。

- 写入 `episodes.metadata_indexed_at`（阶段①写入 `episode_index` 元数据文档后）
  与 `episodes.full_indexed_at`（阶段②写完全部 `segment_index` 文档后）。
- 两时间戳的基准：`metadata_index_delay_sec = metadata_indexed_at - created_at`、
  `full_index_delay_sec = full_indexed_at - created_at`（实现文档 §4.1）。
- **不 commit**（事务由调用方 = Runner 控制）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from services.api.app.models.episode import Episode


def mark_episode_indexed(
    session: Session,
    *,
    episode_id: str,
    metadata_indexed: bool = False,
    full_indexed: bool = False,
    now: Optional[datetime] = None,
) -> Optional[Episode]:
    """按阶段更新 Episode 索引时间戳（naive UTC，对齐 MySQL DATETIME）。"""
    episode = session.get(Episode, episode_id)
    if episode is None:
        return None
    stamp = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if metadata_indexed:
        episode.metadata_indexed_at = stamp
    if full_indexed:
        episode.full_indexed_at = stamp
    session.flush()
    return episode