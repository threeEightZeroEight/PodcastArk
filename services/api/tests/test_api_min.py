"""最小只读 API 测试（SQLite；不连真实 MySQL）。"""
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.api.app import main as api_main
from services.api.app.db.base import Base


def _prepare(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'api.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('0006_topic_releases')"))
        conn.execute(
            text("INSERT INTO podcasts (id, title, rss_url, allowed_for_processing) VALUES ('pod','P','u',1)")
        )
        conn.execute(
            text("INSERT INTO episodes (id, podcast_id, guid, title, status, summary) VALUES ('ep1','pod','g','T','ANALYZING','sum')")
        )
        conn.execute(text("INSERT INTO segments (id, episode_id, start_ms, end_ms, text) VALUES ('s1','ep1',0,1000,'hello')"))
        conn.execute(text("INSERT INTO topic_active_release (id, release_id) VALUES ('current','rel1')"))
        conn.execute(text("INSERT INTO segment_topics (segment_id, topic_id, score, release_id) VALUES ('s1','t1',1.0,'rel1')"))
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", url)


def test_health_ok(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    body = TestClient(api_main.app).get("/health").json()
    assert body["status"] == "ok" and body["migration"] == "0006_topic_releases"


def test_list_episodes_by_podcast(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    body = TestClient(api_main.app).get("/episodes", params={"podcast_id": "pod"}).json()
    assert body["count"] == 1
    item = body["items"][0]
    assert item["id"] == "ep1" and item["podcast_id"] == "pod" and item["has_summary"] in (1, True)


def test_episode_segments_with_active_release_topics(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    body = TestClient(api_main.app).get("/episodes/ep1/segments").json()
    assert body["count"] == 1 and body["active_release"] == "rel1"
    assert body["items"][0]["topic_ids"] == ["t1"]
    assert body["items"][0]["text"] == "hello"


def test_episode_segments_404(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert TestClient(api_main.app).get("/episodes/missing/segments").status_code == 404


def test_health_degraded_without_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    body = TestClient(api_main.app).get("/health").json()
    assert body["status"] == "degraded"