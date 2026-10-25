"""Episode 状态机 + 可靠的 DISCOVERED→下游交接 + 人工恢复。

- 合法转移集中定义于 `EPISODE_TRANSITIONS`；非法转移抛 `InvalidTransitionError`。
- `handoff_discovered_episodes`：同一事务内「入队(processing_jobs) + 置 QUEUED」，
  使用**条件更新**（`WHERE status = DISCOVERED`）保证并发下不重复入队；**不 commit**。
- `recover_failed_episode`：`FAILED→QUEUED` 仅由**显式人工恢复**触发（保留历史失败任务、
  创建新任务），整段操作事务一致。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from services.api.app.db.jobs import create_job
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobType, ProcessingJob

# Episode 合法转移（集中定义，单一事实源）。INDEXED 为终态；FAILED→QUEUED 仅人工恢复。
EPISODE_TRANSITIONS: dict[EpisodeStatus, set[EpisodeStatus]] = {
    EpisodeStatus.DISCOVERED: {EpisodeStatus.QUEUED, EpisodeStatus.FAILED},
    EpisodeStatus.QUEUED: {EpisodeStatus.DOWNLOADING, EpisodeStatus.FAILED},
    EpisodeStatus.DOWNLOADING: {EpisodeStatus.TRANSCRIBING, EpisodeStatus.FAILED},
    EpisodeStatus.TRANSCRIBING: {EpisodeStatus.TRANSCRIBED, EpisodeStatus.FAILED},
    EpisodeStatus.TRANSCRIBED: {EpisodeStatus.ANALYZING, EpisodeStatus.FAILED},
    EpisodeStatus.ANALYZING: {EpisodeStatus.INDEXED, EpisodeStatus.FAILED},
    EpisodeStatus.INDEXED: set(),
    EpisodeStatus.FAILED: {EpisodeStatus.QUEUED},
}


class InvalidTransitionError(ValueError):
    """非法的 Episode 状态转移。"""


def transition_episode(
    session: Session,
    episode: Episode,
    to: EpisodeStatus,
    *,
    allow_recovery: bool = False,
) -> Episode:
    """校验并执行一次 Episode 状态转移；非法转移抛错。"""
    frm = episode.status
    if frm == to:
        return episode
    if to not in EPISODE_TRANSITIONS.get(frm, set()):
        raise InvalidTransitionError(f"非法 Episode 转移 {frm} -> {to}")
    if (
        frm == EpisodeStatus.FAILED
        and to == EpisodeStatus.QUEUED
        and not allow_recovery
    ):
        raise InvalidTransitionError("FAILED -> QUEUED 仅允许通过显式人工恢复")
    episode.status = to
    session.flush()
    return episode


@dataclass(frozen=True, slots=True)
class HandoffResult:
    new_jobs: int
    skipped: int
    event_jobs: int = 0


def handoff_discovered_episodes(
    session: Session,
    *,
    podcast_id: Optional[str] = None,
    job_type: JobType = JobType.DOWNLOAD,
) -> HandoffResult:
    """把 `DISCOVERED` Episode 交接给下游：同一事务内入队 + 置 `QUEUED`。

    并发安全：每个 Episode 用条件更新 `WHERE id=? AND status=DISCOVERED`，
    仅当更新到 1 行时才创建任务，避免并发调用产生重复任务。幂等：已 `QUEUED` 的跳过。
    """
    stmt = select(Episode.id).where(Episode.status == EpisodeStatus.DISCOVERED)
    if podcast_id is not None:
        stmt = stmt.where(Episode.podcast_id == podcast_id)
    episode_ids = list(session.execute(stmt).scalars().all())

    new_jobs = 0
    skipped = 0
    event_jobs = 0
    for episode_id in episode_ids:
        result = session.execute(
            update(Episode)
            .where(
                Episode.id == episode_id,
                Episode.status == EpisodeStatus.DISCOVERED,
            )
            .values(status=EpisodeStatus.QUEUED)
        )
        if result.rowcount == 1:
            create_job(session, episode_id=episode_id, job_type=job_type)
            new_jobs += 1
            # 与状态变更、DOWNLOAD 交接任务**同一事务**创建 EpisodeDiscovered 发布任务（仅首次成功交接时）
            if _create_event_job_once(session, episode_id):
                event_jobs += 1
        else:
            skipped += 1

    session.flush()
    return HandoffResult(new_jobs=new_jobs, skipped=skipped, event_jobs=event_jobs)


def _create_event_job_once(session: Session, episode_id: str) -> bool:
    """幂等创建 `EpisodeDiscovered` 发布任务（已存在则跳过）；返回是否新建。

    事件身份写入 `processing_jobs.event_type/event_ref`（不使用 `error` 字段承载事件身份）。
    """
    event_type = "EpisodeDiscovered"  # 对齐契约事件名（packages/contracts/events/episode_discovered.json）
    existing = session.execute(
        select(ProcessingJob).where(
            ProcessingJob.event_type == event_type,
            ProcessingJob.event_ref == episode_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return False
    create_job(
        session,
        episode_id=episode_id,
        job_type=JobType.PUBLISH_EVENT,
        event_type=event_type,
        event_ref=episode_id,
    )
    return True


def recover_failed_episode(
    session: Session,
    episode: Episode,
    *,
    job_type: JobType = JobType.DOWNLOAD,
) -> ProcessingJob:
    """显式人工恢复：将 `FAILED` Episode 重新入队（保留历史失败任务，创建新任务）。"""
    if episode.status != EpisodeStatus.FAILED:
        raise InvalidTransitionError("仅 FAILED Episode 可人工恢复")
    transition_episode(session, episode, EpisodeStatus.QUEUED, allow_recovery=True)
    job = create_job(session, episode_id=episode.id, job_type=job_type)
    session.flush()
    return job