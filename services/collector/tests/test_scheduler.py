"""采集调度测试（OP-013，离线：fake fetcher + 合成 Feed + SQLite）。"""
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.collector.feeds import FeedSpec
from services.collector.scheduler import CollectRunStats, collect_feeds

FIXTURE = Path(__file__).parent / "fixtures" / "sample_feed.xml"
URL_A = "https://example.invalid/a/feed.xml"
URL_B = "https://example.invalid/b/feed.xml"


def _session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


class _FakeFetcher:
    """按 URL 返回合成 feed 字节；未映射的 URL 抛错（模块名 'fetch' 满足 FeedFetcher 协议）。"""

    def __init__(self, mapping):
        self._mapping = mapping

    def fetch(self, url: str) -> bytes:
        if url in self._mapping:
            return self._mapping[url]
        raise RuntimeError(f"fetch failed: {url}")


def _fetcher(content=FIXTURE.read_bytes()):
    return _FakeFetcher({URL_A: content, URL_B: content})


def _count_episodes(session, episode_status=None):
    stmt = select(Episode)
    if episode_status is not None:
        stmt = stmt.where(Episode.status == episode_status)
    return len(list(session.execute(stmt).scalars().all()))


def test_backfill_creates_episodes_queued_and_jobs():
    sf = _session_factory()
    feeds = [FeedSpec("podA", URL_A), FeedSpec("podB", URL_B)]

    stats = collect_feeds(sf, _fetcher(), feeds)

    # 每 feed 3 条有效 Episode → handoff 为**每个 Episode**建 1 个 DOWNLOAD + 1 个 EpisodeDiscovered 任务
    assert stats == CollectRunStats(
        feeds_total=2,
        feeds_ok=2,
        feeds_failed=0,
        episodes_new=6,
        episodes_existing=0,
        episodes_skipped=2,    # 每 feed 1 条缺 enclosure 被跳过
        jobs_created=6,        # 6 个 DOWNLOAD（每 Episode 一个）
        events_created=6,      # 6 个 EpisodeDiscovered
    )
    with sf() as s:
        assert _count_episodes(s, EpisodeStatus.QUEUED) == 6
        jobs = list(s.execute(select(ProcessingJob)).scalars().all())
        types = [j.job_type.value for j in jobs]
        assert types.count("DOWNLOAD") == 6
        assert types.count("PUBLISH_EVENT") == 6
        assert all(j.status == JobStatus.PENDING for j in jobs)
        assert {j.event_type for j in jobs if j.event_type} == {"EpisodeDiscovered"}


def test_repeated_polling_is_idempotent():
    sf = _session_factory()
    feeds = [FeedSpec("podA", URL_A), FeedSpec("podB", URL_B)]
    collect_feeds(sf, _fetcher(), feeds)

    second = collect_feeds(sf, _fetcher(), feeds)

    assert second.episodes_new == 0
    assert second.episodes_existing == 6
    assert second.jobs_created == 0  # 已 QUEUED，不重复建任务
    assert second.events_created == 0
    with sf() as s:
        assert _count_episodes(s) == 6
        assert len(list(s.execute(select(ProcessingJob)).scalars().all())) == 12


def test_single_feed_failure_is_isolated():
    sf = _session_factory()
    # 仅映射 URL_A；URL_B 抓取失败
    fetcher = _FakeFetcher({URL_A: FIXTURE.read_bytes()})
    feeds = [FeedSpec("podA", URL_A), FeedSpec("podB", URL_B)]

    stats = collect_feeds(sf, fetcher, feeds)

    assert stats.feeds_ok == 1 and stats.feeds_failed == 1
    assert stats.episodes_new == 3  # podA 成功
    with sf() as s:
        assert _count_episodes(s, EpisodeStatus.QUEUED) == 3
        # podB 无任何写入
        assert s.execute(select(Episode).where(Episode.podcast_id == "podB")).scalars().all() == []


def test_single_feed_persistence_failure_rolls_back(monkeypatch):
    import services.collector.scheduler as scheduler_mod

    sf = _session_factory()
    feeds = [FeedSpec("podA", URL_A), FeedSpec("podB", URL_B)]

    real_handoff = scheduler_mod.handoff_discovered_episodes

    def _flaky_handoff(session, *, podcast_id=None, job_type=None):
        if podcast_id == "podB":
            raise RuntimeError("handoff 失败（模拟持久化错误）")
        kwargs = {"podcast_id": podcast_id}
        if job_type is not None:
            kwargs["job_type"] = job_type
        return real_handoff(session, **kwargs)

    monkeypatch.setattr(scheduler_mod, "handoff_discovered_episodes", _flaky_handoff)

    stats = collect_feeds(sf, _fetcher(), feeds)

    assert stats.feeds_ok == 1 and stats.feeds_failed == 1
    with sf() as s:
        # podA 已提交；podB 的 Episode 插入被整条回滚（无残留）
        assert _count_episodes(s, EpisodeStatus.QUEUED) == 3
        assert s.execute(select(Episode).where(Episode.podcast_id == "podB")).scalars().all() == []
        jobs = list(s.execute(select(ProcessingJob)).scalars().all())
        assert len(jobs) == 6  # 仅 podA：3 个 DOWNLOAD + 3 个 EpisodeDiscovered
        types = [j.job_type.value for j in jobs]
        assert types.count("DOWNLOAD") == 3
        assert types.count("PUBLISH_EVENT") == 3