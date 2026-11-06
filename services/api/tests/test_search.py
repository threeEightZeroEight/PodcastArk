"""`/search` 端点测试（注入 Fake 检索客户端；不连真实 ES）。"""
import pytest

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
    assert body["total_is_exact"] is True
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


def test_keyword_pages_keep_exact_total(monkeypatch):
    backend = _RankedSearchClient(keyword=[("a", 3.0), ("b", 2.0), ("c", 1.0)], semantic=[])
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    client = TestClient(api_main.app)

    first = client.get("/search", params={"q": "q", "top_k": 2}).json()
    second = client.get("/search", params={"q": "q", "top_k": 2, "page": 2}).json()

    assert first["total"] == second["total"] == 3
    assert first["total_is_exact"] is True
    assert first["result_window"] is None
    assert first["has_next"] is True and second["has_next"] is False
    assert [item["segment_id"] for item in second["items"]] == ["c"]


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

class _StubSearchClient:
    """按调用顺序返回预置 ES 响应（keyword/semantic 各一次）。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def search(self, index, params):
        self.calls.append((index, params))
        return self._responses[len(self.calls) - 1]


class _FakeQueryEmbedder:
    def embed_queries(self, texts):
        return [[0.0] * 1024 for _ in texts]


class _RankedSearchClient:
    """模拟检索器按请求的 size 返回固定排名，暴露候选窗口变化带来的回归。"""

    def __init__(self, keyword, semantic):
        self.keyword = keyword
        self.semantic = semantic
        self.calls = []

    def search(self, index, params):
        self.calls.append((index, params))
        pairs = self.semantic if "knn" in params else self.keyword
        offset = params.get("from_", 0)
        response = _es_resp(pairs[offset : offset + params["size"]])
        response["hits"]["total"] = {"value": len(pairs)}
        return response


def _es_resp(pairs):
    return {
        "took": 2,
        "hits": {
            "total": {"value": len(pairs)},
            "hits": [
                {
                    "_id": sid,
                    "_score": score,
                    "_source": {
                        "segment_id": sid,
                        "episode_id": "ep1",
                        "text": f"t-{sid}",
                        "start_ms": 0,
                        "topics": [],
                        "topic_ids": [],
                    },
                }
                for sid, score in pairs
            ],
        },
    }


def test_search_semantic_returns_vector_scores(monkeypatch):
    client = _StubSearchClient([_es_resp([("b", 0.91), ("a", 0.5)])])
    monkeypatch.setattr(api_main, "_open_search_client", lambda: client)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())
    body = TestClient(api_main.app).get(
        "/search", params={"q": "threads", "mode": "semantic"}
    ).json()
    assert body["mode"] == "semantic" and body["total"] == 2
    assert body["items"][0]["segment_id"] == "b"
    assert body["items"][0]["scores"] == {"bm25": None, "vector": 0.91, "rrf": None}
    assert "knn" in client.calls[0][1]


def test_search_hybrid_rrf_fuses(monkeypatch):
    client = _StubSearchClient(
        [
            _es_resp([("a", 3.0)]),
            _es_resp([("b", 0.9), ("a", 0.5)]),
        ]
    )
    monkeypatch.setattr(api_main, "_open_search_client", lambda: client)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())
    body = TestClient(api_main.app).get(
        "/search", params={"q": "threads", "mode": "hybrid"}
    ).json()
    assert body["mode"] == "hybrid" and body["total"] == 2
    assert [i["segment_id"] for i in body["items"]] == ["a", "b"]
    top = body["items"][0]
    assert top["scores"]["bm25"] == 3.0 and top["scores"]["vector"] == 0.5
    assert top["scores"]["rrf"] is not None

def test_search_group_by_episode(monkeypatch):
    _fake_client(monkeypatch)
    body = TestClient(api_main.app).get(
        "/search", params={"q": "python", "group_by": "episode"}
    ).json()
    assert "groups" in body
    groups = body["groups"]
    assert len(groups) == 1 and groups[0]["episode_id"] == "ep1"
    assert groups[0]["hit_count"] == 1 and groups[0]["best_hit"]["segment_id"] == "s1"
    assert groups[0]["best_hit"]["jump_url"].startswith("/episode/ep1")


def test_search_without_group_by_has_no_groups(monkeypatch):
    _fake_client(monkeypatch)
    body = TestClient(api_main.app).get("/search", params={"q": "python"}).json()
    assert "groups" not in body


def test_hybrid_pages_keep_the_same_ranking_when_candidate_lists_overlap(monkeypatch):
    backend = _RankedSearchClient(
        keyword=[("a", 3.0), ("c", 2.0)],
        semantic=[("b", 0.9), ("c", 0.8)],
    )
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())
    client = TestClient(api_main.app)

    pages = [
        client.get("/search", params={"q": "threads", "mode": "hybrid", "top_k": 1, "page": page}).json()
        for page in (1, 2, 3)
    ]
    whole = client.get("/search", params={"q": "threads", "mode": "hybrid", "top_k": 3}).json()

    ids = [body["items"][0]["segment_id"] for body in pages]
    assert ids == ["c", "a", "b"]
    assert ids == [item["segment_id"] for item in whole["items"]]
    assert [body["has_next"] for body in pages] == [True, True, False]
    assert all(body["total"] == 3 and body["total_is_exact"] is False for body in pages)
    assert len({params["size"] for _, params in backend.calls}) == 1


def test_semantic_total_counts_browsable_hits_and_preserves_next_page(monkeypatch):
    response = _es_resp([("a", 0.9), ("b", 0.8), ("c", 0.7)])
    response["hits"]["total"] = {"value": 10000}
    backend = _StubSearchClient([response, response])
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())
    client = TestClient(api_main.app)

    first = client.get("/search", params={"q": "q", "mode": "semantic", "top_k": 2}).json()
    second = client.get("/search", params={"q": "q", "mode": "semantic", "top_k": 2, "page": 2}).json()

    assert first["total"] == second["total"] == 3
    assert first["total_is_exact"] is False
    assert first["has_next"] is True and second["has_next"] is False
    assert [hit["segment_id"] for hit in second["items"]] == ["c"]
    assert backend.calls[0][1]["knn"]["k"] == backend.calls[1][1]["knn"]["k"]


def test_hybrid_passes_the_same_filters_to_both_retrievers_on_every_page(monkeypatch):
    backend = _RankedSearchClient(keyword=[("a", 1.0)], semantic=[("b", 0.9)])
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())
    client = TestClient(api_main.app)
    for page in (1, 2):
        response = client.get(
            "/search",
            params={
                "q": "q", "mode": "hybrid", "page": page, "top_k": 1,
                "podcast_id": "pod1", "topic_ids": ["t1", "t2"],
                "date_from": "2024-01-01", "date_to": "2024-12-31",
            },
        )
        assert response.status_code == 200
    expected = [
        {"term": {"podcast_id": "pod1"}},
        {"terms": {"topic_ids": ["t1", "t2"]}},
        {"range": {"published_at": {"gte": "2024-01-01", "lte": "2024-12-31"}}},
    ]
    for _, params in backend.calls:
        actual = params["knn"]["filter"] if "knn" in params else params["query"]["bool"]["filter"]
        assert actual == expected


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_candidate_window_is_bounded_and_rejects_pages_beyond_it(monkeypatch, mode):
    from services.worker.search_query import SEARCH_CANDIDATE_LIMIT

    pairs = [(f"s{i:04}", 1000.0 - i) for i in range(SEARCH_CANDIDATE_LIMIT + 1)]
    keyword = [(f"k{i:04}", 1000.0 - i) for i in range(SEARCH_CANDIDATE_LIMIT + 1)]
    backend = _RankedSearchClient(keyword=keyword, semantic=pairs)
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())
    client = TestClient(api_main.app)

    last = client.get(
        "/search", params={"q": "q", "mode": mode, "top_k": 1, "page": SEARCH_CANDIDATE_LIMIT}
    )
    assert last.status_code == 200
    body = last.json()
    assert body["total"] == body["result_window"] == SEARCH_CANDIDATE_LIMIT
    assert body["total_is_exact"] is False
    assert body["has_next"] is False
    assert len(body["items"]) == 1
    calls_before = len(backend.calls)

    beyond = client.get(
        "/search", params={"q": "q", "mode": mode, "top_k": 1, "page": SEARCH_CANDIDATE_LIMIT + 1}
    )
    assert beyond.status_code == 422
    assert str(SEARCH_CANDIDATE_LIMIT) in beyond.json()["detail"]
    assert len(backend.calls) == calls_before


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
@pytest.mark.parametrize("pairs,page", [([], 1), ([("a", 0.9)], 2)])
def test_empty_candidate_page_has_no_next_page(monkeypatch, mode, pairs, page):
    backend = _RankedSearchClient(keyword=pairs, semantic=pairs)
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _FakeQueryEmbedder())

    response = TestClient(api_main.app).get(
        "/search", params={"q": "q", "mode": mode, "top_k": 1, "page": page, "group_by": "episode"}
    )
    assert response.status_code == 200
    assert response.json()["items"] == response.json()["groups"] == []
    assert response.json()["has_next"] is False
    assert response.json()["total"] == len(pairs)
