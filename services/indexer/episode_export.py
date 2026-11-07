"""Read an episode and its existing BGE-M3 vectors into a portable bundle."""
from __future__ import annotations

import math
import struct
from datetime import datetime, timezone

from sqlalchemy import and_, select

from packages.contracts.episode_bundle import EpisodeBundle
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode
from services.api.app.models.podcast import Podcast
from services.api.app.models.segment import Segment

_MODEL = "BAAI/bge-m3"
_DIM = 1024


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _vector(row: VectorEmbedding | None, segment_id: str) -> list[float]:
    if row is None:
        raise ValueError(f"片段 {segment_id} 缺少 SEGMENT 向量")
    if row.model != _MODEL or row.dim != _DIM:
        raise ValueError(f"片段 {segment_id} 的向量必须为 BAAI/bge-m3、1024 维")
    if row.embedding is None or len(row.embedding) != 4 * _DIM:
        raise ValueError(f"片段 {segment_id} 的 float32 向量字节长度错误")
    values = list(struct.unpack(f"<{_DIM}f", row.embedding))
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"片段 {segment_id} 的向量含非有限数值")
    return values


def export_bundle(session_factory, episode_id: str) -> EpisodeBundle:
    """Export persisted data without collecting, computing vectors, or writing SQL.

    An episode need not already be INDEXED: all of its segments must have valid
    BGE-M3 vectors. Database timestamps without a timezone are interpreted as UTC.
    """
    with session_factory() as session:
        with session.no_autoflush:
            episode = session.get(Episode, episode_id)
            if episode is None:
                raise ValueError(f"单集不存在：{episode_id}")
            podcast = session.get(Podcast, episode.podcast_id)
            if podcast is None:
                raise ValueError(f"单集 {episode_id} 缺少所属播客")
            rows = session.execute(
                select(Segment, VectorEmbedding)
                .outerjoin(
                    VectorEmbedding,
                    and_(
                        VectorEmbedding.ref_id == Segment.id,
                        VectorEmbedding.kind == EmbeddingKind.SEGMENT,
                    ),
                )
                .where(Segment.episode_id == episode_id)
                .order_by(Segment.start_ms, Segment.id)
            ).all()
            if not rows:
                raise ValueError(f"单集 {episode_id} 没有转写片段")

            payload = {
                "schema_version": 1,
                "embedding_model": _MODEL,
                "embedding_dim": _DIM,
                "podcast": {
                    "id": podcast.id,
                    "title": podcast.title,
                    "rss_url": podcast.rss_url,
                    "author": podcast.author,
                    "description": podcast.description,
                    "category": podcast.category,
                    "image_url": podcast.image_url,
                    "language": podcast.language,
                    "license_status": podcast.license_status,
                    "allowed_for_processing": podcast.allowed_for_processing,
                },
                "episode": {
                    "id": episode.id,
                    "podcast_id": episode.podcast_id,
                    "guid": episode.guid,
                    "title": episode.title,
                    "audio_url": episode.audio_url,
                    "description": episode.description,
                    "summary": episode.summary,
                    "duration_sec": episode.duration_sec,
                    "published_at": _utc(episode.published_at),
                },
                "segments": [
                    {
                        "id": segment.id,
                        "start_ms": segment.start_ms,
                        "end_ms": segment.end_ms,
                        "text": segment.text,
                        "vector": _vector(embedding, segment.id),
                        "language": segment.language,
                        "asr_confidence": segment.asr_confidence,
                    }
                    for segment, embedding in rows
                ],
            }
    try:
        return EpisodeBundle.model_validate(payload)
    except ValueError as exc:
        # Pydantic validation messages may contain full input vectors.
        raise ValueError("数据库内容不符合单集包契约，请检查 URL、时间戳、文本和向量") from exc
