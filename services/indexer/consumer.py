"""Kafka event consumer for incremental episode/segment indexing.

Two phases:
- EpisodeDiscovered -> metadata-first episode_index upsert.
- IndexUpdated -> current-DB snapshot -> metadata and fully embedded segment upserts.

The upstream worker remains the source of truth. Kafka messages carry identifiers,
not database snapshots. This consumer never writes SQL or recomputes embeddings.
At-least-once deliveries are safe: ES documents use deterministic IDs and offsets
are synchronously committed ONLY after the corresponding ES writes succeed.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import signal
from dataclasses import dataclass
from typing import Any, Callable, Optional

from services.api.app.db.session import session_factory_from_env
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.worker.elasticsearch_index import ElasticsearchIndexClient
from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    EVENT_INDEX_UPDATED,
    TOPIC_BY_EVENT_TYPE,
)
from services.worker.index_types import IndexEpisodeMeta
from services.worker.runner import WorkerRunner
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS,
    SEGMENT_INDEX_ALIAS,
    SearchIndexError,
    build_episode_document,
    build_segment_documents,
)

LOGGER = logging.getLogger("podcastark.indexer")
CONSUMED_TOPICS = (
    TOPIC_BY_EVENT_TYPE[EVENT_EPISODE_DISCOVERED],
    TOPIC_BY_EVENT_TYPE[EVENT_INDEX_UPDATED],
)


class InvalidIndexEvent(ValueError):
    """Malformed/unsupported event. Keep offset uncommitted for investigation."""


class IncompleteIndexSnapshot(RuntimeError):
    """Missing episode, segments, or vectors: retry after upstream recovery."""


def parse_index_event(raw: bytes | str, *, topic: str) -> tuple[str, str]:
    """Strict envelope checks; don't mistake unrelated events for index triggers."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("payload"), dict):
            raise ValueError("event must have a JSON object payload")
        event_type = data["event_type"]
        version = data["version"]
        event_id = data["event_id"]
        episode_id = data["payload"]["episode_id"]
    except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
        raise InvalidIndexEvent(f"invalid Kafka event: {exc}") from exc
    if (
        event_type not in (EVENT_EPISODE_DISCOVERED, EVENT_INDEX_UPDATED)
        or topic != TOPIC_BY_EVENT_TYPE[event_type]
        or version != 1
        or isinstance(version, bool)
        or not isinstance(event_id, str) or not event_id.strip()
        or not isinstance(episode_id, str) or not episode_id.strip()
    ):
        raise InvalidIndexEvent("unexpected event type/topic/version or empty identifier")
    return event_type, episode_id


@dataclass
class Indexer:
    session_factory: Callable
    index_client: Any

    def _ensure_indexes(self) -> None:
        # Prevent implicit ES dynamic mapping (missing IK/dense_vector).
        if not self.index_client.has_index(EPISODE_INDEX_ALIAS):
            raise SearchIndexError(f"missing prepared alias: {EPISODE_INDEX_ALIAS}")
        if not self.index_client.has_index(SEGMENT_INDEX_ALIAS):
            raise SearchIndexError(f"missing prepared alias: {SEGMENT_INDEX_ALIAS}")

    def _metadata(self, episode_id: str) -> tuple[IndexEpisodeMeta, EpisodeStatus]:
        with self.session_factory() as session:
            episode = session.get(Episode, episode_id)
            if episode is None:
                raise IncompleteIndexSnapshot(f"episode not in MySQL: {episode_id}")
            podcast = session.get(Podcast, episode.podcast_id)
            return IndexEpisodeMeta(
                episode_id=episode.id,
                podcast_id=episode.podcast_id,
                title=episode.title,
                description=episode.description,
                author=podcast.author if podcast else None,
                category=podcast.category if podcast else None,
                podcast_title=podcast.title if podcast else None,
                published_at=episode.published_at,
                duration_sec=episode.duration_sec,
                audio_url=episode.audio_url,
            ), episode.status

    def handle(self, event_type: str, episode_id: str) -> int:
        """Return number of segment documents written; no SQL mutation."""
        self._ensure_indexes()
        if event_type == EVENT_EPISODE_DISCOVERED:
            meta, status = self._metadata(episode_id)
            if status == EpisodeStatus.INDEXED:
                # Kafka delivers separate topics without global ordering.
                # An old discovery event must not overwrite full index topic_ids.
                # INDEXED episodes are handled by the full IndexUpdated event
                # and initial restore, not metadata-only discovery upserts.
                return 0
            self.index_client.index_document(
                EPISODE_INDEX_ALIAS, episode_id, build_episode_document(meta, [])
            )
            return 0

        if event_type != EVENT_INDEX_UPDATED:
            raise InvalidIndexEvent(f"unsupported index event: {event_type}")

        snapshot = WorkerRunner._load_index_snapshot(self.session_factory, episode_id)
        if snapshot is None or not snapshot.segments:
            raise IncompleteIndexSnapshot(f"missing indexed episode segments: {episode_id}")
        for segment in snapshot.segments:
            if (
                len(segment.vector) != 1024
                or not all(math.isfinite(value) for value in segment.vector)
            ):
                raise IncompleteIndexSnapshot(
                    f"segment embedding absent/invalid (expected BGE-M3 1024): {segment.segment_id}"
                )
        self.index_client.index_document(
            EPISODE_INDEX_ALIAS,
            episode_id,
            build_episode_document(snapshot.episode, snapshot.topic_ids),
        )
        documents = build_segment_documents(snapshot)
        # Bulk index uses deterministic segment IDs; replay does not append duplicates.
        self.index_client.bulk_index(SEGMENT_INDEX_ALIAS, documents)
        return len(documents)


def consume_message(message: Any, indexer: Indexer, consumer: Any) -> Optional[int]:
    """Process one message and commit it only when all ES writes succeeded."""
    if message is None:
        return None
    error = message.error()
    if error:
        raise RuntimeError(f"Kafka consume error: {error}")
    event_type, episode_id = parse_index_event(message.value(), topic=message.topic())
    count = indexer.handle(event_type, episode_id)
    consumer.commit(message=message, asynchronous=False)
    LOGGER.info("Indexed episode=%s event=%s segments=%d", episode_id, event_type, count)
    return count


def run(
    *, bootstrap: str, database_url: str, es_url: str, group_id: str,
    offset_reset: str = "earliest",
) -> None:
    """Run until SIGINT/SIGTERM; stop rather than acknowledge failed messages."""
    if not bootstrap or not database_url or not es_url or not group_id:
        raise ValueError("KAFKA_BOOTSTRAP, DATABASE_URL, ES_URL, and group ID are required")
    if offset_reset not in ("earliest", "latest"):
        raise ValueError("offset_reset must be earliest or latest")

    from confluent_kafka import Consumer  # optional dependency for indexer only

    sf, engine = session_factory_from_env({"DATABASE_URL": database_url})
    consumer = Consumer({
        "bootstrap.servers": bootstrap,
        "group.id": group_id,
        "auto.offset.reset": offset_reset,
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
    })
    indexer = Indexer(sf, ElasticsearchIndexClient(es_url))
    exiting = False

    def stop(_signum, _frame):
        nonlocal exiting
        exiting = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    try:
        indexer._ensure_indexes()
        consumer.subscribe(list(CONSUMED_TOPICS))
        LOGGER.info("Subscribed to Kafka topics: %s", CONSUMED_TOPICS)
        while not exiting:
            consume_message(consumer.poll(1.0), indexer, consumer)
    finally:
        consumer.close()
        engine.dispose()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", default=os.environ.get("KAFKA_BOOTSTRAP", ""))
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--es-url", default=os.environ.get("ES_URL", ""))
    parser.add_argument("--group-id", default=os.environ.get(
        "KAFKA_INDEXER_GROUP", "podcastark-downstream-indexer-v1"
    ))
    parser.add_argument(
        "--offset-reset", choices=["earliest", "latest"],
        default=os.environ.get("KAFKA_OFFSET_RESET", "earliest"),
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    run(
        bootstrap=args.bootstrap, database_url=args.database_url,
        es_url=args.es_url, group_id=args.group_id, offset_reset=args.offset_reset,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
