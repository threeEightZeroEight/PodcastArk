"""Podcast（播客频道）ORM 模型。

字段对齐规格书 §2.1 `podcasts` 表 + 实现文档 §4.1 增量列
（`license_status` / `allowed_for_processing`，属版权边界，默认保守值）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.api.app.db.base import Base

# `license_status`(VARCHAR(32)) 取值域未在契约中定义，此处仅用保守占位。
LICENSE_STATUS_UNKNOWN = "unknown"


class Podcast(Base):
    __tablename__ = "podcasts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    author: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    rss_url: Mapped[str | None] = mapped_column(String(512), unique=True)
    category: Mapped[str | None] = mapped_column(String(128))
    image_url: Mapped[str | None] = mapped_column(String(512))
    language: Mapped[str | None] = mapped_column(String(16))
    license_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=LICENSE_STATUS_UNKNOWN,
        server_default=LICENSE_STATUS_UNKNOWN,
    )
    allowed_for_processing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(),
    )

    episodes: Mapped[list["Episode"]] = relationship(back_populates="podcast")