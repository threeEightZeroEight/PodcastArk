"""Regression tests for long-episode transcript and segment pagination."""
import os
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.api.app import main as api_main
from services.api.tests.test_api_min import _prepare


def _seed(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO segments (id, episode_id, start_ms, end_ms, text) "
                "VALUES (:id, 'ep1', :start, :end, :content)"
            ),
            [
                {"id": "s2", "start": 1000, "end": 2000, "content": "two"},
                {"id": "s3", "start": 2000, "end": 3000, "content": "three"},
                {"id": "s4", "start": 2000, "end": 3500, "content": "four"},
                {"id": "s5", "start": 4000, "end": 5000, "content": "five"},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO segment_topics (segment_id, topic_id, score, release_id) "
                "VALUES ('s3', 't2', 0.7, 'rel1')"
            )
        )
    engine.dispose()
    return TestClient(api_main.app)


def test_transcript_walks_every_page_without_gaps_or_duplicates(tmp_path, monkeypatch):
    client = _seed(tmp_path, monkeypatch)
    first = client.get("/episodes/ep1/transcript", params={"limit": 2}).json()
    assert first["total"] == 5
    assert first["offset"] == 0 and first["limit"] == 2 and first["has_next"]
    pages = [first]
    offset = 2
    while pages[-1]["has_next"]:
        pages.append(client.get(
            "/episodes/ep1/transcript", params={"limit": 2, "offset": offset}
        ).json())
        offset += len(pages[-1]["segments"])
    segment_ids = [s["segment_id"] for page in pages for s in page["segments"]]
    assert segment_ids == ["s1", "s2", "s3", "s4", "s5"]
    assert pages[-1]["has_next"] is False
    assert client.get(
        "/episodes/ep1/transcript", params={"limit": 2, "offset": 20}
    ).json()["segments"] == []


def test_segment_pages_scope_topic_ids_to_the_page(tmp_path, monkeypatch):
    client = _seed(tmp_path, monkeypatch)
    first = client.get("/episodes/ep1/segments", params={"limit": 2}).json()
    assert first["total"] == 5 and first["has_next"] is True
    assert [item["id"] for item in first["items"]] == ["s1", "s2"]
    assert first["items"][0]["topic_ids"] == ["t1"]
    next_page = client.get(
        "/episodes/ep1/segments", params={"limit": 2, "offset": 2}
    ).json()
    assert next_page["offset"] == 2
    assert [item["id"] for item in next_page["items"]] == ["s3", "s4"]
    assert next_page["items"][0]["topic_ids"] == ["t2"]
    last = client.get(
        "/episodes/ep1/segments", params={"limit": 2, "offset": 4}
    ).json()
    assert last["count"] == 1 and last["has_next"] is False


def test_transcript_uses_existing_single_page_contract(tmp_path, monkeypatch):
    client = _seed(tmp_path, monkeypatch)
    body = client.get("/episodes/ep1/transcript").json()
    assert len(body["segments"]) == 5
    assert body["episode_id"] == "ep1"


@pytest.mark.parametrize("ms,expected_offset,ids", [
    (0, 0, ["s1", "s2"]),
    (2000, 2, ["s3", "s4"]),
    (3900, 2, ["s3", "s4"]),
    (90000, 4, ["s5"]),
])
def test_timestamp_locates_a_bounded_page(tmp_path, monkeypatch, ms, expected_offset, ids):
    client = _seed(tmp_path, monkeypatch)
    response = client.get("/episodes/ep1/transcript", params={"limit": 2, "offset": 99, "around_ms": ms})
    assert response.status_code == 200
    body = response.json()
    assert body["offset"] == expected_offset
    assert [segment["segment_id"] for segment in body["segments"]] == ids
    assert body["total"] == 5


@pytest.mark.parametrize("ms", [-1, "invalid", 9223372036854775808])
def test_timestamp_validation_rejects_invalid_input(tmp_path, monkeypatch, ms):
    client = _seed(tmp_path, monkeypatch)
    assert client.get("/episodes/ep1/transcript", params={"around_ms": ms}).status_code == 422
