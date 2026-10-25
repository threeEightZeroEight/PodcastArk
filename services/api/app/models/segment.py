"""Segment（转写片段）ORM 模型（OP-010）。

字段对齐规格书 §2.1 `segments` 表：
`id / episode_id / start_ms / end_ms / text / language / asr_confidence / created_at`。

`id` 采用确定性 `f"{episode_id}_seg{n}"`（实现文档 §7.2），重跑按该 id 覆盖（幂等）。
规格书未为 `segments.episode_id` 定义外键，故**不额外添加 FK**（与 `processing_jobs.episode_id` 惯例一致）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    episode_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16))
    asr_confidence: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())