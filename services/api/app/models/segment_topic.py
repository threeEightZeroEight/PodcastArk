"""SegmentTopic（片段↔主题关联）ORM 模型（OP-011 Analyzer / OP-014 版本化）。

字段对齐规格书 §2.1 `segment_topics` 表：`segment_id / topic_id / score`，
联合主键 `(segment_id, topic_id)`。无 FK（规格书未定义）。

OP-014：新增 `release_id`（所属主题发布版本）。因 `topic_id` 为 **run-scoped** 唯一
（不同 release 的主题 id 不同），**保留 `(segment_id, topic_id)` 复合主键**即可避免跨版本冲突。
`release_id` 由迁移为既有行回填 `legacy`。
"""
from __future__ import annotations

from sqlalchemy import Float, String
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base


class SegmentTopic(Base):
    __tablename__ = "segment_topics"

    segment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    topic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    score: Mapped[float | None] = mapped_column(Float)
    release_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="legacy", index=True
    )