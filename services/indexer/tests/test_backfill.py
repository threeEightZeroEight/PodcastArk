"""Ensure failed/discovered episodes become metadata-searchable after handover."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.app.db.base import Base
from services.api.app import models as _models
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.indexer.backfill import backfill_pending_metadata, pending_metadata_ids
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS,
    FakeSearchIndexClient, SearchIndexError,
)


def _seed():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    with sf.begin() as session:
        session.add(Podcast(id="pod", title="Pod", rss_url="https://pod.test/rss"))
        for identifier, status in [
            ("ep-indexed", EpisodeStatus.INDEXED),
            ("ep-failed", EpisodeStatus.FAILED),
            ("ep-discovered", EpisodeStatus.DISCOVERED),
        ]:
            session.add(Episode(
                id=identifier,
                podcast_id="pod",
                guid=identifier,
                title=f"Real Python {identifier}",
                status=status,
            ))
    es = FakeSearchIndexClient()
    es.create_index(EPISODE_INDEX_ALIAS)
    es.create_index(SEGMENT_INDEX_ALIAS)
    # Existing indexed episode carries topic IDs and must not be overwritten.
    es.index_document(EPISODE_INDEX_ALIAS, "ep-indexed", {
        "episode_id": "ep-indexed", "title": "Python already indexed",
        "topic_ids": ["active-topic"],
    })
    return sf, es


def test_backfill_only_nonindexed_metadata_preserves_existing_topics():
    sf, es = _seed()
    response = backfill_pending_metadata(sf, es)
    assert response["candidate_count"] == response["indexed_count"] == 2
    assert es.documents_count(EPISODE_INDEX_ALIAS) == 3
    assert es.documents_count(SEGMENT_INDEX_ALIAS) == 0
    assert es.documents(EPISODE_INDEX_ALIAS)["ep-indexed"]["topic_ids"] == ["active-topic"]
    assert es.documents(EPISODE_INDEX_ALIAS)["ep-failed"]["title"] == "Real Python ep-failed"
    assert backfill_pending_metadata(sf, es)["indexed_count"] == 2
    assert es.documents_count(EPISODE_INDEX_ALIAS) == 3


def test_dry_run_does_not_touch_es_and_limit_is_stable():
    sf, es = _seed()
    before = dict(es.documents(EPISODE_INDEX_ALIAS))
    response = backfill_pending_metadata(sf, es, dry_run=True, limit=1)
    assert response["dry_run"] and response["indexed_count"] == 0
    assert response["episode_ids"] == ["ep-discovered"]
    assert es.documents(EPISODE_INDEX_ALIAS) == before


def test_no_alias_no_mutations_or_partial_success():
    sf, es = _seed()
    es.indices.pop(SEGMENT_INDEX_ALIAS)
    with pytest.raises(SearchIndexError, match="missing prepared alias"):
        backfill_pending_metadata(sf, es)
    assert es.documents_count(EPISODE_INDEX_ALIAS) == 1


def test_invalid_limit_rejected():
    sf, _es = _seed()
    with pytest.raises(ValueError, match="limit"):
        pending_metadata_ids(sf, limit=0)
