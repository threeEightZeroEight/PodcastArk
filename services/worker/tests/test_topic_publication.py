"""主题发布与 ES 重建协调测试（SQLite + fake rebuild，离线；无真实 ES）。"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from jobs.spark.topic_publication import (
    TopicPublicationError,
    publish_release_and_rebuild,
    retry_index_rebuild,
)
from services.api.app.db import topic_releases as tr
from services.api.app.db.base import Base
from services.api.app.models.topic_release import TopicIndexStatus, TopicReleaseStatus


def _sf():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _stage(sf, release_id, topic_id):
    with sf() as s:
        tr.begin_release(s, release_id=release_id, run_id=f"run_{release_id}")
        tr.add_topic(s, release_id=release_id, topic_id=topic_id, name=f"T {topic_id}")
        tr.add_segment_topic(s, release_id=release_id, segment_id="s1", topic_id=topic_id, score=1.0)
        s.commit()


def test_publish_and_rebuild_success_marks_ready():
    sf = _sf()
    _stage(sf, "rel1", "t1")
    calls = []
    result = publish_release_and_rebuild(sf, release_id="rel1", rebuild=lambda: calls.append(1))

    assert calls == [1]
    assert result.index_status == "READY"
    with sf() as s:
        release = tr.get_release(s, "rel1")
        assert release.status == TopicReleaseStatus.PUBLISHED
        assert release.index_status == TopicIndexStatus.READY
        assert tr.active_release_id(s) == "rel1"


def test_rebuild_failure_keeps_pointer_and_records_recoverable_state():
    sf = _sf()
    _stage(sf, "rel1", "t1")

    def _boom():
        raise RuntimeError("es down")

    with pytest.raises(TopicPublicationError):
        publish_release_and_rebuild(sf, release_id="rel1", rebuild=_boom)

    with sf() as s:
        release = tr.get_release(s, "rel1")
        assert release.status == TopicReleaseStatus.PUBLISHED   # MySQL 指针已切换（不回滚）
        assert release.index_status == TopicIndexStatus.FAILED
        assert "es down" in release.index_error
        assert tr.active_release_id(s) == "rel1"                # 未回滚，避免反向错配

    # 幂等重试恢复
    result = retry_index_rebuild(sf, release_id="rel1", rebuild=lambda: None)
    assert result.index_status == "READY"
    with sf() as s:
        assert tr.get_release(s, "rel1").index_status == TopicIndexStatus.READY
        assert tr.active_release_id(s) == "rel1"


def test_retry_rejected_for_non_published_release():
    sf = _sf()
    _stage(sf, "rel1", "t1")  # 仅 staging，未发布
    with pytest.raises(TopicPublicationError):
        retry_index_rebuild(sf, release_id="rel1", rebuild=lambda: None)


def test_prunable_returned_after_third_publish():
    sf = _sf()
    last = None
    for rel, topic in (("rel1", "t1"), ("rel2", "t2"), ("rel3", "t3")):
        _stage(sf, rel, topic)
        last = publish_release_and_rebuild(sf, release_id=rel, rebuild=lambda: None, keep=2)

    assert last.prunable == ["rel1"]  # 保留最近 2 个（rel2/rel3）
    with sf() as s:
        assert tr.active_release_id(s) == "rel3"
        assert [r.release_id for r in tr.prunable_releases(s, keep=2)] == ["rel1"]