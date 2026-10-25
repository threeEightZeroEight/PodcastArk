"""采集编排测试：注入 fake fetcher + 合成 fixture，离线。"""
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app.models.episode import Episode
from services.api.app.models.podcast import Podcast
from services.collector.service import CollectStats, collect_feed

FIXTURE = Path(__file__).parent / "fixtures" / "sample_feed.xml"
FEED_URL = "https://example.invalid/feed"


class _FakeFetcher:
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.calls = 0

    def fetch(self, url: str) -> bytes:
        self.calls += 1
        return self._content


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_collect_feed_first_then_idempotent():
    content = FIXTURE.read_bytes()
    session = _session()
    fetcher = _FakeFetcher(content)

    first = collect_feed(session, fetcher, podcast_id="pod-test", rss_url=FEED_URL)
    assert first == CollectStats(entries=5, new=3, existing=0, skipped=1)
    session.commit()

    # Podcast 元数据按 feed 写入（保守授权默认）
    pod = session.get(Podcast, "pod-test")
    assert pod is not None
    assert pod.title == "Synthetic Test Feed"
    assert pod.rss_url == FEED_URL
    assert pod.license_status == "unknown"
    assert pod.allowed_for_processing is False

    # 第二次采集（增量轮询）：幂等，不新增
    second = collect_feed(session, fetcher, podcast_id="pod-test", rss_url=FEED_URL)
    assert second == CollectStats(entries=5, new=0, existing=3, skipped=1)
    session.commit()

    assert session.scalar(select(func.count()).select_from(Episode)) == 3


def test_collect_feed_does_not_autocommit():
    session = _session()
    fetcher = _FakeFetcher(FIXTURE.read_bytes())

    stats = collect_feed(session, fetcher, podcast_id="pod-x", rss_url=FEED_URL)
    assert stats.new == 3

    # 未 commit → 回滚后不残留（证明事务边界由调用方控制、无部分写入）
    session.rollback()
    assert session.scalar(select(func.count()).select_from(Episode)) == 0
    assert session.get(Podcast, "pod-x") is None


def test_collect_feed_handles_missing_feed_metadata():
    # feed 无 channel 标题等元数据：不报错，title 回退为 podcast_id
    content = (
        b"<rss version='2.0'><channel>"
        b"<item><title>T</title><guid>g1</guid>"
        b"<enclosure url='https://example.invalid/e.mp3' length='1' type='audio/mpeg'/>"
        b"</item></channel></rss>"
    )
    session = _session()
    stats = collect_feed(
        session,
        _FakeFetcher(content),
        podcast_id="pod-min",
        rss_url="https://example.invalid/min",
    )
    assert stats == CollectStats(entries=1, new=1, existing=0, skipped=0)
    pod = session.get(Podcast, "pod-min")
    assert pod is not None and pod.title == "pod-min"