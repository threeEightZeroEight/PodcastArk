"""Single-episode exports preserve persisted float32 data and never write SQL."""
from datetime import datetime, timezone
import struct

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from packages.contracts.episode_bundle import EpisodeBundle
from services.api.app import models as _models
from services.api.app.db.base import Base
from services.api.app.models.embedding import EmbeddingKind, VectorEmbedding
from services.api.app.models.episode import Episode, EpisodeStatus
from services.api.app.models.podcast import Podcast
from services.api.app.models.segment import Segment
from services.indexer.episode_export import export_bundle


@pytest.fixture
def database():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine)
    with sf.begin() as session:
        session.add(Podcast(
            id="pod", title="示例播客", rss_url="https://example.org/rss",
            author="Host", language="zh", license_status="PERMITTED",
            allowed_for_processing=True,
        ))
        session.add(Episode(
            id="ep", podcast_id="pod", guid="guid-ep", title="示例单集",
            audio_url="https://example.org/ep.mp3", summary="现有摘要",
            published_at=datetime(2026, 11, 6, 12, 30),
            status=EpisodeStatus.ANALYZING,
        ))
        # Insertion and ID order deliberately differ from playback order.
        for identifier, start in [("ep_seg0", 2000), ("ep_seg1", 0)]:
            session.add(Segment(
                id=identifier, episode_id="ep", start_ms=start,
                end_ms=start + 1500, text=f"真实原文 {identifier}",
                language="zh", asr_confidence=0.8,
            ))
            session.add(VectorEmbedding(
                id=f"SEGMENT_{identifier}", ref_id=identifier,
                kind=EmbeddingKind.SEGMENT, model="BAAI/bge-m3", dim=1024,
                embedding=struct.pack("<1024f", 0.123456789, *([0.0] * 1023)),
            ))
    yield sf, engine
    engine.dispose()


def test_export_roundtrip_preserves_float32_order_utc_and_database(database):
    sf, engine = database
    statements = []
    event.listen(engine, "before_cursor_execute", lambda _c, _u, sql, *_a: statements.append(sql))

    bundle = export_bundle(sf, "ep")
    restored = EpisodeBundle.model_validate_json(bundle.model_dump_json())

    assert restored == bundle
    assert bundle.episode.published_at == datetime(2026, 11, 6, 12, 30, tzinfo=timezone.utc)
    assert [row.id for row in bundle.segments] == ["ep_seg1", "ep_seg0"]
    assert bundle.segments[0].vector[0] == struct.unpack("<f", struct.pack("<f", 0.123456789))[0]
    assert bundle.podcast.author == "Host"
    assert bundle.episode.summary == "现有摘要"
    assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
    with sf() as session:
        assert session.get(Episode, "ep").status == EpisodeStatus.ANALYZING


def test_export_rejects_missing_episode_and_vector(database):
    sf, _engine = database
    with pytest.raises(ValueError, match="单集不存在"):
        export_bundle(sf, "missing")
    with sf.begin() as session:
        session.delete(session.get(VectorEmbedding, "SEGMENT_ep_seg0"))
    with pytest.raises(ValueError, match="缺少 SEGMENT 向量"):
        export_bundle(sf, "ep")


@pytest.mark.parametrize("field,value", [
    ("model", "rule-hash"),
    ("dim", 512),
    ("embedding", b"short"),
    ("embedding", struct.pack("<1024f", float("nan"), *([0.0] * 1023))),
])
def test_export_rejects_invalid_existing_vectors(database, field, value):
    sf, _engine = database
    with sf.begin() as session:
        setattr(session.get(VectorEmbedding, "SEGMENT_ep_seg0"), field, value)
    with pytest.raises(ValueError):
        export_bundle(sf, "ep")


def test_cli_writes_bundle_once_without_exposing_database_url(database, tmp_path, monkeypatch, capsys):
    from scripts import export_episode_bundle as cli

    sf, engine = database
    monkeypatch.setattr(cli, "session_factory_from_env", lambda _env: (sf, engine))
    destination = tmp_path / "incoming" / "episode.json"
    arguments = ["ep", "--output", str(destination), "--database-url", "mysql://private:secret@db/test"]

    assert cli.main(arguments) == 0
    original = destination.read_text(encoding="utf-8")
    assert EpisodeBundle.model_validate_json(original).episode.id == "ep"
    assert cli.main(arguments) == 2
    assert destination.read_text(encoding="utf-8") == original
    output = capsys.readouterr()
    assert "secret" not in output.out + output.err
    assert "0.123456" not in output.out + output.err
