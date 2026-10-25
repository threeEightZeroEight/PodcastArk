"""去重测试（含跨批次幂等）。"""
from services.collector.dedupe import dedupe_by_guid, dedupe_by_guid_across
from services.collector.models import NormalizedEpisode


def _ep(guid: str, title: str = "t") -> NormalizedEpisode:
    return NormalizedEpisode(
        episode_id=f"ep_{guid}",
        podcast_id="p",
        guid=guid,
        title=title,
        audio_url="https://example.invalid/a.mp3",
        published_at=None,
        duration_sec=None,
    )


def test_dedupe_keeps_first_occurrence():
    episodes = [_ep("g1", "first"), _ep("g2"), _ep("g1", "second")]
    out = dedupe_by_guid(episodes)
    assert [e.guid for e in out] == ["g1", "g2"]
    assert out[0].title == "first"


def test_dedupe_across_is_idempotent():
    seen: set[str] = set()
    first = dedupe_by_guid_across(seen, [_ep("g1"), _ep("g2")])
    second = dedupe_by_guid_across(seen, [_ep("g1"), _ep("g3")])
    assert [e.guid for e in first] == ["g1", "g2"]
    assert [e.guid for e in second] == ["g3"]
    assert seen == {"g1", "g2", "g3"}