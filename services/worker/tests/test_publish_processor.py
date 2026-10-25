"""PUBLISH_EVENT 处理器 + Runner 事件发布任务集成（离线）。"""
from datetime import datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.state_machine import handoff_discovered_episodes, transition_episode
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    EVENT_JOB_FAILED,
    EventIntent,
    EventPublishError,
    NoOpEventPublisher,
)
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorRegistry,
    ProcessorResult,
)
from services.worker.publish_processor import PublishEventProcessor
from services.worker.runner import WorkerRunner


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _count_event_jobs(s, event_type):
    return s.scalar(
        select(func.count()).select_from(ProcessingJob).where(
            ProcessingJob.event_type == event_type
        )
    )


def _publish_job(s):
    return s.execute(
        select(ProcessingJob).where(ProcessingJob.job_type == JobType.PUBLISH_EVENT)
    ).scalars().one()


def _seed_discovered(sf, *, full=True, episode_id="ep1", guid="g1"):
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(
            s, episode_id=episode_id, podcast_id="pod", guid=guid, title="T",
            audio_url=("https://x/a.mp3" if full else None),
            published_at=(datetime(2025, 10, 6, 8, 0) if full else None),
        )
        handoff_discovered_episodes(s)
        s.commit()


def test_publish_episode_discovered_success():
    sf = _sf()
    _seed_discovered(sf, full=True)
    publisher = NoOpEventPublisher()
    registry = ProcessorRegistry()
    registry.register(PublishEventProcessor(publisher))

    outcome = WorkerRunner(registry).run_once(sf, job_types=[JobType.PUBLISH_EVENT])
    assert outcome.status == "succeeded"
    with sf() as s:
        assert _publish_job(s).status == JobStatus.SUCCESS
        assert s.get(Episode, "ep1").status == EpisodeStatus.QUEUED  # 不推进 Episode
    assert len(publisher.published) == 1
    assert publisher.published[0].event_type == EVENT_EPISODE_DISCOVERED


def test_publish_missing_fields_non_retryable_observable_no_recursion():
    sf = _sf()
    _seed_discovered(sf, full=False)  # title/audio_url/published_at 缺失
    publisher = NoOpEventPublisher()
    registry = ProcessorRegistry()
    registry.register(PublishEventProcessor(publisher))

    outcome = WorkerRunner(registry).run_once(sf, job_types=[JobType.PUBLISH_EVENT])
    assert outcome.status == "non_retryable"
    with sf() as s:
        job = _publish_job(s)
        assert job.status == JobStatus.FAILED and job.retry_count == 0  # 不消耗重试、明确终态
        assert "缺少必需字段" in (job.error or "")  # 错误可观察
        assert s.get(Episode, "ep1").status == EpisodeStatus.QUEUED  # S2：不置 Episode FAILED
        assert _count_event_jobs(s, EVENT_JOB_FAILED) == 0  # PUBLISH_EVENT 失败不递归
    assert publisher.published == []  # 未投递


def test_publish_broker_failure_retries_and_s2_on_exhaust():
    sf = _sf()
    _seed_discovered(sf, full=True)

    class _BoomPublisher:
        def publish(self, event):
            raise EventPublishError("broker down")

    registry = ProcessorRegistry()
    registry.register(PublishEventProcessor(_BoomPublisher()))
    runner = WorkerRunner(registry)

    for _ in range(2):
        assert runner.run_once(sf, job_types=[JobType.PUBLISH_EVENT]).status == "failed"
    with sf() as s:
        job = _publish_job(s)
        assert job.status == JobStatus.RETRYING and job.retry_count == 2
        assert s.get(Episode, "ep1").status == EpisodeStatus.QUEUED  # 未 FAILED

    assert runner.run_once(sf, job_types=[JobType.PUBLISH_EVENT]).status == "failed"
    with sf() as s:
        job = _publish_job(s)
        assert job.status == JobStatus.FAILED and job.retry_count == 3
        # S2：PUBLISH_EVENT 耗尽重试也不置 Episode FAILED
        assert s.get(Episode, "ep1").status == EpisodeStatus.QUEUED
        assert _count_event_jobs(s, EVENT_JOB_FAILED) == 0  # 不递归


def _seed_analyzing(sf):
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1")
        episode = s.get(Episode, "ep1")
        transition_episode(s, episode, EpisodeStatus.QUEUED)
        transition_episode(s, episode, EpisodeStatus.DOWNLOADING)
        transition_episode(s, episode, EpisodeStatus.TRANSCRIBING)
        transition_episode(s, episode, EpisodeStatus.TRANSCRIBED)
        jobs.create_job(s, episode_id="ep1", job_type=JobType.ANALYZE)
        s.commit()


def test_finalize_creates_next_pipeline_and_event_tasks_together():
    sf = _sf()
    _seed_analyzing(sf)

    class _Analyzer:
        job_type = JobType.ANALYZE

        def run(self, context):
            return ProcessorResult(
                next_job_type=JobType.INDEX,
                events=[EventIntent(EVENT_EPISODE_DISCOVERED, "ep1")],
            )

    registry = ProcessorRegistry()
    registry.register(_Analyzer())
    outcome = WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE])
    assert outcome.status == "succeeded"
    with sf() as s:
        types = {j.job_type for j in s.execute(select(ProcessingJob)).scalars().all()}
        assert {JobType.ANALYZE, JobType.INDEX, JobType.PUBLISH_EVENT} <= types
        event_job = s.execute(
            select(ProcessingJob).where(ProcessingJob.event_type == EVENT_EPISODE_DISCOVERED)
        ).scalars().one()
        assert event_job.status == JobStatus.PENDING and event_job.event_ref == "ep1"


def test_finalize_failure_rolls_back_both_task_categories():
    sf = _sf()
    _seed_analyzing(sf)

    class _BadAnalyzer:
        job_type = JobType.ANALYZE

        def run(self, context):
            return ProcessorResult(
                next_episode_status=EpisodeStatus.DISCOVERED,  # TRANSCRIBED 无合法路径回到 DISCOVERED → 收尾抛错
                next_job_type=JobType.INDEX,
                events=[EventIntent(EVENT_EPISODE_DISCOVERED, "ep1")],
            )

    registry = ProcessorRegistry()
    registry.register(_BadAnalyzer())
    outcome = WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE])
    assert outcome.status == "error"
    with sf() as s:
        all_jobs = s.execute(select(ProcessingJob)).scalars().all()
        assert len(all_jobs) == 1  # 未创建 INDEX 与 PUBLISH_EVENT
        assert all_jobs[0].status == JobStatus.RUNNING  # 收尾未提交（待回收）
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBED

def test_publish_unknown_event_type_is_non_retryable():
    publisher = NoOpEventPublisher()
    processor = PublishEventProcessor(publisher)
    context = ProcessorContext(
        job_id="j1",
        job_type=JobType.PUBLISH_EVENT,
        episode=None,
        event_type="UnknownEvent",
        event_ref="ref-1",
    )
    with pytest.raises(NonRetryableError):
        processor.run(context)
    assert publisher.published == []  # 未投递


def test_finalize_dedupes_repeated_event_intents():
    sf = _sf()
    _seed_analyzing(sf)

    class _DupAnalyzer:
        job_type = JobType.ANALYZE

        def run(self, context):
            return ProcessorResult(
                events=[
                    EventIntent(EVENT_EPISODE_DISCOVERED, "ep1"),
                    EventIntent(EVENT_EPISODE_DISCOVERED, "ep1"),
                ]
            )

    registry = ProcessorRegistry()
    registry.register(_DupAnalyzer())
    outcome = WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE])
    assert outcome.status == "succeeded"
    with sf() as s:
        # 相同 (event_type, event_ref) 的重复意图只落一行（uq_job_event 唯一约束下的幂等）
        assert _count_event_jobs(s, EVENT_EPISODE_DISCOVERED) == 1