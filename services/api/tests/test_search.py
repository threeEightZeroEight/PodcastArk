"""`/search` 端点测试（注入 Fake 检索客户端；不连真实 ES）。"""
from fastapi.testclient import TestClient

from services.api.app import main as api_main
from services.worker.search_index import FakeSearchIndexClient


def _fake_client(monkeypatch):
    client = FakeSearchIndexClient()
    client.index_document(
        "segment_index",
        "s1",
        {
            "segment_id": "s1",
            "episode_id": "ep1",
            "podcast_id": "pod1",
            "episode_title": "Intro to Python",
            "podcast_title": "Real Python",
            "text": "welcome to python basics and python tips",
            "start_ms": 0,
            "end_ms": 1000,
            "audio_url": "http://a",
            "topics": ["Python"],
            "topic_ids": ["t1"],
        },
    )
    client.index_document(
        "segment_index",
        "s2",
        {
            "segment_id": "s2",
            "episode_id": "ep2",
            "podcast_id": "pod2",
            "episode_title": "Cooking",
            "podcast_title": "Kitchen",
            "text": "how to cook pasta",
            "start_ms": 5000,
            "end_ms": 6000,
            "audio_url": "http://b",
            "topics": [],
            "topic_ids": [],
        },
    )
    monkeypatch.setattr(api_main, "_open_search_client", lambda: client)
    return client


def test_search_keyword_returns_contract_fields(tmp_path, monkeypatch):
    _fake_client(monkeypatch)
    body = TestClient(api_main.app).get("/search", params={"q": "python", "mode": "keyword"}).json()
    assert body["query"] == "python"
    assert body["mode"] == "keyword"
    assert body["total"] == 1
    assert body["page"] == 1 and body["page_size"] == 20 and body["has_next"] is False
    hit = body["items"][0]
    assert hit["segment_id"] == "s1"
    assert hit["episode_id"] == "ep1"
    assert hit["jump_url"] == "/episode/ep1?t=0"
    assert hit["topics"] == [{"id": "t1", "name": "Python"}]
    assert hit["scores"]["bm25"] is not None and hit["scores"]["vector"] is None
    assert "<em>python</em>" in hit["highlight"]
    assert hit["reason"]


def test_search_defaults_to_keyword_when_mode_omitted(monkeypatch):
    _fake_client(monkeypatch)
    body = TestClient(api_main.app).get("/search", params={"q": "python"}).json()
    assert body["mode"] == "keyword" and body["total"] == 1


def test_search_podcast_filter_excludes(tmp_path, monkeypatch):
    _fake_client(monkeypatch)
    body = TestClient(api_main.app).get(
        "/search", params={"q": "python", "podcast_id": "pod2"}
    ).json()
    assert body["total"] == 0 and body["items"] == []


def test_search_paging_has_next(monkeypatch):
    _fake_client(monkeypatch)
    body = TestClient(api_main.app).get(
        "/search", params={"q": "python", "top_k": 1}
    ).json()
    assert body["page_size"] == 1 and body["has_next"] is False


def test_search_semantic_returns_501(monkeypatch):
    _fake_client(monkeypatch)
    resp = TestClient(api_main.app).get("/search", params={"q": "python", "mode": "semantic"})
    assert resp.status_code == 501
    assert "embedding" in resp.json()["detail"]


def test_search_hybrid_returns_501(monkeypatch):
    _fake_client(monkeypatch)
    resp = TestClient(api_main.app).get("/search", params={"q": "python", "mode": "hybrid"})
    assert resp.status_code == 501


def test_search_invalid_mode_422(monkeypatch):
    _fake_client(monkeypatch)
    assert TestClient(api_main.app).get("/search", params={"q": "x", "mode": "bogus"}).status_code == 422


def test_search_empty_query_422(monkeypatch):
    _fake_client(monkeypatch)
    assert TestClient(api_main.app).get("/search", params={"q": "   "}).status_code == 422


def test_search_es_url_missing_503(monkeypatch):
    monkeypatch.delenv("ES_URL", raising=False)
    resp = TestClient(api_main.app).get("/search", params={"q": "python", "mode": "keyword"})
    assert resp.status_code == 503
    assert "ES_URL" in resp.json()["detail"]