"""CLI handoff uses real SQLite files; only Elasticsearch is substituted."""
import json

from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError

from scripts import export_episode_bundle, import_episode_bundle
from services.api.app.db.base import Base
from services.api.app.db.session import make_session_factory
from services.api.app.models import Episode
from services.indexer.episode_import import import_bundle
from services.indexer.tests.test_episode_import import _payload
from packages.contracts.episode_bundle import EpisodeBundle, load_bundle
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS, SEGMENT_INDEX_ALIAS, FakeSearchIndexClient,
)


def _database(path):
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    return url


def _indexes():
    es = FakeSearchIndexClient()
    es.create_index(EPISODE_INDEX_ALIAS)
    es.create_index(SEGMENT_INDEX_ALIAS)
    return es


def test_validate_only_needs_no_services_and_returns_short_json(tmp_path, monkeypatch, capsys):
    packet = tmp_path / "episode.json"
    packet.write_text(json.dumps(_payload()), encoding="utf-8")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ES_URL", raising=False)
    monkeypatch.setattr(import_episode_bundle, "session_factory_from_env", lambda _: 1 / 0)
    assert import_episode_bundle.main([str(packet), "--validate-only"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "ok": True, "mode": "validate-only", "episode_id": "ep_new",
        "segments": 2, "embedding_model": "BAAI/bge-m3",
    }


def test_export_import_cli_roundtrip_and_replay(tmp_path, monkeypatch, capsys):
    upstream_url = _database(tmp_path / "upstream.db")
    upstream = create_engine(upstream_url)
    import_bundle(EpisodeBundle.model_validate(_payload()), make_session_factory(upstream), _indexes())
    upstream.dispose()
    packet = tmp_path / "incoming" / "episode.json"
    assert export_episode_bundle.main([
        "ep_new", "--output", str(packet), "--database-url", upstream_url,
    ]) == 0
    capsys.readouterr()
    assert load_bundle(packet).segments[0].start_ms == 31000

    downstream_url = _database(tmp_path / "downstream.db")
    es = _indexes()
    monkeypatch.setattr(import_episode_bundle, "ElasticsearchIndexClient", lambda _: es)
    arguments = [str(packet), "--database-url", downstream_url, "--es-url", "http://es.example"]
    assert import_episode_bundle.main(arguments + ["--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["indexed"] is False
    assert not es.documents(SEGMENT_INDEX_ALIAS)
    downstream = create_engine(downstream_url)
    with make_session_factory(downstream)() as db:
        assert db.scalar(select(Episode.id)) is None

    assert import_episode_bundle.main(arguments) == 0
    assert json.loads(capsys.readouterr().out)["created"] is True
    assert import_episode_bundle.main(arguments) == 0
    assert json.loads(capsys.readouterr().out)["created"] is False
    assert len(es.documents(SEGMENT_INDEX_ALIAS)) == 2
    with make_session_factory(downstream)() as db:
        assert list(db.scalars(select(Episode.id))) == ["ep_new"]
    downstream.dispose()


def test_cli_database_error_omits_sql_parameters_and_credentials(tmp_path, monkeypatch, capsys):
    packet = tmp_path / "episode.json"
    packet.write_text(json.dumps(_payload()), encoding="utf-8")

    def fail(_env):
        raise OperationalError("secret SQL", {"password": "hidden-password"}, Exception("private host"))

    monkeypatch.setattr(import_episode_bundle, "session_factory_from_env", fail)
    assert import_episode_bundle.main([
        str(packet), "--database-url", "mysql://hidden-password@host/db", "--es-url", "http://es",
    ]) == 1
    output = capsys.readouterr().out
    assert json.loads(output)["code"] == "database_error"
    assert "hidden-password" not in output and "secret SQL" not in output and "private host" not in output


def test_cli_rejects_invalid_bundle_before_connecting(tmp_path, monkeypatch, capsys):
    packet = tmp_path / "episode.json"
    payload = _payload()
    payload["segments"][0]["vector"] = [0.123456789] * 5
    packet.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(import_episode_bundle, "session_factory_from_env", lambda _: 1 / 0)
    assert import_episode_bundle.main([str(packet), "--validate-only"]) == 1
    output = capsys.readouterr().out
    assert json.loads(output)["code"] == "invalid_bundle_or_config"
    assert "0.123456789" not in output


def test_invalid_es_url_does_not_expose_credentials(tmp_path, capsys):
    packet = tmp_path / "episode.json"
    packet.write_text(json.dumps(_payload()), encoding="utf-8")
    database_url = _database(tmp_path / "destination.db")
    assert import_episode_bundle.main([
        str(packet), "--database-url", database_url,
        "--es-url", "http://user:hidden-password@host:notaport",
    ]) == 1
    output = capsys.readouterr().out
    assert json.loads(output)["code"] == "invalid_bundle_or_config"
    assert "hidden-password" not in output and "user:" not in output
