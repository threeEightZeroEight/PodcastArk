"""主题版本化发布的发布状态机与有效版本读取测试（SQLite，离线）。"""
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db import topic_releases as tr
from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.db.segments import replace_episode_segments
from services.api.app.db.topic_releases import TopicReleaseError
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.api.app.models.topic_release import TopicReleaseStatus
from services.worker.analysis_types import SegmentSnapshot
from services.worker.runner import WorkerRunner


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _seed_episode_with_segments(sf):
    with sf() as s:
        get_or_create_podcast(s, podcast_id="pod")
        get_or_create_episode(s, episode_id="ep1", podcast_id="pod", guid="g1")
        s.commit()
    with sf() as s:
        replace_episode_segments(
            s,
            episode_id="ep1",
            segments=[
                SegmentSnapshot(id="ep1_seg0", episode_id="ep1", start_ms=0, end_ms=10, text="a"),
                SegmentSnapshot(id="ep1_seg1", episode_id="ep1", start_ms=10, end_ms=20, text="b"),
            ],
            language="en",
        )
        s.commit()


def _stage_release(sf, release_id, topic_id, segment_ids=("ep1_seg0", "ep1_seg1")):
    with sf() as s:
        tr.begin_release(s, release_id=release_id, run_id=f"run_{release_id}")
        tr.add_topic(s, release_id=release_id, topic_id=topic_id, name=f"Topic {topic_id}")
        for sid in segment_ids:
            tr.add_segment_topic(s, release_id=release_id, segment_id=sid, topic_id=topic_id, score=1.0)
        s.commit()


# ---- 状态机 ----

def test_begin_publish_and_pointer_switch():
    sf = _sf()
    _stage_release(sf, "rel1", "t1")
    with sf() as s:
        tr.publish_release(s, "rel1")
        s.commit()
    with sf() as s:
        assert tr.active_release_id(s) == "rel1"
        assert tr.get_release(s, "rel1").status == TopicReleaseStatus.PUBLISHED


def test_repeat_begin_reuses_staging():
    sf = _sf()
    with sf() as s:
        first = tr.begin_release(s, release_id="rel1", run_id="run1")
        again = tr.begin_release(s, release_id="rel1", run_id="run1")
        assert first is again and again.status == TopicReleaseStatus.STAGING


def test_begin_after_publish_is_rejected():
    sf = _sf()
    _stage_release(sf, "rel1", "t1")
    with sf() as s:
        tr.publish_release(s, "rel1")
        s.commit()
    with sf() as s:
        with pytest.raises(TopicReleaseError):
            tr.begin_release(s, release_id="rel1", run_id="run1")


def test_publish_empty_release_fails_and_pointer_unchanged():
    sf = _sf()
    with sf() as s:
        tr.begin_release(s, release_id="empty", run_id="runE")
        s.commit()
    with sf() as s:
        with pytest.raises(TopicReleaseError):
            tr.publish_release(s, "empty")
        s.rollback()
    with sf() as s:
        assert tr.active_release_id(s) is None  # 仍未发布、无有效版本
        assert tr.get_release(s, "empty").status == TopicReleaseStatus.STAGING


def test_publish_with_dangling_link_fails():
    sf = _sf()
    with sf() as s:
        tr.begin_release(s, release_id="bad", run_id="runB")
        tr.add_topic(s, release_id="bad", topic_id="tb", name="TB")
        tr.add_segment_topic(s, release_id="bad", segment_id="s1", topic_id="orphan", score=1.0)
        s.commit()
    with sf() as s:
        with pytest.raises(TopicReleaseError):
            tr.publish_release(s, "bad")
        s.rollback()
    with sf() as s:
        assert tr.active_release_id(s) is None


def test_publish_supersedes_previous_to_obsolete():
    sf = _sf()
    _stage_release(sf, "rel1", "t1")
    _stage_release(sf, "rel2", "t2")
    with sf() as s:
        tr.publish_release(s, "rel1")
        s.commit()
    with sf() as s:
        tr.publish_release(s, "rel2")
        s.commit()
    with sf() as s:
        assert tr.active_release_id(s) == "rel2"
        assert tr.get_release(s, "rel1").status == TopicReleaseStatus.OBSOLETE


# ---- 清理 ----

def test_prunable_keeps_two_and_excludes_active():
    sf = _sf()
    for rel, topic in (("rel1", "t1"), ("rel2", "t2"), ("rel3", "t3")):
        _stage_release(sf, rel, topic)
        with sf() as s:
            tr.publish_release(s, rel)
            s.commit()
    with sf() as s:
        prunable = [r.release_id for r in tr.prunable_releases(s, keep=2)]
        assert prunable == ["rel1"]  # 保留 rel2/rel3（含 active）


def test_delete_active_release_is_rejected():
    sf = _sf()
    _stage_release(sf, "rel1", "t1")
    with sf() as s:
        tr.publish_release(s, "rel1")
        s.commit()
    with sf() as s:
        with pytest.raises(TopicReleaseError):
            tr.delete_release(s, "rel1")


def test_delete_creates_rows_removed_for_prunable():
    sf = _sf()
    for rel, topic in (("rel1", "t1"), ("rel2", "t2"), ("rel3", "t3")):
        _stage_release(sf, rel, topic)
        with sf() as s:
            tr.publish_release(s, rel)
            s.commit()
    with sf() as s:
        tr.delete_release(s, "rel1")
        s.commit()
    with sf() as s:
        assert tr.get_release(s, "rel1") is None
        assert s.get(Topic, "t1") is None
        assert s.scalar(select(func.count()).select_from(SegmentTopic)) == 4  # rel1 的 2 条已删
        # 有效版本不受影响
        assert tr.active_release_id(s) == "rel3"
        assert s.get(Topic, "t3") is not None


# ---- 有效版本读取 ----

def test_snapshots_read_only_active_release():
    sf = _sf()
    _seed_episode_with_segments(sf)
    _stage_release(sf, "rel1", "t1")
    _stage_release(sf, "rel2", "t2")
    with sf() as s:
        tr.publish_release(s, "rel1")
        s.commit()
    with sf() as s:
        tr.publish_release(s, "rel2")
        s.commit()

    index_snapshot = WorkerRunner._load_index_snapshot(sf, "ep1")
    assert index_snapshot.topic_ids == ["t2"]  # 仅当前有效版本
    assert all(seg.topic_ids == ["t2"] for seg in index_snapshot.segments)

    event_snapshot = WorkerRunner._load_segment_analyzed_snapshot(sf, "ep1")
    assert event_snapshot.topic_ids == ["t2"]


def test_no_active_release_reads_no_topics():
    sf = _sf()
    _seed_episode_with_segments(sf)
    index_snapshot = WorkerRunner._load_index_snapshot(sf, "ep1")
    assert index_snapshot.topic_ids == []
    assert all(seg.topic_ids == [] for seg in index_snapshot.segments)
    event_snapshot = WorkerRunner._load_segment_analyzed_snapshot(sf, "ep1")
    assert event_snapshot.topic_ids == []