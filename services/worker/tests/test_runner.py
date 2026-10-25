"""Worker 执行骨架测试（SQLite，离线；不访问外网/Kafka/ES）。"""
from datetime import datetime

from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.state_machine import handoff_discovered_episodes
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.processors import (
    PlaceholderDownloadProcessor,
    ProcessorRegistry,
)
from services.worker.runner import WorkerRunner, requeue_stale_jobs


def _session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _seed_queued_episode(sf, episode_id: str = "ep1", guid: str = "g1") -> None:
    """创建 podcast+episode 并 handoff（DQEUED + DOWNLOAD/PENDING 任务）。"""
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id=episode_id, podcast_id="pod", guid=guid)
        handoff_discovered_episodes(s)
        s.commit()


class _FailingProcessor:
    job_type = JobType.DOWNLOAD

    def run(self, context):
        raise RuntimeError("boom")


def test_registry_register_and_lookup():
    reg = ProcessorRegistry()
    reg.register(PlaceholderDownloadProcessor())
    assert reg.get(JobType.DOWNLOAD).job_type == JobType.DOWNLOAD
    assert reg.registered_types() == [JobType.DOWNLOAD]
    assert reg.get(JobType.TRANSCRIBE) is None


def test_run_once_success_transitions_and_completes():
    sf = _session_factory()
    _seed_queued_episode(sf)
    reg = ProcessorRegistry()
    reg.register(PlaceholderDownloadProcessor())

    outcome = WorkerRunner(reg).run_once(sf)
    assert outcome.status == "succeeded"

    with sf() as s:
        job = s.execute(
            select(ProcessingJob).where(ProcessingJob.job_type == JobType.DOWNLOAD)
        ).scalars().one()
        assert job.status == JobStatus.SUCCESS and job.finished_at is not None
        assert s.get(Episode, "ep1").status == EpisodeStatus.DOWNLOADING

    # handoff 还同事务创建了 EpisodeDiscovered 发布任务（PENDING）
    with sf() as s:
        event_job = s.execute(
            select(ProcessingJob).where(ProcessingJob.event_type == "EpisodeDiscovered")
        ).scalars().one()
        assert event_job.status == JobStatus.PENDING


def test_run_once_no_task_returns_safely():
    sf = _session_factory()
    reg = ProcessorRegistry()
    reg.register(PlaceholderDownloadProcessor())
    assert WorkerRunner(reg).run_once(sf).status == "no_task"


def test_failure_retry_then_exhaust():
    sf = _session_factory()
    _seed_queued_episode(sf)
    reg = ProcessorRegistry()
    reg.register(_FailingProcessor())
    runner = WorkerRunner(reg)

    for _ in range(2):
        assert runner.run_once(sf).status == "failed"

    with sf() as s:
        job = s.execute(
            select(ProcessingJob).where(ProcessingJob.job_type == JobType.DOWNLOAD)
        ).scalars().one()
        assert job.status == JobStatus.RETRYING and job.retry_count == 2
        # Episode 不应过早进入最终 FAILED
        assert s.get(Episode, "ep1").status == EpisodeStatus.QUEUED

    assert runner.run_once(sf).status == "failed"  # 第 3 次 → 耗尽
    with sf() as s:
        job = s.execute(
            select(ProcessingJob).where(ProcessingJob.job_type == JobType.DOWNLOAD)
        ).scalars().one()
        assert job.status == JobStatus.FAILED and job.retry_count == 3
        assert s.get(Episode, "ep1").status == EpisodeStatus.FAILED
        # 终态失败 → 同事务创建 JobFailed 发布任务，且关联原始失败 job
        failed_event = s.execute(
            select(ProcessingJob).where(ProcessingJob.event_type == "JobFailed")
        ).scalars().one()
        assert failed_event.status == JobStatus.PENDING
        assert failed_event.event_ref == job.id


def test_failure_persisted_and_not_left_running():
    sf = _session_factory()
    _seed_queued_episode(sf)
    reg = ProcessorRegistry()
    reg.register(_FailingProcessor())
    WorkerRunner(reg).run_once(sf)

    with sf() as s:
        job = s.execute(
            select(ProcessingJob).where(ProcessingJob.job_type == JobType.DOWNLOAD)
        ).scalars().one()
        assert job.status == JobStatus.RETRYING  # 失败已独立提交、未停留在 RUNNING
        assert job.error is not None


def test_unregistered_job_type_not_claimed():
    sf = _session_factory()
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="epx", podcast_id="pod", guid="gx")
        jobs.create_job(s, episode_id="epx", job_type=JobType.TRANSCRIBE)
        s.commit()

    reg = ProcessorRegistry()
    reg.register(PlaceholderDownloadProcessor())  # 仅注册 DOWNLOAD
    assert WorkerRunner(reg).run_once(sf).status == "no_task"

    with sf() as s:
        job = s.execute(select(ProcessingJob)).scalars().one()
        assert job.status == JobStatus.PENDING  # 未被领取，保持 PENDING


def test_requeue_stale_only_after_timeout():
    sf = _session_factory()
    _seed_queued_episode(sf)
    with sf() as s:
        job = jobs.claim_next_job(s, job_type=JobType.DOWNLOAD)  # → RUNNING
        job_id = job.id
        s.commit()

    # 未超时 → 不回收
    assert requeue_stale_jobs(sf, older_than_seconds=3600).reclaimed == 0
    with sf() as s:
        assert s.get(ProcessingJob, job_id).status == JobStatus.RUNNING

    # 置为很久以前的 started_at → 回收（按一次失败计数）
    with sf() as s:
        s.execute(
            update(ProcessingJob)
            .where(ProcessingJob.id == job_id)
            .values(started_at=datetime(2000, 1, 1))
        )
        s.commit()

    assert requeue_stale_jobs(sf, older_than_seconds=60).reclaimed == 1
    with sf() as s:
        job = s.get(ProcessingJob, job_id)
        assert job.status == JobStatus.RETRYING and job.retry_count == 1