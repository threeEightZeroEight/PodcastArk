"""Untranscribed episodes can be found by searchable metadata alone."""
import pytest
from fastapi.testclient import TestClient

from packages.contracts.models import EpisodeMetadataSearchResponse
from services.api.app import main as api_main
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS, FakeSearchIndexClient,
)


@pytest.fixture
def client_and_es(monkeypatch):
    es = FakeSearchIndexClient()
    es.create_index(EPISODE_INDEX_ALIAS)
    es.create_index(SEGMENT_INDEX_ALIAS)
    for index, title, desc, podcast, published in [
        ("ep-pre", "Python news", "Weekly Python roundup", "pod1", "2026-11-01"),
        ("ep-old", "Python experts", "Interviews about Python", "pod2", "2026-09-01"),
        ("ep-other", "Travel and culture", "Mountain tours", "pod1", "2026-10-01"),
    ]:
        es.index_document(EPISODE_INDEX_ALIAS, index, {
            "episode_id": index, "podcast_id": podcast, "title": title,
            "description": desc, "author": "Podcast Ark",
            "category": "Technology", "published_at": published,
            "audio_url": "https://example.test/audio.mp3",
            "duration_sec": None,
        })
    monkeypatch.setattr(api_main, "_open_search_client", lambda: es)
    return TestClient(api_main.app), es


def test_search_finds_metadata_without_any_transcribed_segment(client_and_es):
    client, es = client_and_es
    assert es.documents_count(SEGMENT_INDEX_ALIAS) == 0
    resp = client.get("/search/episodes", params={"q": "Python"})
    assert resp.status_code == 200
    result = EpisodeMetadataSearchResponse.model_validate(resp.json())
    assert result.mode == "metadata" and result.total == 2
    assert {item.episode_id for item in result.items} == {"ep-pre", "ep-old"}
    assert all(item.jump_url.startswith("/episode/") for item in result.items)
    assert result.total_is_exact is True


def test_metadata_page_filter_and_stable_sorted_results(client_and_es):
    client, _es = client_and_es
    first = client.get("/search/episodes", params={
        "q": "Python", "page": 1, "page_size": 1,
    }).json()
    second = client.get("/search/episodes", params={
        "q": "Python", "page": 2, "page_size": 1,
    }).json()
    assert first["has_next"] is True and second["has_next"] is False
    assert first["items"][0]["episode_id"] != second["items"][0]["episode_id"]
    filtered = client.get("/search/episodes", params={
        "q": "Python", "podcast_id": "pod2",
    }).json()
    assert [item["episode_id"] for item in filtered["items"]] == ["ep-old"]
    by_date = client.get("/search/episodes", params={
        "q": "Python", "date_from": "2026-10-01",
    }).json()
    assert [item["episode_id"] for item in by_date["items"]] == ["ep-pre"]


@pytest.mark.parametrize("query", ["", "  "])
def test_metadata_search_rejects_blank_queries(client_and_es, query):
    client, _es = client_and_es
    assert client.get("/search/episodes", params={"q": query}).status_code == 422


def test_metadata_search_validates_date_range_and_page(client_and_es):
    client, _es = client_and_es
    assert client.get("/search/episodes", params={
        "q": "Python", "date_from": "2026-12-01", "date_to": "2026-01-01"
    }).status_code == 422
    assert client.get("/search/episodes", params={
        "q": "Python", "page": 0
    }).status_code == 422


def test_metadata_search_returns_503_when_es_fails(monkeypatch):
    class _Broken:
        def search(self, *_args):
            raise api_main.SearchIndexError("not connected")
    monkeypatch.setattr(api_main, "_open_search_client", lambda: _Broken())
    resp = TestClient(api_main.app).get("/search/episodes", params={"q": "Python"})
    assert resp.status_code == 503
