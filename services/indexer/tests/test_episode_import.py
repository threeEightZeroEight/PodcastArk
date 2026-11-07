"""Append-only episode bundle imports with real SQLite transactions and fake ES."""
from copy import deepcopy
from datetime import datetime
import struct

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from packages.contracts.episode_bundle import EpisodeBundle
from services.api.app import models as _models  # register ORM metadata
from services.api.app.db.base import Base
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.segment import Segment
from services.api.app.models.segment_topic import SegmentTopic
from services.api.app.models.topic import Topic
from services.api.app.models.topic_release import (
    TopicActiveRelease, TopicIndexStatus, TopicRelease, TopicReleaseStatus,
)
from services.indexer.episode_import import (
    BundleConflictError, IndexSyncError, import_bundle,
)
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS, FakeSearchIndexClient, SearchIndexError,
)
from services.worker.search_query import build_segment_search_params, parse_search_response


def _payload():
    return {
        "schema_version": 1,
        "embedding_model": "BAAI/bge-m3",
        "embedding_dim": 1024,
        "podcast": {
            "id": "pod_new", "title": "New Podcast",
            "rss_url": "https://example.org/new.xml",
            "license_status": "authorized", "allowed_for_processing": True,
        },
        "episode": {
            "id": "ep_new", "podcast_id": "pod_new", "guid": "guid-new",
            "title": "Nebula discussion", "description": "New episode description",
            "audio_url": "https://example.org/new.mp3", "duration_sec": 120,
            "published_at": "2026-11-07T01:02:03Z", "summary": "A discussion of nebulae.",
        },
        "segments": [
            {
                "id": "ep_new_seg0", "start_ms": 31000, "end_ms": 37000,
                "text": "A nebula contains interstellar dust.", "language": "en",
                "asr_confidence": 0.9, "vector": [1.0] + [0.0] * 1023,
            },
            {
                "id": "ep_new_seg1", "start_ms": 40000, "end_ms": 46000,
                "text": "Nebula observations reveal stellar nurseries.", "language": "en",
                "asr_confidence": 0.8, "vector": [0.0, 1.0] + [0.0] * 1022,
            },
        ],
    }


@pytest.fixture
def environment():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    es = FakeSearchIndexClient()
    es.create_index(EPISODE_INDEX_ALIAS)
    es.create_index(SEGMENT_INDEX_ALIAS)
    yield sf, es
    engine.dispose()


def _snapshot(sf):
    with sf() as db:
        return {
            table.name: sorted(
                (tuple(row) for row in db.execute(select(table)).all()), key=repr,
            )
            for table in Base.metadata.sorted_tables
        }


def _counts(sf):
    rows = _snapshot(sf)
    return {name: len(items) for name, items in rows.items()}


def _seed_previous(sf, es):
    stamp = datetime(2026, 10, 1, 0, 0, 0)
    vector = struct.pack("<1024f", 1.0, *([0.0] * 1023))
    with sf.begin() as db:
        db.add(Podcast(
            id="pod_old", title="Existing Podcast", rss_url="https://example.org/old.xml",
            license_status="unknown", allowed_for_processing=False,
        ))
        db.add(Episode(
            id="ep_old", podcast_id="pod_old", guid="guid-old", title="Existing Episode",
            audio_url="https://example.org/old.mp3", summary="Existing summary",
            status=EpisodeStatus.INDEXED, metadata_indexed_at=stamp, full_indexed_at=stamp,
        ))
        db.add(Segment(
            id="ep_old_seg0", episode_id="ep_old", start_ms=0, end_ms=1000,
            text="Existing original evidence", language="en", asr_confidence=0.75,
        ))
        db.add(VectorEmbedding(
            id="SEGMENT_ep_old_seg0", ref_id="ep_old_seg0", kind=EmbeddingKind.SEGMENT,
            dim=1024, model="BAAI/bge-m3", embedding=vector,
        ))
        db.add(TopicRelease(
            release_id="release_current", run_id="run-current",
            status=TopicReleaseStatus.PUBLISHED, index_status=TopicIndexStatus.READY,
        ))
        db.add(TopicActiveRelease(id="current", release_id="release_current"))
        db.add(Topic(
            id="topic_old", name="Existing topic", slug="existing-topic",
            release_id="release_current", embedding_id="TOPIC_topic_old",
        ))
        db.add(VectorEmbedding(
            id="TOPIC_topic_old", ref_id="topic_old", kind=EmbeddingKind.TOPIC,
            dim=1024, model="BAAI/bge-m3", embedding=vector,
        ))
        db.add(SegmentTopic(
            segment_id="ep_old_seg0", topic_id="topic_old", score=0.9,
            release_id="release_current",
        ))
    es.index_document(EPISODE_INDEX_ALIAS, "ep_old", {
        "episode_id": "ep_old", "title": "Existing Episode", "topic_ids": ["topic_old"],
    })
    es.index_document(SEGMENT_INDEX_ALIAS, "ep_old_seg0", {
        "segment_id": "ep_old_seg0", "episode_id": "ep_old",
        "text": "Existing original evidence", "topic_ids": ["topic_old"],
        "text_vector": [1.0] + [0.0] * 1023,
    })


def test_import_commits_transcript_vectors_and_searchable_timestamp(environment):
    sf, es = environment
    result = import_bundle(EpisodeBundle.model_validate(_payload()), sf, es)

    assert (result.episode_id, result.segments, result.created, result.indexed) == (
        "ep_new", 2, True, True,
    )
    with sf() as db:
        episode = db.get(Episode, "ep_new")
        assert episode.status == EpisodeStatus.INDEXED
        assert episode.summary == "A discussion of nebulae."
        assert episode.metadata_indexed_at is not None
        assert episode.full_indexed_at is not None
        assert episode.published_at == datetime(2026, 11, 7, 1, 2, 3)
        segment = db.get(Segment, "ep_new_seg0")
        assert (segment.start_ms, segment.end_ms, segment.language) == (31000, 37000, "en")
        assert segment.asr_confidence == pytest.approx(0.9)
        embedding = db.scalar(select(VectorEmbedding).where(
            VectorEmbedding.ref_id == segment.id, VectorEmbedding.kind == EmbeddingKind.SEGMENT,
        ))
        assert embedding.model == "BAAI/bge-m3" and embedding.dim == 1024
        assert struct.unpack("<1024f", embedding.embedding) == tuple(_payload()["segments"][0]["vector"])
    response = parse_search_response(es.search(
        SEGMENT_INDEX_ALIAS, build_segment_search_params("nebula", size=10, page=1),
    ))
    assert response["total"] == 2
    hit = next(item for item in response["items"] if item["segment_id"] == "ep_new_seg0")
    assert hit["jump_url"] == "/episode/ep_new?t=31"
    assert (hit["start_ms"], hit["end_ms"]) == (31000, 37000)
    assert es.documents(SEGMENT_INDEX_ALIAS)["ep_new_seg0"]["text_vector"] == _payload()["segments"][0]["vector"]


def test_identical_bundle_retries_without_duplicate_rows_or_documents(environment):
    sf, es = environment
    bundle = EpisodeBundle.model_validate(_payload())
    import_bundle(bundle, sf, es)
    before = _counts(sf)
    result = import_bundle(bundle, sf, es)
    assert not result.created and result.indexed and result.segments == 2
    assert _counts(sf) == before
    assert es.documents_count(EPISODE_INDEX_ALIAS) == 1
    assert es.documents_count(SEGMENT_INDEX_ALIAS) == 2


@pytest.mark.parametrize("change", ["text", "remove_segment", "vector", "time", "audio_url", "guid"])
def test_existing_episode_content_cannot_be_overwritten(environment, change):
    sf, es = environment
    payload = _payload()
    import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    before_sql, before_es = _snapshot(sf), deepcopy(es.indices)
    if change == "text":
        payload["segments"][0]["text"] = "Changed original evidence"
    elif change == "remove_segment":
        payload["segments"].pop()
    elif change == "vector":
        payload["segments"][0]["vector"] = [0.0, 1.0] + [0.0] * 1022
    elif change == "time":
        payload["segments"][0]["start_ms"] = 32000
    elif change == "audio_url":
        payload["episode"]["audio_url"] = "https://example.org/replacement.mp3"
    else:
        payload["episode"]["guid"] = "replacement-guid"
    with pytest.raises(BundleConflictError):
        import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    assert _snapshot(sf) == before_sql
    assert es.indices == before_es


def test_guid_collision_under_another_episode_id_is_rejected(environment):
    sf, es = environment
    _seed_previous(sf, es)
    payload = _payload()
    payload["podcast"].update(id="pod_old", title="Existing Podcast", rss_url="https://example.org/old.xml")
    payload["episode"].update(podcast_id="pod_old", guid="guid-old")
    before = _snapshot(sf)
    with pytest.raises(BundleConflictError):
        import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    assert _snapshot(sf) == before


def test_rss_collision_under_another_podcast_id_is_rejected(environment):
    sf, es = environment
    _seed_previous(sf, es)
    payload = _payload()
    payload["podcast"]["rss_url"] = "https://example.org/old.xml"
    before = _snapshot(sf)
    with pytest.raises(BundleConflictError):
        import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    assert _snapshot(sf) == before


def test_existing_podcast_id_cannot_be_rebound_to_another_rss(environment):
    sf, es = environment
    _seed_previous(sf, es)
    payload = _payload()
    payload["podcast"]["id"] = "pod_old"
    payload["episode"]["podcast_id"] = "pod_old"
    before = _snapshot(sf)
    with pytest.raises(BundleConflictError):
        import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    assert _snapshot(sf) == before


def test_segment_id_owned_by_another_episode_is_rejected(environment):
    sf, es = environment
    _seed_previous(sf, es)
    payload = _payload()
    payload["segments"][0]["id"] = "ep_old_seg0"
    before = _snapshot(sf)
    with pytest.raises(BundleConflictError):
        import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    assert _snapshot(sf) == before


def test_new_episode_under_existing_podcast_preserves_its_metadata(environment):
    sf, es = environment
    _seed_previous(sf, es)
    payload = _payload()
    payload["podcast"].update(id="pod_old", title="Existing Podcast", rss_url="https://example.org/old.xml")
    payload["episode"]["podcast_id"] = "pod_old"
    original = _snapshot(sf)["podcasts"]
    result = import_bundle(EpisodeBundle.model_validate(payload), sf, es)
    assert result.created and result.indexed
    assert _snapshot(sf)["podcasts"] == original


def test_import_preserves_existing_data_and_active_topic_release(environment):
    sf, es = environment
    _seed_previous(sf, es)
    original_sql, original_es = _snapshot(sf), deepcopy(es.indices)
    import_bundle(EpisodeBundle.model_validate(_payload()), sf, es)
    after = _snapshot(sf)
    for table, rows in original_sql.items():
        assert all(row in after[table] for row in rows), table
    for table in ("topics", "segment_topics", "topic_releases", "topic_active_release"):
        assert after[table] == original_sql[table]
    for index, data in original_es.items():
        for key, document in data["docs"].items():
            assert es.documents(index)[key] == document
    assert es.documents(SEGMENT_INDEX_ALIAS)["ep_new_seg0"]["topic_ids"] == []


@pytest.mark.parametrize("failure_stage", ["index_document", "refresh"])
def test_es_failure_leaves_committed_episode_recoverable_on_same_bundle(environment, monkeypatch, failure_stage):
    sf, es = environment
    bundle = EpisodeBundle.model_validate(_payload())
    original = getattr(es, failure_stage)

    def fail_write(*args, **kwargs):
        raise SearchIndexError("ES temporarily unavailable")

    monkeypatch.setattr(es, failure_stage, fail_write)
    with pytest.raises(IndexSyncError):
        import_bundle(bundle, sf, es)
    with sf() as db:
        assert db.get(Episode, "ep_new").status == EpisodeStatus.ANALYZING
        assert db.get(Episode, "ep_new").full_indexed_at is None
        assert db.get(Segment, "ep_new_seg1") is not None
    before = _counts(sf)
    monkeypatch.setattr(es, failure_stage, original)
    result = import_bundle(bundle, sf, es)
    assert not result.created and result.indexed
    assert _counts(sf) == before
    with sf() as db:
        assert db.get(Episode, "ep_new").status == EpisodeStatus.INDEXED
    assert es.documents_count(SEGMENT_INDEX_ALIAS) == 2


def test_episode_is_not_marked_indexed_until_search_indexes_are_refreshed(environment, monkeypatch):
    sf, es = environment
    original = es.refresh
    refreshed = []

    def refresh(index):
        with sf() as db:
            episode = db.get(Episode, "ep_new")
            assert episode is not None and episode.status == EpisodeStatus.ANALYZING
            assert episode.full_indexed_at is None
        refreshed.append(index)
        return original(index)

    monkeypatch.setattr(es, "refresh", refresh)
    result = import_bundle(EpisodeBundle.model_validate(_payload()), sf, es)
    assert result.indexed
    assert {EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS}.issubset(refreshed)


def test_sql_commit_failure_rolls_back_every_row_before_any_es_write(environment):
    sf, es = environment

    class FailingCommitSession(Session):
        pass

    def fail_commit(_session):
        raise SQLAlchemyError("injected transaction failure")

    event.listen(FailingCommitSession, "before_commit", fail_commit)
    failing_sf = sessionmaker(bind=sf.kw["bind"], class_=FailingCommitSession)
    before = _snapshot(sf)
    with pytest.raises(SQLAlchemyError, match="injected transaction failure"):
        import_bundle(EpisodeBundle.model_validate(_payload()), failing_sf, es)
    assert _snapshot(sf) == before
    assert es.index_calls == []


def test_dry_run_validates_without_sql_or_es_changes(environment):
    sf, es = environment
    _seed_previous(sf, es)
    before_sql, before_es, before_calls = _snapshot(sf), deepcopy(es.indices), list(es.index_calls)
    result = import_bundle(EpisodeBundle.model_validate(_payload()), sf, es, dry_run=True)
    assert result.episode_id == "ep_new" and result.segments == 2 and not result.indexed
    assert _snapshot(sf) == before_sql
    assert es.indices == before_es and es.index_calls == before_calls


@pytest.mark.parametrize("missing", [EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS])
def test_missing_prepared_index_is_rejected_before_database_changes(environment, missing):
    sf, es = environment
    es.indices.pop(missing)
    before_sql, before_es = _snapshot(sf), deepcopy(es.indices)
    with pytest.raises(IndexSyncError):
        import_bundle(EpisodeBundle.model_validate(_payload()), sf, es)
    assert _snapshot(sf) == before_sql
    assert es.indices == before_es and es.index_calls == []
