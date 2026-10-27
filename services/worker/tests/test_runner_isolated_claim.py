"""`run_once(only_job_id=...)` 精确隔离领取测试（SQLite，离线）。"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.events import NoOpEventPublisher
from services.worker.processors import ProcessorRegistry
from services.worker.publish_processor import PublishEventProcessor
from services.worker.runner import WorkerRunner


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _seed_publish_job(sf, event_ref):
    with sf() as session:
        job = jobs.create_job(
            session,
            episode_id=None,
            job_type=JobType.PUBLISH_EVENT,
            event_type="EpisodeDiscovered",
            event_ref=event_ref,
        )
        session.commit()
        return job.id


def _registry():
    registry = ProcessorRegistry()
    registry.register(PublishEventProcessor(NoOpEventPublisher()))
    return registry


def test_only_job_id_claims_exact_job_and_leaves_others_pending():
    sf = _sf()
    other = _seed_publish_job(sf, "ref-other")
    target = _seed_publish_job(sf, "ref-target")
    assert other != target

    outcome = WorkerRunner(_registry()).run_once(
        sf, job_types=[JobType.PUBLISH_EVENT], only_job_id=target
    )

    assert outcome.job_id == target  # 精确领取的是指定 job，而非 id 最小的其他 job
    with sf() as session:
        # 未指定的任务必须保持 PENDING（未被触碰）
        assert session.get(ProcessingJob, other).status == JobStatus.PENDING
        # 目标被处理（无 episode 快照 → 终态 non_retryable → FAILED）
        assert session.get(ProcessingJob, target).status in (
            JobStatus.FAILED,
            JobStatus.SUCCESS,
        )


def test_only_job_id_non_pending_returns_no_task():
    sf = _sf()
    job_id = _seed_publish_job(sf, "ref-done")
    with sf() as session:
        session.get(ProcessingJob, job_id).status = JobStatus.SUCCESS
        session.commit()

    outcome = WorkerRunner(_registry()).run_once(
        sf, job_types=[JobType.PUBLISH_EVENT], only_job_id=job_id
    )
    assert outcome.status == "no_task" and outcome.job_id is None


def test_only_job_id_of_unregistered_type_is_not_claimed():
    sf = _sf()
    job_id = _seed_publish_job(sf, "ref-unreg")
    # 注册表不含 PUBLISH_EVENT → candidate_types 为空 → no_task，且不领取该 job
    registry = ProcessorRegistry()
    outcome = WorkerRunner(registry).run_once(
        sf, job_types=[JobType.PUBLISH_EVENT], only_job_id=job_id
    )
    assert outcome.status == "no_task"
    with sf() as session:
        assert session.get(ProcessingJob, job_id).status == JobStatus.PENDING