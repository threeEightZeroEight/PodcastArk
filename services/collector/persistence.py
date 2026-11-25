"""collector → DB 持久化适配层。

把 `NormalizedEpisode` 幂等写入数据库：Podcast 按 id、Episode 按 (podcast_id, guid)。
不实现授权判定；授权字段保持仓储层的保守默认。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from services.api.app.db.repository import get_or_create_episode, get_or_create_podcast
from services.api.app.models.episode import Episode
from services.collector.models import NormalizedEpisode


def persist_normalized_episode(
    session: Session, episode: NormalizedEpisode
) -> Episode:
    """将标准化后的单集持久化（重复写入幂等：同一 (podcast_id, guid) 不新增行）。"""
    get_or_create_podcast(session, podcast_id=episode.podcast_id)
    return get_or_create_episode(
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
