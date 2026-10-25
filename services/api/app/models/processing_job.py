"""ProcessingJob（处理任务）ORM 模型。

字段对齐规格书 §2.1 `processing_jobs` 表：
`id / episode_id / job_type / status / retry_count / error / started_at / finished_at`。

`JobType` 取值对齐契约 `packages/contracts/models.py` 的 `JobType`（6 值，含 `PUBLISH_EVENT`，
由实现文档 R2 扩展）；此处仅为 ORM 侧**同值枚举**，不修改契约。
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from services.api.app.db.base import Base


class JobType(str, enum.Enum):
    COLLECT = "COLLECT"
    DOWNLOAD = "DOWNLOAD"
    TRANSCRIBE = "TRANSCRIBE"
    ANALYZE = "ANALYZE"
    INDEX = "INDEX"
    PUBLISH_EVENT = "PUBLISH_EVENT"


class JobStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    RETRYING = "RETRYING"


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        UniqueConstraint("event_type", "event_ref", name="uq_job_event"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    episode_id: Mapped[str | None] = mapped_column(String(64), index=True)
    job_type: Mapped[JobType] = mapped_column(
        Enum(JobType, name="job_type"), nullable=False
    )
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status"),
        nullable=False,
        default=JobStatus.PENDING,
        server_default=JobStatus.PENDING.value,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)    # 事件元数据（仅 PUBLISH_EVENT 任务使用；其余为 NULL）。
    event_type: Mapped[str | None] = mapped_column(String(64))
    event_ref: Mapped[str | None] = mapped_column(String(64))