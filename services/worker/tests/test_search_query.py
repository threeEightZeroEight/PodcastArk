"""检索查询构造与响应解析测试（纯离线）。"""
from services.worker.search_query import (
    HYBRID_REASON,
    KEYWORD_REASON,
    SEMANTIC_REASON,
    build_knn_search_params,
    build_segment_search_params,
    group_by_episode,
    jump_url,
    parse_search_response,
    primary_score,
    rrf_fuse,
)


def test_build_params_multi_match_and_paging():
    params = build_segment_search_params("python tips", size=20, page=3)
    must = params["query"]["bool"]["must"]
    assert must[0]["multi_match"]["query"] == "python tips"
    assert "text^3" in must[0]["multi_match"]["fields"]
    assert params["size"] == 20
    assert params["from_"] == 40
    assert params["track_total_hits"] is True
    assert params["sort"] == [{"_score": "desc"}, {"segment_id": "asc"}]
    assert "filter" not in params["query"]["bool"]
    assert params["highlight"]["fields"]["text"]["number_of_fragments"] == 1


def test_build_params_filters():
    params = build_segment_search_params(
        "q",
        size=5,
        page=1,
        podcast_id="pod1",
        topic_ids=["t1", "t2"],
        date_from="2024-01-01",
        date_to="2024-12-31",
    )
    filters = params["query"]["bool"]["filter"]
    assert {"term": {"podcast_id": "pod1"}} in filters
    assert {"terms": {"topic_ids": ["t1", "t2"]}} in filters
    assert {"range": {"published_at": {"gte": "2024-01-01", "lte": "2024-12-31"}}} in filters


def test_jump_url_format():
    assert jump_url("ep1", 0) == "/episode/ep1?t=0"
    assert jump_url("ep1", 5500) == "/episode/ep1?t=5"


def test_parse_search_response_maps_contract_fields():
    response = {
        "took": 7,
        "hits": {
            "total": {"value": 2, "relation": "eq"},
            "hits": [
                {
                    "_id": "s1",
                    "_score": 2.5,
                    "_source": {
                        "segment_id": "s1",
                        "episode_id": "ep1",
                        "podcast_id": "pod1",
                        "episode_title": "Intro",
                        "podcast_title": "Real Python",
                        "text": "welcome to python basics",
                        "start_ms": 5000,
                        "end_ms": 9000,
                        "audio_url": "http://a",
                        "topics": ["Python"],
                        "topic_ids": ["t1"],
                    },
                    "highlight": {"text": ["welcome to <em>python</em> basics"]},
                }
            ],
        },
    }
    parsed = parse_search_response(response)
    assert parsed["total"] == 2
    assert parsed["took_ms"] == 7
    hit = parsed["items"][0]
    assert hit["segment_id"] == "s1"
    assert hit["jump_url"] == "/episode/ep1?t=5"
    assert hit["highlight"] == "welcome to <em>python</em> basics"
    assert hit["topics"] == [{"id": "t1", "name": "Python"}]
    assert hit["scores"] == {"bm25": 2.5, "vector": None, "rrf": None}
    assert hit["reason"] == KEYWORD_REASON


def test_parse_search_response_handles_missing_highlight_and_int_total():
    response = {
        "hits": {
            "total": 1,
            "hits": [
                {"_id": "s2", "_score": 1.0, "_source": {"segment_id": "s2", "text": "plain", "start_ms": 0}}
            ],
        }
    }
    parsed = parse_search_response(response)
    assert parsed["total"] == 1
    hit = parsed["items"][0]
    assert hit["highlight"] == "plain"
    assert hit["episode_id"] == ""
    assert hit["jump_url"] == "/episode/?t=0"
    assert hit["topics"] == []


def test_build_knn_params_field_and_filter():
    params = build_knn_search_params([0.1, 0.2], size=5, podcast_id="pod1")
    knn = params["knn"]
    assert knn["field"] == "text_vector"
    assert knn["k"] == 5 and knn["num_candidates"] >= 100
    assert {"term": {"podcast_id": "pod1"}} in knn["filter"]
    assert params["size"] == 5
    assert params["sort"] == [{"_score": "desc"}, {"segment_id": "asc"}]


def test_parse_semantic_scores_vector():
    response = {
        "hits": {
            "total": {"value": 1},
            "hits": [
                {"_id": "s1", "_score": 0.91, "_source": {"segment_id": "s1", "episode_id": "ep1", "text": "t", "start_ms": 0}}
            ],
        }
    }
    parsed = parse_search_response(response, mode="semantic")
    assert parsed["items"][0]["scores"] == {"bm25": None, "vector": 0.91, "rrf": None}
    assert parsed["items"][0]["reason"] == SEMANTIC_REASON


def _item(sid, *, bm25=None, vector=None):
    return {
        "segment_id": sid,
        "scores": {"bm25": bm25, "vector": vector, "rrf": None},
        "reason": "x",
        "highlight": "h",
    }


def test_rrf_fuse_merges_and_ranks():
    kw = [_item("b", bm25=2.0), _item("a", bm25=3.0)]
    sm = [_item("b", vector=0.9), _item("c", vector=0.8)]
    fused = rrf_fuse(kw, sm)
    assert {i["segment_id"] for i in fused} == {"a", "b", "c"}
    assert fused[0]["segment_id"] == "b"  # b 在两路均 rank0，RRF 最高
    b = next(i for i in fused if i["segment_id"] == "b")
    assert b["scores"]["bm25"] == 2.0 and b["scores"]["vector"] == 0.9
    assert b["scores"]["rrf"] > 0 and b["reason"] == HYBRID_REASON


def test_rrf_ties_use_segment_id_instead_of_retriever_insertion_order():
    fused = rrf_fuse([_item("b", bm25=2.0)], [_item("a", vector=0.9)])
    assert [item["segment_id"] for item in fused] == ["a", "b"]

def test_primary_score_prefers_rrf_then_vector_then_bm25():
    assert primary_score({"scores": {"bm25": 3.0}}) == 3.0
    assert primary_score({"scores": {"bm25": 3.0, "vector": 0.5}}) == 0.5
    assert primary_score({"scores": {"bm25": 3.0, "vector": 0.5, "rrf": 0.03}}) == 0.03
    assert primary_score({"scores": {}}) is None


def _hit(sid, eid, score):
    return {
        "segment_id": sid,
        "episode_id": eid,
        "episode_title": f"T-{eid}",
        "podcast_id": "p1",
        "podcast_title": "P1",
        "jump_url": f"/episode/{eid}?t=0",
        "scores": {"bm25": score, "vector": None, "rrf": None},
        "reason": "x",
    }


def test_group_by_episode_keeps_best_and_order():
    items = [_hit("e1_s1", "e1", 3.0), _hit("e1_s2", "e1", 2.0), _hit("e2_s1", "e2", 1.0)]
    groups = group_by_episode(items, max_hits=2)
    assert [g["episode_id"] for g in groups] == ["e1", "e2"]
    assert groups[0]["hit_count"] == 2 and groups[0]["max_score"] == 3.0
    assert groups[0]["best_hit"]["segment_id"] == "e1_s1"
    assert len(groups[0]["hits"]) == 2
    assert groups[0]["episode_title"] == "T-e1"


def test_group_by_episode_limits_hits():
    items = [_hit(f"e1_s{i}", "e1", 5.0 - i) for i in range(5)]
    groups = group_by_episode(items, max_hits=3)
    assert len(groups) == 1 and groups[0]["hit_count"] == 5 and len(groups[0]["hits"]) == 3
