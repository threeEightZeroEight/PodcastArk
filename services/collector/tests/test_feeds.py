"""Feed 来源解析测试（OP-013，离线）。"""
import pytest

from services.collector.feeds import (
    ENV_FEEDS,
    ENV_FEEDS_FILE,
    FeedConfigError,
    load_feed_specs,
    parse_feed_file,
    parse_feed_string,
)


def _write(tmp_path, text: str) -> str:
    path = tmp_path / "feeds.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_parse_file_skips_blank_lines_and_comments(tmp_path):
    path = _write(
        tmp_path,
        "# 整行注释\n\npodA|https://x/a.xml\n   \n# 注释2\npodB|http://y/b.xml\n",
    )
    specs = parse_feed_file(path)
    assert [(s.podcast_id, s.rss_url) for s in specs] == [
        ("podA", "https://x/a.xml"),
        ("podB", "http://y/b.xml"),
    ]


def test_empty_file_returns_empty_list(tmp_path):
    assert parse_feed_file(_write(tmp_path, "\n# only comment\n   \n")) == []


def test_missing_file_raises():
    with pytest.raises(FeedConfigError):
        parse_feed_file("/no/such/feeds_file.txt")


@pytest.mark.parametrize(
    "line",
    [
        "nodelimiter",           # 缺分隔符
        "|https://x/a.xml",      # podcast_id 为空
        "podA|",                 # rss_url 为空
        "podA|ftp://x/a.xml",    # 非 http(s)
        "podA|notaurl",          # 无效 URL
    ],
)
def test_invalid_lines_raise(tmp_path, line):
    with pytest.raises(FeedConfigError):
        parse_feed_file(_write(tmp_path, line + "\n"))


def test_parse_feed_string_semicolon_and_newline():
    specs = parse_feed_string(
        "podA|https://x/a.xml; podB|https://y/b.xml\npodC|https://z/c.xml"
    )
    assert [s.podcast_id for s in specs] == ["podA", "podB", "podC"]


def test_load_file_takes_priority_over_string_no_merge(tmp_path):
    path = _write(tmp_path, "podA|https://x/a.xml\n")
    env = {ENV_FEEDS_FILE: path, ENV_FEEDS: "podB|https://y/b.xml"}
    specs = load_feed_specs(env)
    assert [s.podcast_id for s in specs] == ["podA"]  # 只取 FILE，不与 FEEDS 合并


def test_load_from_string_when_no_file():
    specs = load_feed_specs({ENV_FEEDS: "podA|https://x/a.xml"})
    assert [s.podcast_id for s in specs] == ["podA"]


def test_load_empty_when_unconfigured():
    assert load_feed_specs({}) == []