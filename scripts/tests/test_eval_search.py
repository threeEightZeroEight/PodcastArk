"""Fair comparison and full-ID retrieval evaluation regressions."""
import json
import math

import pytest

from scripts import eval_search
from scripts import run_search_experiment


EPISODE = "ep_one"
OTHER = "ep_other"
SPEC = {
    "id": "topic-q", "query": "what is python?",
    "mode": "keyword", "relevant": ["seg2"],
}


def test_full_segment_ids_do_not_match_other_episode_suffix():
    def get(_path, **kwargs):
        return {
            "mode": kwargs["mode"],
            "items": [{"segment_id": f"{OTHER}_seg2"}],
            "took_ms": 2,
        }

    result = eval_search._evaluate(get, SPEC, 5, episode_id=EPISODE)
    assert result["ranked"] == [f"{OTHER}_seg2"]
    assert result["relevant"] == [f"{EPISODE}_seg2"]
    assert result["recall"] == 0.0
    assert result["rr"] == 0.0
    assert result["ndcg"] == 0.0


def test_latency_includes_request_processing_instead_of_only_es_time(monkeypatch):
    ticks = iter([100.0, 100.125])
    monkeypatch.setattr(eval_search, 'perf_counter', lambda: next(ticks))
    result = eval_search._evaluate(lambda *a, **k: {'mode': 'keyword', 'items': [], 'took_ms': 2},
                                   SPEC, 10, episode_id=EPISODE)
    assert result['took_ms'] == 125
    assert result['es_took_ms'] == 2


def test_three_modes_use_exact_same_query_labels_and_k():
    calls = []

    def get(path, **kwargs):
        calls.append((path, kwargs.copy()))
        mode = kwargs["mode"]
        ranked = (
            [f"{OTHER}_seg2", f"{EPISODE}_seg3", f"{EPISODE}_seg2"]
            if mode == "keyword" else [f"{EPISODE}_seg2"]
        )
        return {
            "mode": mode,
            "items": [{"segment_id": sid} for sid in ranked],
            "took_ms": 6,
            "total": len(ranked),
        }

    results = eval_search._evaluate_all_modes(
        get, {"_meta": {"episode_id": EPISODE}, "queries": [SPEC]}, 3
    )
    assert [r["mode"] for r in results] == list(eval_search.SEARCH_MODES)
    assert {r["query"] for r in results} == {SPEC["query"]}
    assert {tuple(r["relevant"]) for r in results} == {(f"{EPISODE}_seg2",)}
    assert all(c[1]["top_k"] == 3 for c in calls)
    assert results[0]["rr"] == pytest.approx(1/3)
    assert results[0]["ndcg"] == pytest.approx(1/math.log2(4))
    assert results[1]["ndcg"] == results[2]["ndcg"] == 1.0
    summary = eval_search._summarize(results)
    assert all(s["n"] == 1 and s["failed"] == 0 for s in summary.values())
    assert summary["keyword"]["ndcg@k"] == 0.5


def test_no_positive_labels_excluded_but_still_all_modes_evaluated():
    data = {
        "_meta": {"episode_id": EPISODE},
        "queries": [{"id": "negative", "query": "unrelated", "relevant": []}],
    }
    def get(_path, **kwargs):
        return {"mode": kwargs["mode"], "items": [], "took_ms": 1}
    rows = eval_search._evaluate_all_modes(get, data, 10)
    assert len(rows) == 3
    assert all(row["ndcg"] is None and row["recall"] is None for row in rows)
    assert all(item["n"] == 0 for item in eval_search._summarize(rows).values())


def test_bad_http_payload_is_not_reported_as_zero_quality():
    def get(_path, **_kwargs):
        return {"detail": "embedding provider unavailable"}
    data = {"_meta": {"episode_id": EPISODE}, "queries": [SPEC]}
    rows = eval_search._evaluate_all_modes(get, data, 10)
    assert all("error" in row for row in rows)
    assert all(item["failed"] == 1 and item["n"] == 0
               for item in eval_search._summarize(rows).values())


def test_legacy_labels_require_explicit_episode():
    with pytest.raises(ValueError, match="episode_id"):
        eval_search._relevant_ids(["seg2"], None)


def test_experiment_refuses_partial_failed_comparisons(monkeypatch, tmp_path):
    data = {"_meta": {"episode_id": EPISODE}, "queries": [SPEC]}
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(
        run_search_experiment.eval_search, "_make_get",
        lambda _url: lambda _path, **_params: {"detail": "unavailable"},
    )
    monkeypatch.setattr(run_search_experiment, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        run_search_experiment.eval_search, "_validate_corpus_labels",
        lambda _get, _data: None,
    )
    assert run_search_experiment.main(["--queries", str(labels), "--top-k", "10"]) == 1
    assert not (tmp_path / "data" / "experiments").exists()


def test_experiment_publishes_real_ndcg(monkeypatch, tmp_path):
    data = {"_meta": {"episode_id": EPISODE}, "queries": [SPEC]}
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(
        run_search_experiment.eval_search, "_make_get",
        lambda _url: lambda _path, **params: {
            "mode": params["mode"],
            "items": [{"segment_id": f"{EPISODE}_seg2"}],
            "took_ms": 3,
        },
    )
    monkeypatch.setattr(run_search_experiment, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        run_search_experiment.eval_search, "_validate_corpus_labels",
        lambda _get, _data: None,
    )
    assert run_search_experiment.main([
        "--queries", str(labels), "--top-k", "10",
        "--experiment-id", "test-fair",
    ]) == 0
    result = json.loads(
        (tmp_path / "data" / "experiments" / "test-fair.json").read_text(encoding="utf-8")
    )
    assert len(result["modes"]) == 3
    assert all(row["ndcg"] == 1.0 for row in result["modes"])
    assert all(row["recall_at_10"] == 1.0 for row in result["modes"])
    assert len(result['results']) == 3
    assert result['query_count'] == 1
    assert len(result['labels_sha256']) == 64
    assert result['latency_measurement'] == 'request_elapsed_including_query_encoding'


def test_dashboard_top_k_cannot_mislabel_recall_at_10():
    with pytest.raises(SystemExit) as exc:
        run_search_experiment.main(["--top-k", "5"])
    assert exc.value.code == 2


def test_preflight_rejects_stale_labels():
    data = {"_meta": {"episode_id": EPISODE}, "queries": [SPEC]}
    def get(_path, **_params):
        return {"segments": [{"segment_id": f"{EPISODE}_seg1"}], "has_next": False}
    with pytest.raises(ValueError, match="absent"):
        eval_search._validate_corpus_labels(get, data)


def test_preflight_reads_all_transcript_pages():
    data = {"_meta": {"episode_id": EPISODE}, "queries": [SPEC]}
    pages = {
        0: {"segments": [{"segment_id": f"{EPISODE}_seg1"}], "has_next": True},
        1: {"segments": [{"segment_id": f"{EPISODE}_seg2"}], "has_next": False},
    }
    def get(path, **params):
        assert path == f"/episodes/{EPISODE}/transcript"
        return pages[params["offset"]]
    eval_search._validate_corpus_labels(get, data)
