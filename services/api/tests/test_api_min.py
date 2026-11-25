"""最小只读 API 测试（SQLite；不连真实 MySQL）。"""
import os

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.api.app import main as api_main
from services.api.app import models as _models  # noqa: F401  导入即注册 ORM 到 Base.metadata
from services.api.app.db.base import Base


def _prepare(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'api.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('0007_episode_artwork')"))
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
    assert body["status"] == "ok" and body["migration"] == "0007_episode_artwork"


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

def test_get_episode_ok(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    body = TestClient(api_main.app).get("/episodes/ep1").json()
    assert body["episode_id"] == "ep1"
    assert body["podcast_id"] == "pod"
    assert body["status"] == "ANALYZING"
    assert body["podcast_title"] == "P"
    assert body["published_at"] is None


def test_get_episode_404(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert TestClient(api_main.app).get("/episodes/missing").status_code == 404


def test_episode_transcript_ok(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    body = TestClient(api_main.app).get("/episodes/ep1/transcript").json()
    assert body["episode_id"] == "ep1"
    assert len(body["segments"]) == 1
    seg = body["segments"][0]
    assert seg["segment_id"] == "s1" and seg["text"] == "hello"
    assert seg["start_ms"] == 0 and seg["end_ms"] == 1000


def test_episode_transcript_404(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert TestClient(api_main.app).get("/episodes/missing/transcript").status_code == 404

def test_admin_jobs_list_and_filter(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO processing_jobs (id, episode_id, job_type, status, retry_count) "
                "VALUES ('j1','ep1','DOWNLOAD','SUCCESS',0)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO processing_jobs (id, episode_id, job_type, status, retry_count) "
                "VALUES ('j2','ep1','ANALYZE','FAILED',3)"
            )
        )
    engine.dispose()
    client = TestClient(api_main.app)
    body = client.get("/admin/jobs").json()
    assert body["total"] == 2 and len(body["items"]) == 2
    failed = client.get("/admin/jobs", params={"status": "FAILED"}).json()
    assert failed["total"] == 1
    assert failed["items"][0]["job_id"] == "j2"
    assert failed["items"][0]["job_type"] == "ANALYZE"
    assert failed["items"][0]["retry_count"] == 3

def test_admin_stats_counts(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    monkeypatch.delenv("ES_URL", raising=False)
    body = TestClient(api_main.app).get("/admin/stats").json()
    assert body["podcasts"] == 1
    assert body["episodes"] == 1
    assert body["segments"] == 1
    assert body["indexed_segments"] == 0
    assert body["processing_jobs"] == {}
    assert body["metadata_index_delay_sec"] == 0
    assert body["full_index_delay_sec"] == 0


def test_admin_stats_index_delays(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    monkeypatch.delenv("ES_URL", raising=False)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE episodes SET created_at='2022-03-18 12:00:00', "
                "metadata_indexed_at='2022-03-18 12:01:00', "
                "full_indexed_at='2022-03-18 12:02:00' WHERE id='ep1'"
            )
        )
    engine.dispose()
    body = TestClient(api_main.app).get("/admin/stats").json()
    assert body["metadata_index_delay_sec"] == 60
    assert body["full_index_delay_sec"] == 120

def test_admin_retry_job(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO processing_jobs (id, episode_id, job_type, status, retry_count, error) "
                "VALUES ('jf','ep1','DOWNLOAD','FAILED',3,'boom')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO processing_jobs (id, episode_id, job_type, status, retry_count) "
                "VALUES ('js','ep1','INDEX','SUCCESS',0)"
            )
        )
    engine.dispose()
    client = TestClient(api_main.app)
    r = client.post("/admin/jobs/jf/retry")
    assert r.status_code == 200 and r.json() == {"job_id": "jf", "status": "PENDING"}
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT status, retry_count, error FROM processing_jobs WHERE id='jf'")
        ).fetchone()
    engine.dispose()
    assert row.status == "PENDING" and row.retry_count == 0 and row.error is None
    assert client.post("/admin/jobs/js/retry").status_code == 409
    assert client.post("/admin/jobs/missing/retry").status_code == 404

def _add_topic_with_claim(tmp_path, monkeypatch, *, topic_id="t1", name="ai", stance="SUPPORT"):
    import os as _os

    engine = create_engine(_os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO topics (id, name, release_id) VALUES (:i, :n, 'rel1')"),
            {"i": topic_id, "n": name},
        )
        if stance is not None:
            for cid in ("c1", "c2"):
                conn.execute(
                    text(
                        "INSERT INTO claims (id, segment_id, stance, claim_text, "
                        "evidence_text, confidence) VALUES (:c,'s1',:s,'ct','et',0.9)"
                    ),
                    {"c": cid, "s": stance},
                )
    engine.dispose()


def test_topic_opinions_grouped(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch, stance="SUPPORT")
    body = TestClient(api_main.app).get("/topics/t1/opinions").json()
    assert body["topic_id"] == "t1" and body["topic_name"] == "ai"
    assert body["insufficient_evidence"] is False
    assert len(body["stances"]) == 1
    group = body["stances"][0]
    assert group["stance"] == "SUPPORT" and len(group["claims"]) == 2
    claim = group["claims"][0]
    assert claim["claim_id"] in ("c1", "c2") and claim["jump_url"] == "/episode/ep1?t=0"


def test_topic_opinions_insufficient(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch, topic_id="t2", name="x", stance=None)
    body = TestClient(api_main.app).get("/topics/t2/opinions").json()
    assert body["insufficient_evidence"] is True
    assert body["insufficient_evidence_reason"] == "INSUFFICIENT_CLAIMS"
    assert body["stances"] == []


def test_topic_opinions_summary_uses_llm(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch, stance="SUPPORT")

    class _FakeLLM:
        def chat(self, messages, **kwargs):
            return "LLM 摘要"

    monkeypatch.setattr(api_main, "_open_llm", lambda: _FakeLLM())
    body = TestClient(api_main.app).get("/topics/t1/opinions").json()
    assert body["stances"][0]["summary"] == "LLM 摘要"


def test_topic_opinions_404(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert TestClient(api_main.app).get("/topics/missing/opinions").status_code == 404

def test_topic_graph(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch)  # 建立 topic t1
    client = TestClient(api_main.app)
    body = client.get("/topics/t1/graph").json()
    types = {n["type"] for n in body["nodes"]}
    assert {"TOPIC", "SEGMENT", "EPISODE", "PODCAST"} <= types
    assert any(
        e["type"] == "MENTIONS" and e["source"] == "t1" and e["target"] == "s1"
        for e in body["edges"]
    )
    assert any(e["type"] == "FROM_EPISODE" and e["target"] == "ep1" for e in body["edges"])
    assert any(e["type"] == "RELATED_TO" and e["target"] == "pod" for e in body["edges"])
    d1 = client.get("/topics/t1/graph", params={"depth": 1}).json()
    assert not any(n["type"] == "PODCAST" for n in d1["nodes"])


def test_topic_graph_404(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert TestClient(api_main.app).get("/topics/missing/graph").status_code == 404


def test_topic_graph_represents_a_second_podcast_even_when_its_score_is_lower(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO podcasts (id, title) VALUES ('pod2','Second show')"))
        conn.execute(text("INSERT INTO episodes (id, podcast_id, guid, title) VALUES ('ep2','pod2','g2','Another source')"))
        samples = [{"id": f"high{i}", "episode": "ep1", "score": 0.9} for i in range(55)]
        samples.append({"id": "other", "episode": "ep2", "score": 0.6})
        conn.execute(text(
            "INSERT INTO segments (id, episode_id, start_ms, end_ms, text) "
            "VALUES (:id,:episode,65000,70000,'A readable source excerpt')"
        ), samples)
        conn.execute(text(
            "INSERT INTO segment_topics (segment_id, topic_id, score, release_id) VALUES (:id,'t1',:score,'rel1')"
        ), samples)
    engine.dispose()
    client = TestClient(api_main.app)
    nodes = {node["id"]: node for node in client.get("/topics/t1/graph").json()["nodes"]}
    assert "pod2" in nodes
    assert nodes["other"]["start_ms"] == 65000
    assert nodes["other"]["jump_url"] == "/episode/ep2?t=65"
    assert client.get("/topics").json()["items"][0]["podcast_count"] == 2


def test_topic_graph_prefers_a_topic_mention_with_its_surrounding_original_text(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(text("UPDATE topics SET name='电影评论' WHERE id='t1'"))
        conn.execute(text(
            "INSERT INTO segments (id, episode_id, start_ms, end_ms, text) VALUES "
            "('small-talk1','ep1',2000,6000,'我也这么认为。'), "
            "('small-talk2','ep1',6000,10000,'然后事情就这样。'), "
            "('mention','ep1',25000,26000,'说到电影评论。'), "
            "('continuation','ep1',26000,31000,'可以先把视听语言和故事节奏分开讨论。')"
        ))
        conn.execute(text(
            "INSERT INTO segment_topics (segment_id, topic_id, score, release_id) VALUES "
            "('small-talk1','t1',0.98,'rel1'), ('small-talk2','t1',0.97,'rel1'), ('mention','t1',0.6,'rel1')"
        ))
    engine.dispose()
    body = TestClient(api_main.app).get("/topics/t1/graph").json()
    excerpt = next(node for node in body["nodes"] if node["type"] == "SEGMENT")
    assert excerpt["id"] == "mention"
    assert "可以先把视听语言和故事节奏分开讨论。" in excerpt["label"]
    assert excerpt["jump_url"] == "/episode/ep1?t=25"

def test_topic_trend(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    _add_topic_with_claim(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE episodes SET published_at='2022-03-18 12:00:00' WHERE id='ep1'")
        )
    engine.dispose()
    client = TestClient(api_main.app)
    body = client.get("/topics/t1/trend", params={"range": "month"}).json()
    assert body["topic_id"] == "t1" and body["range"] == "month"
    assert body["points"] == [{"bucket": "2022-03", "count": 1, "keywords": []}]
    year = client.get("/topics/t1/trend", params={"range": "year"}).json()
    assert year["points"] == [{"bucket": "2022", "count": 1, "keywords": []}]


def test_topic_trend_404(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    assert TestClient(api_main.app).get("/topics/missing/trend").status_code == 404

def _fake_search_client(hits):
    class _Client:
        def search(self, index, params):
            return {"took": 1, "hits": {"total": {"value": len(hits)}, "hits": hits}}

    return _Client()


def _fake_embedder():
    class _Emb:
        def embed_queries(self, queries):
            return [[0.0, 0.0]]

    return _Emb()


def _hit(segment_id, start_ms, end_ms, text="hello"):
    return {
        "_score": 0.9,
        "_source": {
            "segment_id": segment_id,
            "episode_id": "ep1",
            "podcast_id": "pod",
            "episode_title": "T",
            "podcast_title": "P",
            "text": text,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "audio_url": "u",
            "topic_ids": [],
            "topics": [],
        },
    }


def test_recommendations_home_cold_start(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as conn:
        conn.execute(text("UPDATE episodes SET status='INDEXED' WHERE id='ep1'"))
    engine.dispose()
    body = TestClient(api_main.app).get("/recommendations/home").json()
    assert body["sections"][0]["type"] == "LATEST_EPISODES"
    item = body["sections"][0]["items"][0]
    assert item["episode_id"] == "ep1" and item["item_type"] == "EPISODE"
    assert item["jump_url"] == "/episode/ep1"
    assert item["reason"] == "最新上线"

def test_qa_ask_degrades_with_citations(monkeypatch):
    hits = [_hit("s1", 0, 60000)]
    monkeypatch.setattr(api_main, "_open_search_client", lambda: _fake_search_client(hits))
    monkeypatch.setattr(api_main, "_open_query_embedder", _fake_embedder)
    monkeypatch.setattr(api_main, "_open_llm", lambda: None)
    body = TestClient(api_main.app).post("/qa/ask", json={"question": "what is python"}).json()
    assert body["insufficient_evidence"] is True
    assert body["insufficient_evidence_reason"] == "LOW_CONFIDENCE"
    assert body["answer"] == "" and body["confidence"] == 0.0
    assert body["citations"][0]["segment_id"] == "s1"
    assert body["citations"][0]["jump_url"].startswith("/episode/ep1")


def test_qa_ask_no_citations(monkeypatch):
    monkeypatch.setattr(api_main, "_open_search_client", lambda: _fake_search_client([]))
    monkeypatch.setattr(api_main, "_open_query_embedder", _fake_embedder)
    monkeypatch.setattr(api_main, "_open_llm", lambda: None)
    body = TestClient(api_main.app).post("/qa/ask", json={"question": "x"}).json()
    assert body["insufficient_evidence_reason"] == "NO_CITATIONS" and body["citations"] == []


def test_qa_ask_validation(monkeypatch):
    monkeypatch.setattr(api_main, "_open_search_client", lambda: _fake_search_client([]))
    monkeypatch.setattr(api_main, "_open_query_embedder", _fake_embedder)
    assert TestClient(api_main.app).post("/qa/ask", json={"question": ""}).status_code == 422


def test_qa_ask_with_llm_generates_answer(monkeypatch):
    hits = [_hit("s1", 0, 60000)]

    class _FakeLLM:
        def chat(self, messages, **kwargs):
            return "答案 [1]"

    monkeypatch.setattr(api_main, "_open_search_client", lambda: _fake_search_client(hits))
    monkeypatch.setattr(api_main, "_open_query_embedder", _fake_embedder)
    monkeypatch.setattr(api_main, "_open_llm", lambda: _FakeLLM())
    body = TestClient(api_main.app).post("/qa/ask", json={"question": "what is python"}).json()
    assert body["answer"] == "答案 [1]"
    assert body["insufficient_evidence"] is False
    assert body["insufficient_evidence_reason"] is None
    assert body["confidence"] > 0.5
    assert body["citations"][0]["segment_id"] == "s1"


def test_qa_ask_llm_error_degrades(monkeypatch):
    hits = [_hit("s1", 0, 60000)]

    class _Boom:
        def chat(self, messages, **kwargs):
            raise api_main.LLMError("boom")

    monkeypatch.setattr(api_main, "_open_search_client", lambda: _fake_search_client(hits))
    monkeypatch.setattr(api_main, "_open_query_embedder", _fake_embedder)
    monkeypatch.setattr(api_main, "_open_llm", lambda: _Boom())
    body = TestClient(api_main.app).post("/qa/ask", json={"question": "x"}).json()
    assert body["answer"] == "" and body["insufficient_evidence"] is True
    assert body["insufficient_evidence_reason"] == "LOW_CONFIDENCE"

def test_admin_experiments_search_empty_latest_and_by_id(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPERIMENTS_DIR", str(tmp_path))
    client = TestClient(api_main.app)
    assert client.get("/admin/experiments/search").json() == {}
    (tmp_path / "a.json").write_text(
        '{"experiment_id":"a","query":"q","modes":[]}', encoding="utf-8"
    )
    (tmp_path / "b.json").write_text(
        '{"experiment_id":"b","query":"q2","modes":[]}', encoding="utf-8"
    )
    latest = client.get("/admin/experiments/search").json()
    assert latest["experiment_id"] in ("a", "b")
    by_id = client.get("/admin/experiments/search", params={"experiment_id": "a"}).json()
    assert by_id["experiment_id"] == "a"
    assert client.get("/admin/experiments/search", params={"experiment_id": "missing"}).json() == {}
