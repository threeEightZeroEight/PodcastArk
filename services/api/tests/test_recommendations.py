"""Content-based recommendations without fabricated user history."""
import os
import struct
from types import SimpleNamespace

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
    assert "Python" in items[0]["reason"] and "历史行为" in items[0]["reason"]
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
    assert data["sections"][0]["items"][0]["reason"] == "最新上线"


def test_home_recommendations_prefer_episode_artwork(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(text("UPDATE podcasts SET image_url='https://example.test/show.jpg'"))
        connection.execute(text("UPDATE episodes SET status='INDEXED'"))
    client = TestClient(api_main.app)
    latest = client.get("/recommendations/home").json()["sections"][0]["items"]
    assert latest[0].get("cover_url") == "https://example.test/show.jpg"

    with engine.begin() as connection:
        connection.execute(text("UPDATE episodes SET image_url='https://example.test/episode.jpg'"))
    engine.dispose()
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _Embedder())
    monkeypatch.setattr(api_main, "_open_search_client", lambda: _Index([_row("s1", "ep1", "pod", 0.94)]))
    response = client.post("/recommendations/home", json={"activity": [{"kind": "search", "query": "电影"}]})
    assert response.status_code == 200
    item = response.json()["sections"][0]["items"][0]
    assert item["cover_url"] == "https://example.test/episode.jpg"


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


def test_history_recommends_unheard_episodes_from_search_and_played_segment(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO segments (id, episode_id, start_ms, end_ms, text) "
            "VALUES ('played','ep1',90000,97000,'电影配乐'), "
            "('played-tail','ep1',97000,120000,'电影中的配乐风格')"
        ))
        for segment_id, value in [("s1", 0.875), ("played", 0.25), ("played-tail", 0.75)]:
            connection.execute(text(
                "INSERT INTO vector_embeddings (id, ref_id, kind, dim, model, embedding) "
                "VALUES (:id, :id, 'SEGMENT', 1024, 'BAAI/bge-m3', :blob)"
            ), {"id": segment_id, "blob": struct.pack("<1024f", *([value] * 1024))})
    engine.dispose()

    def search(index, params):
        vector = params["knn"]["query_vector"]
        rows = {
            0.25: [_row("health", "health-episode", "health-show", 0.94, 67000),
                   _row("weak", "unrelated", "other-show", 0.61)],
            0.5: [_row("self", "ep1", "pod", 0.99),
                  _row("film", "film-episode", "film-show", 0.92)],
        }.get(vector[0], [])
        return _Index(rows).search(index, params)

    embedder = _Embedder()
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: embedder)
    monkeypatch.setattr(api_main, "_open_search_client", lambda: SimpleNamespace(search=search))
    response = TestClient(api_main.app).post("/recommendations/home", json={"activity": [
        {"kind": "search", "query": "如何睡得更好"},
        {"kind": "listen", "episode_id": "ep1", "position_ms": 102000},
    ]})

    assert response.status_code == 200
    section = response.json()["sections"][0]
    assert section["type"] == "HISTORY_MATCH"
    assert [item["segment_id"] for item in section["items"]] == ["health", "film"]
    assert "如何睡得更好" in section["items"][0]["reason"]
    assert "收听" in section["items"][1]["reason"]
    assert section["items"][0]["jump_url"] == "/episode/health-episode?t=67"
    assert embedder.queries == ["如何睡得更好"]


def test_unknown_listening_episode_falls_back_to_latest(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    response = TestClient(api_main.app).post("/recommendations/home", json={"activity": [
        {"kind": "listen", "episode_id": "deleted", "position_ms": 0},
    ]})
    assert response.status_code == 200
    assert response.json()["sections"][0]["type"] == "LATEST_EPISODES"


def test_new_search_changes_the_first_recommendation(monkeypatch):
    topic_vectors = {"电影配乐": 0.25, "睡眠习惯": 0.5}

    def embed(queries):
        return [[topic_vectors[query]] * 1024 for query in queries]

    def search(index, params):
        vector = params["knn"]["query_vector"]
        row = _row("film", "film-episode", "film-show", 0.9) if vector[0] == 0.25 else (
            _row("health", "health-episode", "health-show", 0.9)
        )
        return _Index([row]).search(index, params)

    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: SimpleNamespace(embed_queries=embed))
    monkeypatch.setattr(api_main, "_open_search_client", lambda: SimpleNamespace(search=search))
    client = TestClient(api_main.app)
    film = {"kind": "search", "query": "电影配乐"}
    health = {"kind": "search", "query": "睡眠习惯"}

    first = client.post("/recommendations/home", json={"activity": [film]}).json()
    second = client.post("/recommendations/home", json={"activity": [health, film]}).json()
    assert [item["segment_id"] for item in first["sections"][0]["items"]] == ["film"]
    assert [item["segment_id"] for item in second["sections"][0]["items"]] == ["health", "film"]
