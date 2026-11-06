"""Kafka indexer unit tests with SQLite, fake ES, and fake offset commits."""
import json
import struct

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app import models as _models  # register ORM metadata
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.segment import Segment
from services.indexer.consumer import (
    CONSUMED_TOPICS,
    IncompleteIndexSnapshot,
    Indexer,
    InvalidIndexEvent,
    consume_message,
    parse_index_event,
)
from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    EVENT_INDEX_UPDATED,
    TOPIC_BY_EVENT_TYPE,
    build_event,
)
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS,
    SEGMENT_INDEX_ALIAS,
    FakeSearchIndexClient,
    SearchIndexError,
)


class _Msg:
    def __init__(self, event, *, topic=None):
        self._event = event
        self._topic = topic or TOPIC_BY_EVENT_TYPE[event["event_type"]]

    def value(self):
        return json.dumps(self._event).encode("utf-8")

    def topic(self):
        return self._topic

    def error(self):
        return None


class _Consumer:
    def __init__(self):
        self.acks = []

    def commit(self, *, message, asynchronous):
        assert asynchronous is False
        self.acks.append(message)


def _event(event_type, episode="ep1"):
    return build_event(event_type, episode, {"episode_id": episode}).to_dict()


def _setup():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    with sf.begin() as db:
        db.add(Podcast(
            id="pod", title="Podcast", rss_url="https://rss.test",
            category="Technology",
        ))
        db.add(Episode(
            id="ep1", podcast_id="pod", guid="g1", title="Episode",
            status=EpisodeStatus.DISCOVERED, audio_url="https://example.org/e.mp3",
        ))
    client = FakeSearchIndexClient()
    client.create_index(EPISODE_INDEX_ALIAS)
    client.create_index(SEGMENT_INDEX_ALIAS)
    return sf, client


def _seed_segment(sf):
    vector = struct.pack("<1024f", 1.0, *([0.0] * 1023))
    with sf.begin() as db:
        db.add(Segment(
            id="ep1_seg0", episode_id="ep1", start_ms=31000,
            end_ms=37000, text="A real quoted statement",
        ))
        db.add(VectorEmbedding(
            id="SEGMENT_ep1_seg0", ref_id="ep1_seg0",
            kind=EmbeddingKind.SEGMENT,
            dim=1024, model="BAAI/bge-m3", embedding=vector,
        ))


def test_two_stages_with_exactly_once_document_ids_and_manual_offsets():
    sf, es = _setup()
    indexer, kafka = Indexer(sf, es), _Consumer()
    first = _Msg(_event(EVENT_EPISODE_DISCOVERED))
    assert consume_message(first, indexer, kafka) == 0
    assert kafka.acks == [first]
    episode = es.documents(EPISODE_INDEX_ALIAS)["ep1"]
    assert episode["title"] == "Episode"
    assert es.documents(SEGMENT_INDEX_ALIAS) == {}

    _seed_segment(sf)
    second = _Msg(_event(EVENT_INDEX_UPDATED))
    assert consume_message(second, indexer, kafka) == 1
    assert kafka.acks == [first, second]
    segment = es.documents(SEGMENT_INDEX_ALIAS)["ep1_seg0"]
    assert segment["start_ms"] == 31000
    assert len(segment["text_vector"]) == 1024
    # Replay after restart/offset reset is safe: ES overwrite, not append.
    assert consume_message(second, indexer, kafka) == 1
    assert es.documents_count(SEGMENT_INDEX_ALIAS) == 1


def test_no_kafka_commit_if_es_unavailable_and_can_retry():
    sf, es = _setup()
    kafka = _Consumer()
    es.indices.pop(SEGMENT_INDEX_ALIAS)
    indexer = Indexer(sf, es)
    event = _Msg(_event(EVENT_EPISODE_DISCOVERED))
    with pytest.raises(SearchIndexError, match="missing prepared alias"):
        consume_message(event, indexer, kafka)
    assert kafka.acks == []
    es.create_index(SEGMENT_INDEX_ALIAS)
    assert consume_message(event, indexer, kafka) == 0
    assert kafka.acks == [event]


def test_index_updated_without_embeddings_never_partial_commits():
    sf, es = _setup()
    with sf.begin() as db:
        db.add(Segment(
            id="ep1_seg0", episode_id="ep1", start_ms=0,
            end_ms=2000, text="No vector yet",
        ))
    kafka = _Consumer()
    event = _Msg(_event(EVENT_INDEX_UPDATED))
    with pytest.raises(IncompleteIndexSnapshot, match="embedding"):
        consume_message(event, Indexer(sf, es), kafka)
    assert kafka.acks == []
    assert not es.documents(EPISODE_INDEX_ALIAS)


def test_parser_rejects_wrong_topic_or_schema_version():
    event = _event(EVENT_EPISODE_DISCOVERED)
    with pytest.raises(InvalidIndexEvent):
        parse_index_event(json.dumps(event), topic=TOPIC_BY_EVENT_TYPE[EVENT_INDEX_UPDATED])
    event["version"] = 2
    with pytest.raises(InvalidIndexEvent):
        parse_index_event(json.dumps(event), topic=TOPIC_BY_EVENT_TYPE[EVENT_EPISODE_DISCOVERED])
    with pytest.raises(InvalidIndexEvent):
        parse_index_event(b"not json", topic=CONSUMED_TOPICS[0])


def test_parser_accepts_utf8_payload_and_does_not_need_audio_data():
    event = _event(EVENT_INDEX_UPDATED)
    assert parse_index_event(
        json.dumps(event).encode("utf-8"), topic=CONSUMED_TOPICS[1]
    ) == (EVENT_INDEX_UPDATED, "ep1")


def test_late_discovery_never_erases_full_episode_topic_ids():
    sf, es = _setup()
    _seed_segment(sf)
    indexer = Indexer(sf, es)
    with sf.begin() as session:
        session.get(Episode, "ep1").status = EpisodeStatus.INDEXED
    es.index_document(EPISODE_INDEX_ALIAS, "ep1", {
        "episode_id": "ep1", "topic_ids": ["current-topic"],
        "title": "Previously indexed",
    })
    kafka = _Consumer()
    # Cross-topic out-of-order replay must preserve existing metadata.
    assert consume_message(
        _Msg(_event(EVENT_EPISODE_DISCOVERED)), indexer, kafka
    ) == 0
    assert es.documents(EPISODE_INDEX_ALIAS)["ep1"]["topic_ids"] == ["current-topic"]
    assert len(kafka.acks) == 1
