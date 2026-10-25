"""SegmentTopic（片段↔主题关联）ORM 模型（OP-011 Analyzer）。

字段对齐规格书 §2.1 `segment_topics` 表：`segment_id / topic_id / score`，
联合主键 `(segment_id, topic_id)`。无 FK（规格书未定义）。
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