"""只读发现/预览测试（离线：mock + SQLite；不访问真实 API，不写业务库）。"""
import pytest
from sqlalchemy import create_engine, text

from services import cli
from services.api.app.db.base import Base
from services.collector.discovery import (
    build_candidate,
    preview,
    redact_url,
    unknown_preview,
)
from services.collector.podcast_index import PodcastIndexError


# ---- 映射 ----

def test_build_candidate_maps_fields():
    candidate = build_candidate({"id": 1312, "title": "T", "url": "https://f/x"})
    assert (candidate.feed_id, candidate.title, candidate.rss_url) == (1312, "T", "https://f/x")
    assert candidate.missing_fields == ()


@pytest.mark.parametrize(
    "raw,missing",
    [
        ({"title": "T", "url": "https://f/x"}, ("id",)),
        ({"id": "42", "url": "https://f/x"}, ("title",)),
        ({"id": 1, "title": "T"}, ("rss_url",)),
        ({}, ("id", "title", "rss_url")),
    ],
)
def test_build_candidate_marks_missing_fields(raw, missing):
    assert build_candidate(raw).missing_fields == missing


def test_build_candidate_string_id_coerced():
    assert build_candidate({"id": "42", "title": "T", "url": "u"}).feed_id == 42


# ---- URL 脱敏 ----

def test_redact_url_hides_query_but_keeps_host_path():
    assert redact_url("https://f.example/path/feed.xml?token=abc") == "https://f.example/path/feed.xml?<redacted>"
    assert redact_url("https://f.example/feed.xml") == "https://f.example/feed.xml"
    assert redact_url(None) is None


# ---- DB 比对（只读 SELECT）----

def _sqlite_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'disc.db'}")
    Base.metadata.create_all(engine)
    return engine


def test_preview_matches_existing_rss_url(tmp_path):
    engine = _sqlite_session(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO podcasts (id, title, rss_url) VALUES ('p1', 'T', 'https://f/x')"))
    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        rows = preview(session, [build_candidate({"id": 1, "title": "T", "url": "https://f/x"})])
    engine.dispose()
    assert rows[0].exists is True
    assert rows[0].matched_podcast_id == "p1" and rows[0].basis == "rss_url_exact"
    assert rows[0].note == ""


def test_preview_non_match_reports_uncertainty(tmp_path):
    engine = _sqlite_session(tmp_path)
    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        rows = preview(session, [build_candidate({"id": 2, "title": "T2", "url": "https://new/feed"})])
    engine.dispose()
    assert rows[0].exists is False and rows[0].basis == "none"
    assert "无法按 Podcast Index feed id 判重" in rows[0].note  # 明确不确定情况


def test_preview_missing_rss_url_is_not_comparable(tmp_path):
    engine = _sqlite_session(tmp_path)
    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        rows = preview(session, [build_candidate({"id": 3, "title": "T3"})])
    engine.dispose()
    assert rows[0].exists is False and "缺少 rss_url" in rows[0].note


def test_unknown_preview_marks_db_unavailable():
    rows = unknown_preview([build_candidate({"id": 4, "title": "T4", "url": "https://f/4"})])
    assert rows[0].exists is None and rows[0].basis == "db_unavailable"


# ---- CLI 命令（mock 客户端；不访问真实 API）----

class _FakeClient:
    def __init__(self, config):
        self.config = config

    def search_by_term(self, term, *, max_results=None):
        return [{"id": 1, "title": "T", "url": "https://f/x"}]


class _BoomClient:
    def __init__(self, config):
        pass

    def search_by_term(self, term, *, max_results=None):
        raise PodcastIndexError("Podcast Index 返回非 200：500")


def test_cmd_discover_missing_credentials(capsys):
    assert cli.cmd_discover({}, term="x", max_results=1) == cli.EXIT_CONFIG
    assert "discover=FAILED" in capsys.readouterr().out


def test_cmd_discover_api_error(monkeypatch, capsys):
    monkeypatch.setattr(cli, "PodcastIndexClient", _BoomClient)
    rc = cli.cmd_discover(
        {"PODCAST_INDEX_API_KEY": "k", "PODCAST_INDEX_API_SECRET": "s"}, term="x", max_results=1
    )
    assert rc == cli.EXIT_FAILED
    assert "discover=FAILED" in capsys.readouterr().out


def test_cmd_discover_db_unavailable_previews_without_compare(monkeypatch, capsys):
    monkeypatch.setattr(cli, "PodcastIndexClient", _FakeClient)
    rc = cli.cmd_discover(
        {"PODCAST_INDEX_API_KEY": "k", "PODCAST_INDEX_API_SECRET": "s"}, term="x", max_results=1
    )
    out = capsys.readouterr().out
    assert rc == cli.EXIT_OK and "exists=None" in out and "discover=OK" in out


def test_cmd_discover_with_db_match(monkeypatch, capsys, tmp_path):
    url = f"sqlite:///{tmp_path / 'cli_disc.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO podcasts (id, title, rss_url) VALUES ('p1', 'T', 'https://f/x')"))
    engine.dispose()

    monkeypatch.setattr(cli, "PodcastIndexClient", _FakeClient)
    rc = cli.cmd_discover(
        {
            "PODCAST_INDEX_API_KEY": "k",
            "PODCAST_INDEX_API_SECRET": "s",
            "DATABASE_URL": url,
        },
        term="x",
        max_results=1,
    )
    out = capsys.readouterr().out
    assert rc == cli.EXIT_OK
    assert "exists=True" in out and "matched_podcast_id=p1" in out


def test_parser_discover_arguments():
    args = cli.build_parser().parse_args(["discover", "--q", "python", "--max", "3"])
    assert args.command == "discover" and args.q == "python" and args.max_results == 3
    args2 = cli.build_parser().parse_args(["discover", "--q", "python"])
    assert args2.max_results == 5  # 默认