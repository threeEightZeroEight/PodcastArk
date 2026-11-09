"""Content-based recommendations without fabricated user history."""
import os

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.api.app import main as api_main
from services.api.app.recommendation import recommendation_items
from services.api.tests.test_api_min import _prepare


class _Embedder:
    def __init__(self):
        self.queries = []

    def embed_queries(self, queries):
        self.queries.extend(queries)
        return [[0.25] * 1024 for _ in queries]


class _Index:
    def __init__(self, rows):
        self.calls = []
        self.rows = rows

    def search(self, index, params):
        self.calls.append((index, params))
        return {
            "took": 3,
            "hits": {
                "total": {"value": len(self.rows)},
                "hits": [
                    {
                        "_id": row["segment_id"],
                        "_score": row["score"],
                        "_source": {
                            "segment_id": row["segment_id"],
                            "episode_id": row["episode_id"],
                            "podcast_id": row["podcast_id"],
                            "episode_title": row.get("title", "Episode"),
                            "start_ms": row["start_ms"],
                            "end_ms": row["start_ms"] + 30000,
                            "text": "about the topic",
                        },
                    }
                    for row in self.rows
                ],
            },
        }


def _row(sid, episode, podcast, score, start=2000):
    return {"segment_id": sid, "episode_id": episode, "podcast_id": podcast,
            "score": score, "start_ms": start}


def test_interest_recommendations_use_real_knn_and_jump_to_segment(monkeypatch):
    embedder = _Embedder()
    backend = _Index([
        _row("s11", "e1", "p1", 0.95, 90123),
        _row("s12", "e1", "p1", 0.94, 123456),
        _row("s21", "e2", "p2", 0.92, 3000),
    ])
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: embedder)
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    response = TestClient(api_main.app).get(
        "/recommendations/home",
        params=[("interests", "Python"), ("interests", "AI"), ("limit", "3")],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["sections"][0]["type"] == "INTEREST_MATCH"
    items = data["sections"][0]["items"]
    assert [i["segment_id"] for i in items] == ["s11", "s21"]
    assert items[0]["item_type"] == "SEGMENT"
    assert items[0]["jump_url"] == "/episode/e1?t=90"
    assert "Python" in items[0]["reason"] and "行为画像" in items[0]["reason"]
    assert embedder.queries == ["Python；AI"]
    assert backend.calls[0][1]["knn"]["field"] == "text_vector"


def test_interest_limits_and_empty_interest_rejected(monkeypatch):
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _Embedder())
    monkeypatch.setattr(api_main, "_open_search_client", lambda: _Index([]))
    client = TestClient(api_main.app)
    assert client.get("/recommendations/home", params={"interests": "  "}).status_code == 422
    assert client.get(
        "/recommendations/home", params=[("interests", f"tag{i}") for i in range(9)]
    ).status_code == 422
    body = client.get("/recommendations/home", params={"interests": "Python"}).json()
    assert body["sections"][0]["items"] == []


def test_no_embedding_provider_does_not_claim_personalization(monkeypatch):
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: (_ for _ in ()).throw(
        api_main.HTTPException(status_code=501, detail="embedding unavailable")
    ))
    response = TestClient(api_main.app).get(
        "/recommendations/home", params={"interests": "Python"}
    )
    assert response.status_code == 501


def test_user_id_only_is_still_explicitly_cold_start(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(text("UPDATE episodes SET status='INDEXED'"))
    engine.dispose()
    data = TestClient(api_main.app).get(
        "/recommendations/home", params={"user_id": "unknown-user"}
    ).json()
    assert data["sections"][0]["type"] == "LATEST_EPISODES"
    assert "冷启动" in data["sections"][0]["items"][0]["reason"]


def test_recent_search_and_listen_signals_exclude_seed(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(text("UPDATE episodes SET status='INDEXED'"))
    engine.dispose()
    embedder = _Embedder()
    backend = _Index([
        _row("s11", "ep1", "p1", 0.95),
        _row("s21", "ep2", "p2", 0.92),
    ])
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: embedder)
    monkeypatch.setattr(api_main, "_open_search_client", lambda: backend)
    response = TestClient(api_main.app).get(
        "/recommendations/home",
        params=[
            ("recent_searches", "心脏"),
            ("recent_episode_ids", "ep1"),
            ("limit", "3"),
        ],
    )
    assert response.status_code == 200
    items = response.json()["sections"][0]["items"]
    assert [item["episode_id"] for item in items] == ["ep2"]
    assert "最近搜索" in items[0]["reason"] and "最近收听" in items[0]["reason"]
    assert "心脏" in embedder.queries[0] and "T" in embedder.queries[0] and "sum" in embedder.queries[0]


def test_diversity_limits_one_podcast_then_backfills():
    rows = [
        {
            "segment_id": f"s{i}", "episode_id": f"e{i}",
            "podcast_id": "p1" if i < 5 else "p2",
            "episode_title": f"Episode {i}",
            "start_ms": 0, "end_ms": 1000, "jump_url": f"/episode/e{i}?t=0",
            "scores": {"vector": 0.99 - i * 0.01},
        }
        for i in range(6)
    ]
    result = recommendation_items(rows, ["Python"], limit=4)
    assert len(result) == 4
    assert "e5" in {r["episode_id"] for r in result}
    assert len({r["episode_id"] for r in result}) == 4
