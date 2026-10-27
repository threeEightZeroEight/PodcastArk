"""processing_jobs 任务仓储与生命周期状态机。

事务边界：与 `repository` 一致，**不 commit**，由调用方控制。

本模块只管理**持久化任务记录**（`PENDING/RUNNING/SUCCESS/FAILED/RETRYING`），
**不代表已实现 Kafka 事件交付**；后续 Worker 通过 `claim_next_job` 领取任务。

重试语义：`retry_count` 为**已失败次数**；`fail_job` 每次失败自增，
`retry_count >= max_retries(默认 3)` 即判定耗尽 → Job 终态 `FAILED`
（并据实现文档 Q3 置 Episode `FAILED`；`PUBLISH_EVENT` 依 S2 除外）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob

# 最大失败尝试次数（对齐实现文档"默认 3 次"）。
MAX_RETRIES = 3

JOB_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.PENDING: {JobStatus.RUNNING, JobStatus.FAILED},
    JobStatus.RUNNING: {JobStatus.SUCCESS, JobStatus.RETRYING, JobStatus.FAILED},
    JobStatus.RETRYING: {JobStatus.RUNNING, JobStatus.FAILED},
    JobStatus.SUCCESS: set(),
    JobStatus.FAILED: set(),
}

# Episode 可被置为 FAILED 的活动态（INDEXED / FAILED 除外）。
_EPISODE_ACTIVE = [
    EpisodeStatus.DISCOVERED,
    EpisodeStatus.QUEUED,
    EpisodeStatus.DOWNLOADING,
    EpisodeStatus.TRANSCRIBING,
    EpisodeStatus.TRANSCRIBED,
    EpisodeStatus.ANALYZING,
]


class InvalidJobTransitionError(ValueError):
    """非法的 ProcessingJob 状态转移。"""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _set_status(job: ProcessingJob, to: JobStatus) -> None:
    if job.status == to:
        return
    if to not in JOB_TRANSITIONS.get(job.status, set()):
        raise InvalidJobTransitionError(f"非法任务转移 {job.status} -> {to}")
    job.status = to


def create_job(
    session: Session,
    *,
    episode_id: Optional[str],
    job_type: JobType,
    status: JobStatus = JobStatus.PENDING,
    event_type: Optional[str] = None,
    event_ref: Optional[str] = None,
) -> ProcessingJob:
    """创建任务（仅允许初始 `PENDING`）。

    `event_type`/`event_ref` 为**可选**（仅 `PUBLISH_EVENT` 任务使用），默认 `None`，
    不影响既有调用方的行为。
    """
    if status != JobStatus.PENDING:
        raise ValueError("新建任务的初始状态必须为 PENDING")
    job = ProcessingJob(
        id=uuid.uuid4().hex,
        episode_id=episode_id,
        job_type=job_type,
        status=status,
        retry_count=0,
        event_type=event_type,
        event_ref=event_ref,
    )
    session.add(job)
    session.flush()
    return job


def claim_next_job(
    session: Session, *, job_type: Optional[JobType] = None
) -> Optional[ProcessingJob]:
    """领取一个 `PENDING` 或可重试 `RETRYING` 的任务并置 `RUNNING`；无则返回 None。"""
    stmt = select(ProcessingJob).where(
        ProcessingJob.status.in_([JobStatus.PENDING, JobStatus.RETRYING])
    )
    if job_type is not None:
        stmt = stmt.where(ProcessingJob.job_type == job_type)
    stmt = stmt.order_by(ProcessingJob.id)
    job = session.execute(stmt).scalars().first()
    if job is None:
        return None
    _set_status(job, JobStatus.RUNNING)
    job.started_at = _now()
    session.flush()
    return job


def claim_job_by_id(session: Session, job_id: str) -> Optional[ProcessingJob]:
    """按**指定 job id** 领取（仅 `PENDING`/`RETRYING` → `RUNNING`）；否则返回 None。

    用于**精确隔离**验证：只处理指定任务，绝不领取其他任务。
    """
    job = session.get(ProcessingJob, job_id)
    if job is None or job.status not in (JobStatus.PENDING, JobStatus.RETRYING):
        return None
    _set_status(job, JobStatus.RUNNING)
    job.started_at = _now()
    session.flush()
    return job


def complete_job(session: Session, job: ProcessingJob) -> ProcessingJob:
    """标记任务成功（`RUNNING → SUCCESS`）。"""
    _set_status(job, JobStatus.SUCCESS)
    job.finished_at = _now()
    session.flush()
    return job


def fail_job(
    session: Session,
    job: ProcessingJob,
    *,
    error: Optional[str] = None,
    max_retries: int = MAX_RETRIES,
) -> ProcessingJob:
    """记录一次失败：未耗尽 → `RETRYING`；耗尽 → `FAILED`（并按 Q3 处置 Episode）。"""
    if job.status not in (JobStatus.RUNNING, JobStatus.PENDING, JobStatus.RETRYING):
        raise InvalidJobTransitionError(f"不可从 {job.status} 标记失败")
    job.retry_count = (job.retry_count or 0) + 1
    job.error = error
    if job.retry_count >= max_retries:
        _set_status(job, JobStatus.FAILED)
        job.finished_at = _now()
        _fail_episode_if_applicable(session, job)
    else:
        _set_status(job, JobStatus.RETRYING)
    session.flush()
    return job


def is_exhausted(job: ProcessingJob, max_retries: int = MAX_RETRIES) -> bool:
    """是否已达最大失败次数（耗尽）。"""
    return (job.retry_count or 0) >= max_retries


def _fail_episode_if_applicable(session: Session, job: ProcessingJob) -> None:
    # S2（实现文档）：PUBLISH_EVENT 耗尽不置 Episode FAILED。
    if job.job_type == JobType.PUBLISH_EVENT or not job.episode_id:
        return
    # 仅当 Episode 仍处于活动态时才置 FAILED（条件更新，避免非法/覆盖终态）。
    session.execute(
        update(Episode)
        .where(Episode.id == job.episode_id, Episode.status.in_(_EPISODE_ACTIVE))
        .values(status=EpisodeStatus.FAILED)
    )