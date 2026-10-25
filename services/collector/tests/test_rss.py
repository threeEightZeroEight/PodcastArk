"""RSS 解析测试（使用合成 fixture）。"""
from pathlib import Path

from services.collector.rss import feed_title, iter_entries, parse_feed

FIXTURE = Path(__file__).parent / "fixtures" / "sample_feed.xml"


def test_parse_feed_returns_entries():
    parsed = parse_feed(FIXTURE.read_bytes())
    entries = iter_entries(parsed)
    assert len(entries) == 5


def test_feed_title():
    parsed = parse_feed(FIXTURE.read_bytes())
    assert feed_title(parsed) == "Synthetic Test Feed"


def test_iter_entries_on_empty_feed():
    parsed = parse_feed("not a feed")
    assert iter_entries(parsed) == []