"""collector 采集编排：抓取 → feed 元数据 → 标准化 → 幂等入库。

复用统一的标准化（`normalize_feed`）与幂等持久化（`get_or_create_*`），
Backfill 与增量轮询均走本函数，保证去重/入库逻辑一致。

事务边界：本模块**不 commit**（`repository` 亦不 commit）；由调用方在采集完成后
一次性 commit，使 Podcast 元数据与 Episode 数据同属一个事务，避免部分写入。
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from services.api.app.db.repository import (
    get_or_create_episode_with_status,
    upsert_podcast_metadata,
)
from services.collector.feed_meta import extract_feed_metadata
from services.collector.fetcher import FeedFetcher
from services.collector.normalize import normalize_feed
from services.collector.rss import iter_entries, parse_feed


@dataclass(frozen=True, slots=True)
class CollectStats:
    """一次采集的结果统计。

    - `entries`：抓取/解析到的原始条目数（可能包含同一 feed 内的重复条目）。
    - `new`：本次新增的 Episode 数。
    - `existing`：已存在（按 (podcast_id, guid)）的 Episode 数。
    - `skipped`：被标准化跳过的条目数（如缺少 audio_url）。
    注：`entries - (new + existing + skipped)` 为同一 feed 内被去重的重复条目。
    """

    entries: int
    new: int
    existing: int
    skipped: int


def collect_feed(
    session: Session,
    fetcher: FeedFetcher,
    *,
    podcast_id: str,
    rss_url: str,
) -> CollectStats:
    """采集单个 feed：抓取 → 写 Podcast 元数据 → 幂等写 Episode。不 commit。"""
    content = fetcher.fetch(rss_url)
    parsed = parse_feed(content)
    entries = len(iter_entries(parsed))

    meta = extract_feed_metadata(parsed, rss_url=rss_url)
    upsert_podcast_metadata(session, podcast_id=podcast_id, **meta)

    result = normalize_feed(content, podcast_id=podcast_id)

    new = 0
    existing = 0
    for episode in result.episodes:
        _, created = get_or_create_episode_with_status(
            session,
            episode_id=episode.episode_id,
            podcast_id=episode.podcast_id,
            guid=episode.guid,
            title=episode.title or None,
            audio_url=episode.audio_url,
            published_at=episode.published_at,
            duration_sec=episode.duration_sec,
            image_url=episode.image_url,
        )
        if created:
            new += 1
        else:
            existing += 1

    return CollectStats(
        entries=entries,
        new=new,
        existing=existing,
        skipped=len(result.skipped),
    )
