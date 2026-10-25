"""采集调度：多个 Feed 逐个采集并交接（OP-013）。

对每个 Feed：**独立 Session/事务** —— `collect_feed`（抓取 + 幂等入库，Episode 落 `DISCOVERED`）→
`handoff_discovered_episodes`（同事务置 `QUEUED` + 建 `DOWNLOAD` 与 `EpisodeDiscovered` 发布任务）→ `commit`。

- 单个 Feed 抓取或持久化失败：`rollback` 该 Feed、记录日志并**继续处理后续 Feed**（故障隔离），
  不影响其他 Feed 的提交。
- 复用现有 `collect_feed` / `handoff_discovered_episodes` / 规范化 / 去重 / Repository / 状态机，**不重写**。
- 统计口径取自真实接口：`CollectStats(entries/new/existing/skipped)` 与
  `HandoffResult(new_jobs/skipped/event_jobs)`，**不使用猜测值**。
- Backfill（对全部 Feed 执行一次）与 Polling（周期性调用）共用本编排。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional

from services.api.app.db.state_machine import handoff_discovered_episodes
from services.collector.feeds import FeedSpec
from services.collector.fetcher import FeedFetcher
from services.collector.service import collect_feed

logger = logging.getLogger("podcastark.collector.scheduler")

SessionFactory = Callable[[], object]


@dataclass(frozen=True, slots=True)
class CollectRunStats:
    """一轮采集的统计（全部来自真实返回值）。"""

    feeds_total: int = 0
    feeds_ok: int = 0
    feeds_failed: int = 0
    episodes_new: int = 0
    episodes_existing: int = 0
    episodes_skipped: int = 0
    jobs_created: int = 0
    events_created: int = 0


def collect_feeds(
    session_factory: SessionFactory,
    fetcher: FeedFetcher,
    feeds: Iterable[FeedSpec],
    *,
    logger_: Optional[logging.Logger] = None,
) -> CollectRunStats:
    """逐 Feed 独立事务采集；单 Feed 失败隔离、rollback 后继续。"""
    log = logger_ or logger
    feed_list: List[FeedSpec] = list(feeds)

    total = ok = failed = 0
    new = existing = skipped = jobs = events = 0

    for spec in feed_list:
        total += 1
        session = session_factory()
        try:
            stats = collect_feed(
                session, fetcher, podcast_id=spec.podcast_id, rss_url=spec.rss_url
            )
            handoff = handoff_discovered_episodes(session, podcast_id=spec.podcast_id)
            session.commit()
        except Exception:  # noqa: BLE001 - 单 Feed 失败隔离，不影响其他 Feed
            session.rollback()
            failed += 1
            log.exception(
                "采集失败（已回滚单 Feed）：podcast_id=%s rss_url=%s",
                spec.podcast_id,
                spec.rss_url,
            )
            continue
        finally:
            session.close()

        ok += 1
        new += stats.new
        existing += stats.existing
        skipped += stats.skipped
        jobs += handoff.new_jobs
        events += handoff.event_jobs
        log.info(
            "采集完成：podcast_id=%s new=%d existing=%d skipped=%d jobs=%d events=%d",
            spec.podcast_id,
            stats.new,
            stats.existing,
            stats.skipped,
            handoff.new_jobs,
            handoff.event_jobs,
        )

    return CollectRunStats(
        feeds_total=total,
        feeds_ok=ok,
        feeds_failed=failed,
        episodes_new=new,
        episodes_existing=existing,
        episodes_skipped=skipped,
        jobs_created=jobs,
        events_created=events,
    )