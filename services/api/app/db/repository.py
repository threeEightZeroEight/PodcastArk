"""幂等持久化仓储：按自然键 get-or-create，保证重复写入不产生重复行。

- Podcast：按 `id`（podcast_id）get-or-create。
- Episode：按 `(podcast_id, guid)` get-or-create（复合唯一，见 Episode 模型说明）。
- `episode_id` 由调用方传入（单一实现来源 = `services/collector/normalize.derive_episode_id`），
  本层不重新派生，避免出现第二处 ID 生成逻辑。
- 授权字段一律保守默认（`unknown` / `False`）；本层不实现任何授权判定。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import LICENSE_STATUS_UNKNOWN, Podcast


def to_naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """把 tz-aware 时间统一转为 naive UTC（对齐 MySQL DATETIME）。"""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def get_or_create_podcast(
    session: Session,
    *,
    podcast_id: str,
    title: Optional[str] = None,
    rss_url: Optional[str] = None,
) -> Podcast:
    """按 id 获取或创建 Podcast（授权字段保持保守默认）。"""
    obj = session.get(Podcast, podcast_id)
    if obj is not None:
        return obj
    obj = Podcast(
        id=podcast_id,
        title=title or podcast_id,
        rss_url=rss_url,
        license_status=LICENSE_STATUS_UNKNOWN,
        allowed_for_processing=False,
    )
    session.add(obj)
    session.flush()
    return obj


def get_or_create_episode(
    session: Session,
    *,
    episode_id: str,
    podcast_id: str,
    guid: str,
    title: Optional[str] = None,
    audio_url: Optional[str] = None,
    published_at: Optional[datetime] = None,
    duration_sec: Optional[int] = None,
    status: EpisodeStatus = EpisodeStatus.DISCOVERED,
) -> Episode:
    """按 (podcast_id, guid) 获取或创建 Episode（幂等，不重复插入）。"""
    stmt = select(Episode).where(
        Episode.podcast_id == podcast_id, Episode.guid == guid
    )
    existing = session.execute(stmt).scalar_one_or_none()
    if existing is not None:
        return existing

    obj = Episode(
        id=episode_id,
        podcast_id=podcast_id,
        guid=guid,
        title=title,
        audio_url=audio_url,
        published_at=to_naive_utc(published_at),
        duration_sec=duration_sec,
        status=status,
    )
    session.add(obj)
    session.flush()
    return obj