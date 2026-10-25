"""Episode 状态机、交接与人工恢复测试（SQLite）。"""
import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.state_machine import (
    InvalidTransitionError,
    handoff_discovered_episodes,
    recover_failed_episode,
    transition_episode,
)
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _episode(session: Session, episode_id: str, guid: str, podcast_id: str = "pod") -> Episode:
    get_or_create_podcast(session, podcast_id=podcast_id)
    return get_or_create_episode(
        session, episode_id=episode_id, podcast_id=podcast_id, guid=guid
    )


def test_valid_transition_chain():
    s = _session()
    ep = _episode(s, "ep1", "g1")
    for to in [
        EpisodeStatus.QUEUED,
        EpisodeStatus.DOWNLOADING,
        EpisodeStatus.TRANSCRIBING,
        EpisodeStatus.TRANSCRIBED,
        EpisodeStatus.ANALYZING,
        EpisodeStatus.INDEXED,
    ]:
        transition_episode(s, ep, to)
    assert ep.status == EpisodeStatus.INDEXED


def test_invalid_transition_raises():
    s = _session()
    ep = _episode(s, "ep1", "g1")
    with pytest.raises(InvalidTransitionError):
        transition_episode(s, ep, EpisodeStatus.INDEXED)  # DISCOVERED -> INDEXED 非法


def test_failed_to_queued_requires_recovery():
    s = _session()
    ep = _episode(s, "ep1", "g1")
    transition_episode(s, ep, EpisodeStatus.FAILED)  # DISCOVERED -> FAILED 合法
    with pytest.raises(InvalidTransitionError):
        transition_episode(s, ep, EpisodeStatus.QUEUED)  # 未显式恢复
    transition_episode(s, ep, EpisodeStatus.QUEUED, allow_recovery=True)
    assert ep.status == EpisodeStatus.QUEUED


def test_handoff_creates_jobs_and_is_idempotent():
    s = _session()
    _episode(s, "ep1", "g1")
    _episode(s, "ep2", "g2")

    r1 = handoff_discovered_episodes(s)
    assert r1.new_jobs == 2 and r1.skipped == 0
    assert r1.event_jobs == 2  # 每个 Episode 同事务创建 1 个 EpisodeDiscovered 发布任务
    # 4 = 2×DOWNLOAD + 2×PUBLISH_EVENT(EpisodeDiscovered)
    assert s.scalar(select(func.count()).select_from(ProcessingJob)) == 4
    assert set(s.execute(select(Episode.status)).scalars()) == {EpisodeStatus.QUEUED}
    assert set(s.execute(select(ProcessingJob.job_type)).scalars()) == {
        JobType.DOWNLOAD,
        JobType.PUBLISH_EVENT,
    }
    # 事件元数据写入 event_type/event_ref（不使用 error 字段承载事件身份）
    event_types = set(s.execute(select(ProcessingJob.event_type)).scalars()) - {None}
    assert event_types == {"EpisodeDiscovered"}
    event_refs = set(s.execute(select(ProcessingJob.event_ref)).scalars()) - {None}
    assert event_refs == {"ep1", "ep2"}

    # 第二次调用：幂等，无新增任务（含无重复事件任务）
    r2 = handoff_discovered_episodes(s)
    assert r2.new_jobs == 0 and r2.skipped == 0 and r2.event_jobs == 0
    assert s.scalar(select(func.count()).select_from(ProcessingJob)) == 4


def test_handoff_skips_non_discovered():
    # 并发安全代理：仅对 DISCOVERED 生效（条件更新 WHERE status=DISCOVERED）
    s = _session()
    _episode(s, "ep1", "g1")
    s.execute(
        update(Episode).where(Episode.id == "ep1").values(status=EpisodeStatus.QUEUED)
    )
    r = handoff_discovered_episodes(s)
    assert r.new_jobs == 0
    assert s.scalar(select(func.count()).select_from(ProcessingJob)) == 0


def test_handoff_atomic_rollback():
    s = _session()
    _episode(s, "ep1", "g1")
    s.commit()  # Episode 已持久化
    handoff_discovered_episodes(s)
    s.rollback()  # 未 commit → 交接（状态推进与任务）整体回滚
    assert s.scalar(select(func.count()).select_from(ProcessingJob)) == 0
    assert s.get(Episode, "ep1").status == EpisodeStatus.DISCOVERED


def test_recover_failed_episode_keeps_history_and_creates_new_job():
    s = _session()
    ep = _episode(s, "ep1", "g1")

    old = jobs.create_job(s, episode_id=ep.id, job_type=JobType.DOWNLOAD)
    for i in range(3):
        jobs.claim_next_job(s)
        jobs.fail_job(s, old, error=f"e{i}")
    s.refresh(ep)
    assert ep.status == EpisodeStatus.FAILED and old.status == JobStatus.FAILED

    new_job = recover_failed_episode(s, ep)
    assert new_job.status == JobStatus.PENDING and new_job.id != old.id
    s.refresh(ep)
    assert ep.status == EpisodeStatus.QUEUED
    # 历史失败任务保留
    assert s.get(ProcessingJob, old.id).status == JobStatus.FAILED
    assert s.scalar(select(func.count()).select_from(ProcessingJob)) == 2


def test_recover_requires_failed_episode():
    s = _session()
    ep = _episode(s, "ep1", "g1")
    with pytest.raises(InvalidTransitionError):
        recover_failed_episode(s, ep)