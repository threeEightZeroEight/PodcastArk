"""Analyzer 处理器 + Runner 闭环测试（SQLite，离线；无真实模型/LLM/Kafka）。"""
import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs, topic_releases
from services.api.app.db.analysis import persist_analysis
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.segments import replace_episode_segments
from services.api.app.db.state_machine import transition_episode
from services.api.app.db.topic_releases import active_release_id
from services.api.app.models.claim import Claim
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.worker import main
from services.worker.analysis_types import SegmentSnapshot
from services.worker.analyze_processor import AnalyzerProcessor
from services.worker.analyzers import (
    AnalyzerError,
    FakeClaimExtractor,
    FakeEmbeddingProvider,
    FakeSummaryProvider,
    FakeTopicProvider,
)
from services.worker.events import EVENT_SEGMENT_ANALYZED, NoOpEventPublisher
from services.worker.processors import (
    EpisodeSnapshot,
    NonRetryableError,
    ProcessorContext,
    ProcessorRegistry,
)
from services.worker.publish_processor import PublishEventProcessor
from services.worker.runner import WorkerRunner
from services.worker.storage import LocalFilesystemAudioStore, audio_key
from services.worker.transcribe_processor import TranscribeProcessor
from services.worker.transcriber import FakeTranscriber


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _seg(start_ms, end_ms, text, index):
    return SegmentSnapshot(
        id=f"ep1_seg{index}", episode_id="ep1", start_ms=start_ms, end_ms=end_ms,
        text=text, language="en",
    )


def _seed_segments(session, episode_id="ep1"):
    replace_episode_segments(
        session,
        episode_id=episode_id,
        segments=[_seg(0, 1000, "alpha", 0), _seg(1000, 2000, "beta", 1)],
        language="en",
    )


def _seed_analyze(sf, *, with_segments=True, with_job=True):
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1")
        episode = s.get(Episode, "ep1")
        transition_episode(s, episode, EpisodeStatus.QUEUED)
        transition_episode(s, episode, EpisodeStatus.DOWNLOADING)
        transition_episode(s, episode, EpisodeStatus.TRANSCRIBING)
        transition_episode(s, episode, EpisodeStatus.TRANSCRIBED)
        if with_segments:
            _seed_segments(s)
        if with_job:
            jobs.create_job(s, episode_id="ep1", job_type=JobType.ANALYZE)
        s.commit()


def _analyzer(**overrides):
    return AnalyzerProcessor(
        overrides.get("embedding_provider", FakeEmbeddingProvider()),
        overrides.get("topic_provider", FakeTopicProvider()),
        overrides.get("claim_extractor", FakeClaimExtractor()),
        overrides.get("summary_provider", FakeSummaryProvider()),
    )


def _episode_snap():
    return EpisodeSnapshot(
        id="ep1", podcast_id="pod", guid="g1", audio_url=None,
        status=EpisodeStatus.TRANSCRIBED, title="t",
    )


def _seg_snaps():
    return [_seg(0, 1000, "alpha", 0), _seg(1000, 2000, "beta", 1)]


def _counts(sf):
    with sf() as s:
        return {
            "topics": s.scalar(select(func.count()).select_from(Topic)),
            "segment_topics": s.scalar(select(func.count()).select_from(SegmentTopic)),
            "claims": s.scalar(select(func.count()).select_from(Claim)),
            "segment_embeddings": s.scalar(
                select(func.count()).select_from(VectorEmbedding).where(
                    VectorEmbedding.kind == EmbeddingKind.SEGMENT
                )
            ),
            "topic_embeddings": s.scalar(
                select(func.count()).select_from(VectorEmbedding).where(
                    VectorEmbedding.kind == EmbeddingKind.TOPIC
                )
            ),
        }


# ---- 单元：AnalyzerProcessor ----

def test_run_returns_analysis_event_and_next_job():
    result = _analyzer().run(
        ProcessorContext(job_id="j1", job_type=JobType.ANALYZE, episode=_episode_snap(), segments=_seg_snaps())
    )
    assert result.next_episode_status == EpisodeStatus.ANALYZING
    assert result.next_job_type == JobType.INDEX
    assert result.analysis is not None
    assert result.analysis.analyzed_segment_ids == ["ep1_seg0", "ep1_seg1"]
    assert len(result.analysis.claims) == 2
    assert len(result.analysis.embeddings) == 2 + len(result.analysis.topics)
    assert len(result.events) == 1
    assert result.events[0].event_type == EVENT_SEGMENT_ANALYZED
    assert result.events[0].event_ref == "ep1"


def test_no_segments_is_non_retryable():
    with pytest.raises(NonRetryableError):
        _analyzer().run(
            ProcessorContext(job_id="j1", job_type=JobType.ANALYZE, episode=_episode_snap(), segments=[])
        )


def test_dimension_mismatch_is_non_retryable():
    class _BadDim:
        model, dim = "bad", 4

        def embed(self, texts):
            return [[0.0, 0.0, 0.0] for _ in texts]

    with pytest.raises(NonRetryableError):
        _analyzer(embedding_provider=_BadDim()).run(
            ProcessorContext(job_id="j1", job_type=JobType.ANALYZE, episode=_episode_snap(), segments=_seg_snaps())
        )


def test_provider_transient_error_propagates():
    class _Boom:
        model, dim = "boom", 8

        def embed(self, texts):
            raise AnalyzerError("temporary")

    with pytest.raises(AnalyzerError):
        _analyzer(embedding_provider=_Boom()).run(
            ProcessorContext(job_id="j1", job_type=JobType.ANALYZE, episode=_episode_snap(), segments=_seg_snaps())
        )


# ---- 持久化幂等 ----

def test_persist_analysis_is_idempotent():
    sf = _sf()
    _seed_analyze(sf, with_job=False)
    analysis = _analyzer().run(
        ProcessorContext(job_id="j1", job_type=JobType.ANALYZE, episode=_episode_snap(), segments=_seg_snaps())
    ).analysis

    with sf() as s:
        persist_analysis(s, episode_id="ep1", analysis=analysis)
        s.commit()
    first = _counts(sf)

    with sf() as s:
        persist_analysis(s, episode_id="ep1", analysis=analysis)
        s.commit()
    second = _counts(sf)

    assert first == second
    # 只写 claims 与 SEGMENT 向量；**不写** topics / segment_topics / TOPIC 向量（Spark 权威）
    assert first["segment_embeddings"] == 2 and first["claims"] == 2
    assert first["topics"] == 0 and first["segment_topics"] == 0 and first["topic_embeddings"] == 0


def test_analyzer_does_not_touch_published_topics():
    """在线 Analyzer 不得创建/删除/覆盖 Spark 已发布的全局主题与关联。"""
    sf = _sf()
    _seed_analyze(sf)
    with sf() as s:
        topic_releases.begin_release(s, release_id="rel1", run_id="run1")
        topic_releases.add_topic(
            s, release_id="rel1", topic_id="spark_t1", name="SparkTopic",
            embedding_id="TOPIC_spark_t1",
        )
        topic_releases.add_segment_topic(
            s, release_id="rel1", segment_id="ep1_seg0", topic_id="spark_t1", score=0.9
        )
        topic_releases.publish_release(s, "rel1")
        s.commit()

    registry = ProcessorRegistry()
    registry.register(_analyzer())
    assert WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE]).status == "succeeded"

    with sf() as s:
        topic = s.get(Topic, "spark_t1")
        assert topic is not None and topic.name == "SparkTopic" and topic.release_id == "rel1"
        links = s.execute(
            select(SegmentTopic).where(SegmentTopic.topic_id == "spark_t1")
        ).scalars().all()
        assert len(links) == 1 and links[0].release_id == "rel1"  # 已发布关联未被删除
        assert active_release_id(s) == "rel1"
        # FakeTopicProvider 的临时主题未污染全局表
        assert s.get(Topic, "spark_t1") is not None
        assert s.scalar(select(func.count()).select_from(Topic)) == 1


# ---- 集成：Runner 全链 ----

def test_runner_success_persists_chains_and_advances():
    sf = _sf()
    _seed_analyze(sf)
    registry = ProcessorRegistry()
    registry.register(_analyzer())

    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE])
    assert out.status == "succeeded"

    with sf() as s:
        episode = s.get(Episode, "ep1")
        assert episode.status == EpisodeStatus.ANALYZING
        assert episode.summary is not None
        by_type = {}
        for job in s.execute(select(ProcessingJob)).scalars().all():
            by_type.setdefault(job.job_type, job)
        assert by_type[JobType.ANALYZE].status == JobStatus.SUCCESS
        assert by_type[JobType.INDEX].status == JobStatus.PENDING
        event_job = s.execute(
            select(ProcessingJob).where(ProcessingJob.event_type == EVENT_SEGMENT_ANALYZED)
        ).scalars().one()
        assert event_job.status == JobStatus.PENDING and event_job.event_ref == "ep1"

    counts = _counts(sf)
    assert counts["segment_embeddings"] == 2 and counts["claims"] == 2


def test_runner_no_segments_is_terminal():
    sf = _sf()
    _seed_analyze(sf, with_segments=False)
    registry = ProcessorRegistry()
    registry.register(_analyzer())

    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE])
    assert out.status == "non_retryable"
    with sf() as s:
        job = s.execute(select(ProcessingJob).where(ProcessingJob.job_type == JobType.ANALYZE)).scalars().one()
        assert job.status == JobStatus.FAILED and job.retry_count == 0


def test_runner_provider_transient_error_is_retryable():
    sf = _sf()
    _seed_analyze(sf)

    class _Boom:
        model, dim = "boom", 8

        def embed(self, texts):
            raise AnalyzerError("temporary")

    registry = ProcessorRegistry()
    registry.register(_analyzer(embedding_provider=_Boom()))
    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.ANALYZE])
    assert out.status == "failed"
    with sf() as s:
        job = s.execute(select(ProcessingJob).where(ProcessingJob.job_type == JobType.ANALYZE)).scalars().one()
        assert job.status == JobStatus.RETRYING and job.retry_count == 1
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBED


def test_runner_publishes_segment_analyzed_from_snapshot():
    sf = _sf()
    _seed_analyze(sf)
    publisher = NoOpEventPublisher()
    registry = ProcessorRegistry()
    registry.register(_analyzer())
    registry.register(PublishEventProcessor(publisher))
    runner = WorkerRunner(registry)

    assert runner.run_once(sf, job_types=[JobType.ANALYZE]).status == "succeeded"
    assert runner.run_once(sf, job_types=[JobType.PUBLISH_EVENT]).status == "succeeded"

    assert len(publisher.published) == 1
    event = publisher.published[0]
    assert event.event_type == EVENT_SEGMENT_ANALYZED
    assert event.payload["episode_id"] == "ep1"
    assert set(event.payload["analyzed_segment_ids"]) == {"ep1_seg0", "ep1_seg1"}
    assert event.payload["summary_ref"] == "mysql://episodes/ep1#summary"


def test_transcribe_chains_analyze_job(tmp_path):
    sf = _sf()
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1", audio_url="https://x/a.mp3")
        episode = s.get(Episode, "ep1")
        transition_episode(s, episode, EpisodeStatus.QUEUED)
        transition_episode(s, episode, EpisodeStatus.DOWNLOADING)
        transition_episode(s, episode, EpisodeStatus.TRANSCRIBING)
        jobs.create_job(s, episode_id="ep1", job_type=JobType.TRANSCRIBE)
        s.execute(update(Podcast).where(Podcast.id == "pod").values(allowed_for_processing=True))
        s.commit()

    store = LocalFilesystemAudioStore(tmp_path)
    store.save(audio_key("pod", "ep1", ".mp3"), [b"audio"])
    registry = ProcessorRegistry()
    registry.register(TranscribeProcessor(store, FakeTranscriber(segment_count=2)))

    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.TRANSCRIBE])
    assert out.status == "succeeded"
    with sf() as s:
        types = {j.job_type for j in s.execute(select(ProcessingJob)).scalars().all()}
        assert JobType.ANALYZE in types
        assert s.get(Episode, "ep1").status == EpisodeStatus.TRANSCRIBED


# ---- 装配：默认关闭 ----

def test_analyzer_disabled_by_default(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    registry = main.build_default_registry(store=store, publisher=NoOpEventPublisher())
    assert registry.get(JobType.ANALYZE) is None
    assert main._build_analyzer({}) is None


def test_analyzer_enabled_registers_processor(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    analyzer = main._build_analyzer({"ANALYZE_ENABLED": "true"})
    assert analyzer is not None
    registry = main.build_default_registry(
        store=store, publisher=NoOpEventPublisher(), analyzer=analyzer
    )
    assert registry.get(JobType.ANALYZE).job_type == JobType.ANALYZE