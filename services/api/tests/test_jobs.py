"""processing_jobs 任务生命周期与重试测试（SQLite）。"""
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.state_machine import transition_episode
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


def test_create_claim_complete_and_no_autocommit():
    s = _session()
    ep = _episode(s, "ep_c", "gc")
    job = jobs.create_job(s, episode_id=ep.id, job_type=JobType.DOWNLOAD)
    assert job.status == JobStatus.PENDING and job.retry_count == 0

    claimed = jobs.claim_next_job(s, job_type=JobType.DOWNLOAD)
    assert claimed is job
    assert job.status == JobStatus.RUNNING and job.started_at is not None

    jobs.complete_job(s, job)
    assert job.status == JobStatus.SUCCESS and job.finished_at is not None

    # 未 commit → 回滚后不残留（事务边界由调用方控制）
    s.rollback()
    assert s.scalar(select(func.count()).select_from(ProcessingJob)) == 0


def test_retry_then_exhaust_sets_episode_failed():
    s = _session()
    ep = _episode(s, "ep_r", "gr")
    job = jobs.create_job(s, episode_id=ep.id, job_type=JobType.DOWNLOAD)

    jobs.claim_next_job(s)
    jobs.fail_job(s, job, error="e1")
    assert job.status == JobStatus.RETRYING and job.retry_count == 1

    jobs.claim_next_job(s)
    jobs.fail_job(s, job, error="e2")
    assert job.status == JobStatus.RETRYING and job.retry_count == 2

    jobs.claim_next_job(s)
    jobs.fail_job(s, job, error="e3")  # retry_count=3 >= max_retries → 耗尽
    assert job.status == JobStatus.FAILED and job.retry_count == 3
    assert jobs.is_exhausted(job) is True

    s.refresh(ep)
    assert ep.status == EpisodeStatus.FAILED  # Q3：耗尽后置 Episode FAILED


def test_publish_event_exhaust_keeps_episode():
    s = _session()
    ep = _episode(s, "ep_pe", "gpe")
    transition_episode(s, ep, EpisodeStatus.QUEUED)  # 模拟位于转写之后的阶段
    job = jobs.create_job(s, episode_id=ep.id, job_type=JobType.PUBLISH_EVENT)
    for i in range(3):
        jobs.claim_next_job(s)
        jobs.fail_job(s, job, error=f"e{i}")
    assert job.status == JobStatus.FAILED
    s.refresh(ep)
    assert ep.status != EpisodeStatus.FAILED  # S2：PUBLISH_EVENT 耗尽不置集 FAILED


def test_invalid_job_transition_raises():
    s = _session()
    ep = _episode(s, "ep_i", "gi")
    job = jobs.create_job(s, episode_id=ep.id, job_type=JobType.DOWNLOAD)
    # PENDING 不能直接 complete（须先 RUNNING）
    with pytest.raises(jobs.InvalidJobTransitionError):
        jobs.complete_job(s, job)