"""Proposition-relative opinions require verbatim evidence and two sources."""
import json
import os

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.api.app import main as api_main
from services.api.app.opinion_compare import is_verbatim_evidence
from services.api.tests.test_api_min import _prepare
from packages.contracts.models import OpinionResponse


PROPOSITION = "AI will replace software engineers"
SUPPORT_TEXT = "I think AI will replace engineers in routine work."
OPPOSE_TEXT = "I disagree: AI cannot replace engineers in system design."


class _Embedder:
    def embed_queries(self, texts):
        return [[0.1] * 1024 for _ in texts]


class _Index:
    def __init__(self):
        self.params = None

    def search(self, index, params):
        self.params = params
        assert index == "segment_index"
        return {
            "took": 3,
            "hits": {"total": {"value": 2}, "hits": [
                {"_id": sid, "_score": score,
                 "_source": {"segment_id": sid, "episode_id": ep, "text": content}}
                for sid, ep, score, content in [
                    ("s1", "ep1", 0.9, SUPPORT_TEXT),
                    ("s2", "ep2", 0.8, OPPOSE_TEXT),
                ]
            ]},
        }


class _Classifier:
    def __init__(self, *, invalid_quote=False):
        self.calls = []
        self.invalid_quote = invalid_quote

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        quote = "This quote was never in the audio." if self.invalid_quote else OPPOSE_TEXT
        return json.dumps({"assessments": [
            {"claim_id": "c1", "stance": "SUPPORT", "quote": SUPPORT_TEXT},
            {"claim_id": "c2", "stance": "OPPOSE", "quote": quote},
        ]})


def _seed(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as db:
        db.execute(text("INSERT INTO topics (id, name, release_id) VALUES ('t1','AI','rel1')"))
        db.execute(text("UPDATE segments SET text=:txt WHERE id='s1'"), {"txt": SUPPORT_TEXT})
        db.execute(text(
            "INSERT INTO podcasts (id, title, rss_url, allowed_for_processing) "
            "VALUES ('pod2', 'P2', 'u2', 1)"
        ))
        db.execute(text(
            "INSERT INTO episodes (id, podcast_id, guid, title, status) "
            "VALUES ('ep2', 'pod2', 'g2', 'T2', 'INDEXED')"
        ))
        db.execute(text(
            "INSERT INTO segments (id, episode_id, start_ms, end_ms, text) "
            "VALUES ('s2','ep2',65000,95000,:txt)"
        ), {"txt": OPPOSE_TEXT})
        db.execute(text(
            "INSERT INTO segment_topics (segment_id, topic_id, score, release_id) "
            "VALUES ('s2','t1',0.8,'rel1')"
        ))
        db.execute(text(
            "INSERT INTO claims (id, segment_id, stance, claim_text, evidence_text, confidence) "
            "VALUES ('c1','s1','SUPPORT',:s,:s,0.9)"
        ), {"s": SUPPORT_TEXT})
        # Legacy heuristic incorrectly called 'disagree' SUPPORT. Ignore it.
        db.execute(text(
            "INSERT INTO claims (id, segment_id, stance, claim_text, evidence_text, confidence) "
            "VALUES ('c2','s2','SUPPORT',:s,:s,0.9)"
        ), {"s": OPPOSE_TEXT})
    engine.dispose()
    index = _Index()
    monkeypatch.setattr(api_main, "_open_query_embedder", lambda: _Embedder())
    monkeypatch.setattr(api_main, "_open_search_client", lambda: index)
    return TestClient(api_main.app), index


def _request(client):
    return client.get("/topics/t1/opinions", params={"proposition": PROPOSITION})


def test_relative_stance_ignores_legacy_rules_and_checks_podcast_sources(tmp_path, monkeypatch):
    client, backend = _seed(tmp_path, monkeypatch)
    llm = _Classifier()
    monkeypatch.setattr(api_main, "_open_llm", lambda: llm)
    resp = _request(client)
    assert resp.status_code == 200
    body = resp.json()
    OpinionResponse.model_validate(body)
    assert body["proposition"] == PROPOSITION
    assert body["insufficient_evidence"] is False
    assert {group["stance"] for group in body["stances"]} == {"SUPPORT", "OPPOSE"}
    assert len(body["candidate_evidence"]) == 2
    assert {c["podcast_id"] for c in body["candidate_evidence"]} == {"pod", "pod2"}
    assert backend.params["knn"]["filter"] == [{"terms": {"topic_ids": ["t1"]}}]
    opposing = next(g for g in body["stances"] if g["stance"] == "OPPOSE")
    assert opposing["claims"][0]["evidence_text"] == OPPOSE_TEXT
    assert opposing["claims"][0]["jump_url"] == "/episode/ep2?t=65"
    assert PROPOSITION in llm.calls[0][1]["content"]


def test_without_llm_has_evidence_but_no_invented_stances(tmp_path, monkeypatch):
    client, _backend = _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(api_main, "_open_llm", lambda: None)
    body = _request(client).json()
    assert body["insufficient_evidence"] is True
    assert body["stances"] == []
    assert len(body["candidate_evidence"]) == 2
    assert "分类器" in body["insufficient_evidence_detail"]


def test_model_hallucinated_quote_is_rejected(tmp_path, monkeypatch):
    client, _backend = _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(api_main, "_open_llm", lambda: _Classifier(invalid_quote=True))
    body = _request(client).json()
    assert body["insufficient_evidence"] is True
    assert {group["stance"] for group in body["stances"]} == {"SUPPORT"}
    assert len(body["candidate_evidence"]) == 2


def test_two_episodes_same_podcast_not_cross_podcast(tmp_path, monkeypatch):
    client, _backend = _seed(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as db:
        db.execute(text("UPDATE episodes SET podcast_id='pod' WHERE id='ep2'"))
    engine.dispose()
    monkeypatch.setattr(api_main, "_open_llm", lambda: _Classifier())
    body = _request(client).json()
    assert body["insufficient_evidence"] is True
    assert "不同播客" in body["insufficient_evidence_detail"]


def test_quote_must_appear_in_original_segment(tmp_path, monkeypatch):
    client, _backend = _seed(tmp_path, monkeypatch)
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as db:
        db.execute(
            text("UPDATE claims SET evidence_text='This was not said in the audio.' WHERE id='c2'")
        )
    engine.dispose()
    monkeypatch.setattr(api_main, "_open_llm", lambda: _Classifier())
    body = _request(client).json()
    assert body["insufficient_evidence"] is True
    assert [c["claim_id"] for c in body["candidate_evidence"]] == ["c1"]


def test_missing_or_too_short_proposition_is_not_cross_comparison(tmp_path, monkeypatch):
    client, _backend = _seed(tmp_path, monkeypatch)
    assert client.get(
        "/topics/t1/opinions", params={"proposition": "AI"}
    ).status_code == 422
    missing = client.get("/topics/missing/opinions",
                         params={"proposition": PROPOSITION})
    assert missing.status_code == 404


def test_exact_verbatim_required_not_just_similar_sentiment():
    assert is_verbatim_evidence("I disagree with this idea.", "Well, I disagree with this idea.")
    assert not is_verbatim_evidence(
        "I completely agree with this idea.",
        "Well, I disagree with this idea.",
    )
