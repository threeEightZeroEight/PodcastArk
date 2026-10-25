"""Indexer 处理器 + Runner 闭环测试（SQLite + Fake ES，离线；无真实 ES/网络）。"""
import struct

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import jobs
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.segments import replace_episode_segments
from services.api.app.db.state_machine import transition_episode
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.worker import main
from services.worker.analysis_types import SegmentSnapshot
from services.worker.events import EVENT_INDEX_UPDATED, NoOpEventPublisher
from services.worker.index_processor import IndexProcessor
from services.worker.index_types import IndexEpisodeMeta, IndexSegment, IndexSnapshot
from services.worker.processors import (
    EpisodeSnapshot,
    ProcessorContext,
    ProcessorRegistry,
)
from services.worker.publish_processor import PublishEventProcessor
from services.worker.runner import WorkerRunner
from services.worker.search_index import (
    EPISODE_INDEX_MAPPINGS,
    SEGMENT_INDEX_MAPPINGS,
    FakeSearchIndexClient,
    SearchIndexError,
    build_episode_document,
    build_segment_documents,
    ensure_physical_indexes,
    physical_index,
    switch_aliases,
)
from services.worker.storage import LocalFilesystemAudioStore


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


def _seed_index(sf, *, with_segments=True, with_vectors=True, with_job=True):
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod", title="Pod")
        get_or_create_episode(
            s, episode_id="ep1", podcast_id="pod", guid="g1",
            audio_url="https://x/a.mp3", duration_sec=3600,
        )
        episode = s.get(Episode, "ep1")
        for status in (
            EpisodeStatus.QUEUED, EpisodeStatus.DOWNLOADING, EpisodeStatus.TRANSCRIBING,
            EpisodeStatus.TRANSCRIBED, EpisodeStatus.ANALYZING,
        ):
            transition_episode(s, episode, status)
        if with_segments:
            replace_episode_segments(
                s,
                episode_id="ep1",
                segments=[_seg(0, 1000, "alpha", 0), _seg(1000, 2000, "beta", 1)],
                language="en",
            )
            s.add(Topic(id="t1", name="Topic One"))
            s.flush()
            s.add(SegmentTopic(segment_id="ep1_seg0", topic_id="t1", score=1.0))
            s.add(SegmentTopic(segment_id="ep1_seg1", topic_id="t1", score=1.0))
            if with_vectors:
                blob = struct.pack("<8f", *([0.5] * 8))
                for sid in ("ep1_seg0", "ep1_seg1"):
                    s.add(
                        VectorEmbedding(
                            id=f"SEGMENT_{sid}", ref_id=sid, kind=EmbeddingKind.SEGMENT,
                            dim=8, model="fake", embedding=blob,
                        )
                    )
        if with_job:
            jobs.create_job(s, episode_id="ep1", job_type=JobType.INDEX)
        s.commit()


def _episode_snap():
    return EpisodeSnapshot(
        id="ep1", podcast_id="pod", guid="g1", audio_url="https://x/a.mp3",
        status=EpisodeStatus.ANALYZING, title="T", duration_sec=3600,
    )


def _snapshot():
    return IndexSnapshot(
        episode=IndexEpisodeMeta(
            episode_id="ep1", podcast_id="pod", title="T", description="D",
            author="A", category="C", podcast_title="Pod",
            duration_sec=3600, audio_url="https://x/a.mp3",
        ),
        segments=[
            IndexSegment(
                segment_id="s1", start_ms=0, end_ms=1000, text="x",
                vector=[0.1] * 8, topic_ids=["t1"], topic_names=["N"],
            )
        ],
        topic_ids=["t1"],
    )


# ---- 单元：文档构建 ----

def test_build_episode_document_fields():
    meta = IndexEpisodeMeta(
        episode_id="ep1", podcast_id="pod", title="T", description="D",
        author="A", category="C", podcast_title="Pod",
        duration_sec=3600, audio_url="https://x/a.mp3",
    )
    doc = build_episode_document(meta, ["t1", "t2"])
    assert set(doc.keys()) == set(EPISODE_INDEX_MAPPINGS["properties"].keys())
    assert doc["episode_id"] == "ep1" and doc["topic_ids"] == ["t1", "t2"]
    assert doc["duration_sec"] == 3600


def test_build_segment_documents_fields():
    documents = build_segment_documents(_snapshot())
    assert len(documents) == 1
    doc_id, doc = documents[0]
    assert doc_id == "s1"
    assert set(doc.keys()) == set(SEGMENT_INDEX_MAPPINGS["properties"].keys())
    assert doc["text_vector"] == [0.1] * 8
    assert doc["duration_ms"] == 3600000
    assert doc["topics"] == ["N"] and doc["topic_ids"] == ["t1"]
    assert doc["episode_id"] == "ep1" and doc["podcast_title"] == "Pod"


# ---- 单元：版本与别名 ----

def test_alias_switch_is_single_atomic_request():
    client = FakeSearchIndexClient()
    ensure_physical_indexes(client, version=3)
    assert client.has_index(physical_index("episode_index", 3))
    assert client.has_index(physical_index("segment_index", 3))

    switch_aliases(client, version=3, previous_version=2)

    assert client.resolve_alias("episode_index") == "episode_index_v3"
    assert client.resolve_alias("segment_index") == "segment_index_v3"
    assert len(client.alias_requests) == 1  # 单请求原子
    actions = client.alias_requests[0]
    assert {"add": {"index": "episode_index_v3", "alias": "episode_index"}} in actions
    assert {"remove": {"index": "episode_index_v2", "alias": "episode_index"}} in actions
    assert {"add": {"index": "segment_index_v3", "alias": "segment_index"}} in actions
    assert {"remove": {"index": "segment_index_v2", "alias": "segment_index"}} in actions
    # 生产索引未被删除
    assert client.has_index("segment_index_v3") and client.has_index("episode_index_v3")


def test_alias_bootstrap_without_previous_version():
    client = FakeSearchIndexClient()
    ensure_physical_indexes(client, version=1)
    switch_aliases(client, version=1)
    assert client.resolve_alias("episode_index") == "episode_index_v1"
    assert client.resolve_alias("segment_index") == "segment_index_v1"
    assert all("add" in action for action in client.alias_requests[0])  # 无 remove


# ---- 单元：幂等写入 ----

def test_index_write_is_idempotent():
    client = FakeSearchIndexClient()
    processor = IndexProcessor(client)
    context = ProcessorContext(
        job_id="j1", job_type=JobType.INDEX, episode=_episode_snap(), index_snapshot=_snapshot()
    )
    processor.run(context)
    processor.run(context)
    assert len(client.documents("segment_index")) == 1  # 覆盖、不重复
    assert len(client.documents("episode_index")) == 1


# ---- 集成：Runner 全链 ----

def test_index_success_writes_docs_advances_and_timestamps():
    sf = _sf()
    _seed_index(sf)
    client = FakeSearchIndexClient()
    registry = ProcessorRegistry()
    registry.register(IndexProcessor(client))

    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.INDEX])
    assert out.status == "succeeded"

    with sf() as s:
        episode = s.get(Episode, "ep1")
        assert episode.status == EpisodeStatus.INDEXED
        assert episode.metadata_indexed_at is not None and episode.full_indexed_at is not None
        job = s.execute(select(ProcessingJob).where(ProcessingJob.job_type == JobType.INDEX)).scalars().one()
        assert job.status == JobStatus.SUCCESS
        event_job = s.execute(
            select(ProcessingJob).where(ProcessingJob.event_type == EVENT_INDEX_UPDATED)
        ).scalars().one()
        assert event_job.status == JobStatus.PENDING and event_job.event_ref == "ep1"

    assert len(client.documents("segment_index")) == 2
    assert len(client.documents("episode_index")) == 1


def test_index_no_segments_is_terminal():
    sf = _sf()
    _seed_index(sf, with_segments=False)
    registry = ProcessorRegistry()
    registry.register(IndexProcessor(FakeSearchIndexClient()))

    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.INDEX])
    assert out.status == "non_retryable"
    with sf() as s:
        job = s.execute(select(ProcessingJob).where(ProcessingJob.job_type == JobType.INDEX)).scalars().one()
        assert job.status == JobStatus.FAILED and job.retry_count == 0


class _BoomClient(FakeSearchIndexClient):
    def index_document(self, *args, **kwargs):
        raise SearchIndexError("es down")


def test_index_client_transient_error_is_retryable():
    sf = _sf()
    _seed_index(sf)
    registry = ProcessorRegistry()
    registry.register(IndexProcessor(_BoomClient()))

    out = WorkerRunner(registry).run_once(sf, job_types=[JobType.INDEX])
    assert out.status == "failed"
    with sf() as s:
        job = s.execute(select(ProcessingJob).where(ProcessingJob.job_type == JobType.INDEX)).scalars().one()
        assert job.status == JobStatus.RETRYING and job.retry_count == 1
        assert s.get(Episode, "ep1").status == EpisodeStatus.ANALYZING  # 未过早推进/FAILED


def test_index_updated_published_from_snapshot():
    sf = _sf()
    _seed_index(sf)
    publisher = NoOpEventPublisher()
    registry = ProcessorRegistry()
    registry.register(IndexProcessor(FakeSearchIndexClient()))
    registry.register(PublishEventProcessor(publisher))
    runner = WorkerRunner(registry)

    assert runner.run_once(sf, job_types=[JobType.INDEX]).status == "succeeded"
    assert runner.run_once(sf, job_types=[JobType.PUBLISH_EVENT]).status == "succeeded"

    assert len(publisher.published) == 1
    event = publisher.published[0]
    assert event.event_type == EVENT_INDEX_UPDATED
    assert event.payload["episode_id"] == "ep1"
    assert event.payload["indexed_segments"] == 2
    assert event.payload["index_name"] == "segment_index"
    assert event.payload["took_ms"] == 0  # 不可从 MySQL 重建，发布快照取 0


# ---- 装配：默认关闭 / fail-fast ----

def test_indexer_disabled_by_default(tmp_path):
    store = LocalFilesystemAudioStore(tmp_path)
    registry = main.build_default_registry(store=store, publisher=NoOpEventPublisher())
    assert registry.get(JobType.INDEX) is None
    assert main._build_indexer({}) is None


def test_indexer_enabled_fails_fast_without_real_client():
    with pytest.raises(RuntimeError):
        main._build_indexer({"INDEX_ENABLED": "true"})