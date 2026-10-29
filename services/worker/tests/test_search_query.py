"""检索查询构造与响应解析测试（纯离线）。"""
from services.worker.search_query import (
    KEYWORD_REASON,
    build_segment_search_params,
    jump_url,
    parse_search_response,
)


def test_build_params_multi_match_and_paging():
    params = build_segment_search_params("python tips", size=20, page=3)
    must = params["query"]["bool"]["must"]
    assert must[0]["multi_match"]["query"] == "python tips"
    assert "text^3" in must[0]["multi_match"]["fields"]
    assert params["size"] == 20
    assert params["from_"] == 40
    assert params["track_total_hits"] is True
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