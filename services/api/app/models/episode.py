"""Episode（单集）ORM 模型。

字段对齐规格书 §2.1 `episodes` 表 + 实现文档 §4.1 增量列
（`metadata_indexed_at` / `full_indexed_at`）。
另含 OP-011 Analyzer 落库的 `summary`（episodic 摘要；`summary_ref` 事件指向它）。

唯一性（约束 #1 核对结论）：RSS/Atom 的 `guid` 语义为**单个 feed 内唯一**，
跨播客可能重复；故采用 **(podcast_id, guid) 复合唯一约束**，而非规格书 §2.1
的全局 `guid UNIQUE`。`episodes.id` 由 `(podcast_id, guid)` 确定性派生
（见 `services/collector/normalize.derive_episode_id`，单一实现来源）。
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.api.app.db.base import Base


class EpisodeStatus(str, enum.Enum):
    DISCOVERED = "DISCOVERED"
    QUEUED = "QUEUED"
    DOWNLOADING = "DOWNLOADING"
    TRANSCRIBING = "TRANSCRIBING"
    TRANSCRIBED = "TRANSCRIBED"
    ANALYZING = "ANALYZING"
    INDEXED = "INDEXED"
    FAILED = "FAILED"


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (
        UniqueConstraint("podcast_id", "guid", name="uq_episode_podcast_guid"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    podcast_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("podcasts.id"), nullable=False, index=True,
    )
    guid: Mapped[str] = mapped_column(String(512), nullable=False)
    title: Mapped[str | None] = mapped_column(String(512))
    description: Mapped[str | None] = mapped_column(Text)
    audio_url: Mapped[str | None] = mapped_column(String(1024))
    image_url: Mapped[str | None] = mapped_column(String(2048))
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[EpisodeStatus] = mapped_column(
        Enum(EpisodeStatus, name="episode_status"),
        nullable=False,
        default=EpisodeStatus.DISCOVERED,
        server_default=EpisodeStatus.DISCOVERED.value,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(),
    )
    metadata_indexed_at: Mapped[datetime | None] = mapped_column(DateTime)
    full_indexed_at: Mapped[datetime | None] = mapped_column(DateTime)
    summary: Mapped[str | None] = mapped_column(Text)

    podcast: Mapped["Podcast"] = relationship(back_populates="episodes")
