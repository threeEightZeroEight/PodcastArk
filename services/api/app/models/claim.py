"""Claim（观点）ORM 模型（OP-011 Analyzer）。

字段对齐规格书 §2.1 `claims` 表 + 实现文档 §4.1 增量列 `confidence_raw`：
`id / segment_id / topic_id / stance / claim_text / evidence_text / confidence / confidence_raw / created_at`。

`stance` 取值对齐契约 `Stance`（SUPPORT/OPPOSE/NEUTRAL/MIXED）。
无 FK（规格书未定义）；claims 不进事件（实现文档 §3.2），仅落库。
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base


class Stance(str, enum.Enum):
    SUPPORT = "SUPPORT"
    OPPOSE = "OPPOSE"
    NEUTRAL = "NEUTRAL"
    MIXED = "MIXED"


class Claim(Base):
    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    segment_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    topic_id: Mapped[str | None] = mapped_column(String(64))
    stance: Mapped[Stance | None] = mapped_column(Enum(Stance, name="claim_stance"))
    claim_text: Mapped[str | None] = mapped_column(Text)
    evidence_text: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    confidence_raw: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())