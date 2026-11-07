"""Append a processed episode to SQL, then synchronize its search documents."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import struct

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from packages.contracts.episode_bundle import EpisodeBundle
from services.api.app.db.session import SessionFactory
from services.api.app.models import (
    EmbeddingKind, Episode, EpisodeStatus, JobStatus, Podcast, ProcessingJob,
    Segment, VectorEmbedding,
)
from services.indexer.consumer import Indexer
from services.worker.events import EVENT_INDEX_UPDATED
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS, SearchIndexClient, SearchIndexError,
)


class BundleConflictError(ValueError):
    """An incoming identity or immutable episode conflicts with existing data."""


class IndexSyncError(RuntimeError):
    """Search synchronization failed; the same bundle can be retried."""


@dataclass(frozen=True)
class ImportResult:
    episode_id: str
    segments: int
    created: bool
    indexed: bool


def _episode_values(bundle: EpisodeBundle) -> dict:
    values = bundle.episode.model_dump()
    published = values.get("published_at")
    if published is not None:
        # The existing MySQL DATETIME columns store UTC with second precision.
        values["published_at"] = published.astimezone(timezone.utc).replace(
            tzinfo=None, microsecond=0,
        )
    return values


def _vector_bytes(vector: list[float]) -> bytes:
    return struct.pack("<1024f", *vector)


def _same_confidence(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return left is right
    return math.isclose(left, right, rel_tol=1e-6, abs_tol=1e-6)


def _verify_existing(session, bundle: EpisodeBundle, episode: Episode) -> None:
    for field, expected in _episode_values(bundle).items():
        if getattr(episode, field) != expected:
            raise BundleConflictError(f"已有单集的 {field} 不同，拒绝覆盖：{episode.id}")
    if episode.status not in (EpisodeStatus.ANALYZING, EpisodeStatus.INDEXED):
        raise BundleConflictError(f"单集仍由上游处理，拒绝接管：{episode.id}")
    active_job = session.scalar(select(ProcessingJob.id).where(
        ProcessingJob.episode_id == episode.id,
        ProcessingJob.status.in_((JobStatus.PENDING, JobStatus.RUNNING, JobStatus.RETRYING)),
    ).limit(1))
    if active_job is not None:
        raise BundleConflictError(f"单集还有待执行的上游任务，拒绝接管：{episode.id}")

    saved = {row.id: row for row in session.scalars(
        select(Segment).where(Segment.episode_id == episode.id)
    )}
    if set(saved) != {segment.id for segment in bundle.segments}:
        raise BundleConflictError(f"已有片段集合不同，拒绝替换转写：{episode.id}")
    vectors = {row.ref_id: row for row in session.scalars(select(VectorEmbedding).where(
        VectorEmbedding.kind == EmbeddingKind.SEGMENT,
        VectorEmbedding.ref_id.in_(list(saved)),
    ))}
    for segment in bundle.segments:
        row = saved[segment.id]
        for field in ("start_ms", "end_ms", "text", "language"):
            if getattr(row, field) != getattr(segment, field):
                raise BundleConflictError(f"已有片段的 {field} 不同，拒绝覆盖：{segment.id}")
        if not _same_confidence(row.asr_confidence, segment.asr_confidence):
            raise BundleConflictError(f"已有片段置信度不同：{segment.id}")
        vector = vectors.get(segment.id)
        if (vector is None or vector.model != bundle.embedding_model
                or vector.dim != bundle.embedding_dim
                or bytes(vector.embedding) != _vector_bytes(segment.vector)):
            raise BundleConflictError(f"已有片段向量不同或缺失，拒绝覆盖：{segment.id}")


def _persist(session, bundle: EpisodeBundle, *, dry_run: bool) -> bool:
    podcast = session.get(Podcast, bundle.podcast.id)
    by_rss = session.scalar(select(Podcast).where(Podcast.rss_url == bundle.podcast.rss_url))
    if by_rss is not None and by_rss.id != bundle.podcast.id:
        raise BundleConflictError(f"RSS 已属于其他 podcast_id：{by_rss.id}")
    if podcast is not None and podcast.rss_url != bundle.podcast.rss_url:
        raise BundleConflictError(f"已有 podcast_id 的 RSS 不同：{podcast.id}")

    episode = session.get(Episode, bundle.episode.id)
    by_guid = session.scalar(select(Episode).where(
        Episode.podcast_id == bundle.podcast.id, Episode.guid == bundle.episode.guid,
    ))
    if by_guid is not None and by_guid.id != bundle.episode.id:
        raise BundleConflictError(f"GUID 已属于其他 episode_id：{by_guid.id}")
    if episode is not None:
        _verify_existing(session, bundle, episode)
        return False

    segment_ids = [segment.id for segment in bundle.segments]
    collision = session.scalar(select(Segment.id).where(Segment.id.in_(segment_ids)).limit(1))
    if collision is not None:
        raise BundleConflictError(f"segment_id 已存在，拒绝覆盖：{collision}")
    orphan_vector = session.scalar(select(VectorEmbedding.ref_id).where(
        VectorEmbedding.kind == EmbeddingKind.SEGMENT,
        VectorEmbedding.ref_id.in_(segment_ids),
    ).limit(1))
    if orphan_vector is not None:
        raise BundleConflictError(f"segment_id 已有向量记录：{orphan_vector}")
    if dry_run:
        return True

    if podcast is None:
        session.add(Podcast(**bundle.podcast.model_dump()))
        session.flush()
    session.add(Episode(**_episode_values(bundle), status=EpisodeStatus.ANALYZING))
    session.flush()
    for segment in bundle.segments:
        session.add(Segment(
            **segment.model_dump(exclude={"vector"}), episode_id=bundle.episode.id,
        ))
        session.add(VectorEmbedding(
            id="imp_" + hashlib.sha256(segment.id.encode("utf-8")).hexdigest()[:60],
            ref_id=segment.id, kind=EmbeddingKind.SEGMENT,
            dim=bundle.embedding_dim, model=bundle.embedding_model,
            embedding=_vector_bytes(segment.vector),
        ))
    session.flush()
    return True


def import_bundle(
    bundle: EpisodeBundle,
    session_factory: SessionFactory,
    index_client: SearchIndexClient,
    *,
    dry_run: bool = False,
) -> ImportResult:
    """Append atomically in SQL; retry identical data to finish interrupted ES work.

    Existing podcast metadata and all other episodes remain unchanged. SQL and ES
    are separate commits: an ES failure leaves a complete ANALYZING episode in SQL.
    """
    try:
        for alias in (EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS):
            if not index_client.has_index(alias):
                raise SearchIndexError(f"缺少已初始化的索引：{alias}")
    except SearchIndexError as exc:
        raise IndexSyncError(f"ES 预检失败，数据库未修改：{exc}") from exc

    # If another invocation inserts the same identity first, re-read it after
    # rollback and apply the normal identical-content rule.
    for attempt in range(2):
        try:
            with session_factory() as session, session.begin():
                created = _persist(session, bundle, dry_run=dry_run)
            break
        except IntegrityError:
            if attempt:
                raise
    if dry_run:
        return ImportResult(bundle.episode.id, len(bundle.segments), created, False)

    try:
        Indexer(session_factory, index_client).handle(EVENT_INDEX_UPDATED, bundle.episode.id)
        for alias in (EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS):
            index_client.refresh(alias)
    except SearchIndexError as exc:
        raise IndexSyncError(
            f"ES 同步失败，单集数据已保存在数据库；使用同一数据包重试：{bundle.episode.id}"
        ) from exc

    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    with session_factory() as session, session.begin():
        episode = session.get(Episode, bundle.episode.id)
        episode.status = EpisodeStatus.INDEXED
        if episode.metadata_indexed_at is None:
            episode.metadata_indexed_at = now
        if episode.full_indexed_at is None:
            episode.full_indexed_at = now
    return ImportResult(bundle.episode.id, len(bundle.segments), created, True)
