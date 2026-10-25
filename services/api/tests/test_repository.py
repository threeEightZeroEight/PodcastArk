"""仓储幂等持久化测试（SQLite）。"""
from datetime import datetime, timezone

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_get_or_create_podcast_is_idempotent_and_conservative():
    s = _session()
    p1 = get_or_create_podcast(s, podcast_id="pod-1", title="Feed")
    p2 = get_or_create_podcast(s, podcast_id="pod-1")
    assert p1 is p2
    assert s.scalar(select(func.count()).select_from(Podcast)) == 1
    assert p1.license_status == "unknown"
    assert p1.allowed_for_processing is False


def test_get_or_create_episode_is_idempotent():
    s = _session()
    get_or_create_podcast(s, podcast_id="pod-1")
    e1 = get_or_create_episode(
        s,
        episode_id="ep_abc",
        podcast_id="pod-1",
        guid="g1",
        title="A",
        audio_url="https://example.invalid/a.mp3",
        published_at=datetime(2025, 10, 6, 8, 0, tzinfo=timezone.utc),
        duration_sec=3600,
    )
    e2 = get_or_create_episode(s, episode_id="ep_abc", podcast_id="pod-1", guid="g1")
    assert e1 is e2
    assert s.scalar(select(func.count()).select_from(Episode)) == 1
    assert e1.id == "ep_abc"
    assert e1.status == EpisodeStatus.DISCOVERED
    assert e1.duration_sec == 3600
    # tz-aware 已转 naive UTC
    assert e1.published_at is not None and e1.published_at.tzinfo is None


def test_same_guid_different_podcast_is_distinct():
    s = _session()
    get_or_create_podcast(s, podcast_id="pod-1")
    get_or_create_podcast(s, podcast_id="pod-2")
    get_or_create_episode(s, episode_id="ep_1", podcast_id="pod-1", guid="g1")
    get_or_create_episode(s, episode_id="ep_2", podcast_id="pod-2", guid="g1")
    assert s.scalar(select(func.count()).select_from(Episode)) == 2