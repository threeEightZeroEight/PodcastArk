"""标准化测试（合成 fixture + 直接构造条目）。"""
from pathlib import Path

import pytest

from services.collector.models import NormalizedEpisode, SkippedEntry
from services.collector.normalize import (
    derive_episode_id,
    normalize_entry,
    normalize_feed,
    parse_duration_sec,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sample_feed.xml"
PODCAST_ID = "pod-test"


def test_normalize_feed_counts_and_skip():
    result = normalize_feed(FIXTURE.read_bytes(), podcast_id=PODCAST_ID)
    # A、B、C 为有效条目；A 的重复项被去重；D 缺少 enclosure 被跳过
    assert len(result.episodes) == 3
    assert len(result.skipped) == 1
    assert result.skipped[0].reason == "missing_audio_url"
    assert [e.guid for e in result.episodes] == [
        "guid-a",
        "guid-b",
        "https://example.invalid/c",
    ]


def test_normalize_durations():
    result = normalize_feed(FIXTURE.read_bytes(), podcast_id=PODCAST_ID)
    by_guid = {e.guid: e for e in result.episodes}
    assert by_guid["guid-a"].duration_sec == 3600
    assert by_guid["guid-b"].duration_sec == 3600  # 1:00:00
    assert by_guid["https://example.invalid/c"].duration_sec == 330  # 00:05:30


def test_published_is_utc_aware():
    result = normalize_feed(FIXTURE.read_bytes(), podcast_id=PODCAST_ID)
    ep = result.episodes[0]
    assert ep.published_at is not None
    assert ep.published_at.tzinfo is not None
    assert ep.published_at.utcoffset().total_seconds() == 0


def test_license_defaults_are_conservative():
    result = normalize_feed(FIXTURE.read_bytes(), podcast_id=PODCAST_ID)
    for ep in result.episodes:
        assert ep.license_status == "unknown"
        assert ep.allowed_for_processing is False


def test_episode_id_is_deterministic():
    a = derive_episode_id(PODCAST_ID, "guid-a")
    b = derive_episode_id(PODCAST_ID, "guid-a")
    assert a == b
    assert a.startswith("ep_")
    assert len(a) <= 64
    assert derive_episode_id(PODCAST_ID, "guid-a") != derive_episode_id(PODCAST_ID, "guid-b")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("3600", 3600),
        ("1:00:00", 3600),
        ("00:05:30", 330),
        ("05:30", 330),
        ("", None),
        ("abc", None),
        ("1:2:3:4", None),
        (None, None),
    ],
)
def test_parse_duration_sec(raw, expected):
    assert parse_duration_sec(raw) == expected


def test_normalize_entry_missing_enclosure_skipped():
    out = normalize_entry({"title": "No audio"}, PODCAST_ID)
    assert isinstance(out, SkippedEntry)
    assert out.reason == "missing_audio_url"
    assert out.title == "No audio"


def test_normalize_entry_derived_guid_when_no_id_or_link():
    entry = {
        "title": "No guid",
        "enclosures": [{"href": "https://example.invalid/x.mp3"}],
    }
    out = normalize_entry(entry, PODCAST_ID)
    assert isinstance(out, NormalizedEpisode)
    assert out.guid.startswith("derived-")


def test_normalize_entry_guid_precedence():
    entry = {
        "guid": "g1",
        "id": "i1",
        "link": "https://example.invalid/page",
        "title": "T",
        "enclosures": [{"href": "https://example.invalid/y.mp3"}],
    }
    out = normalize_entry(entry, PODCAST_ID)
    assert isinstance(out, NormalizedEpisode)
    assert out.guid == "g1"