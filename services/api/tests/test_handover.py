"""Handover checks operate on files only, without MySQL, ES or an embedding model."""
import hashlib
import json
from pathlib import Path

import pytest

from scripts import check_handover as checker


def _write_manifest(root: Path):
    lines = []
    for name in checker.REQUIRED_FILES:
        digest = hashlib.sha256((root / name).read_bytes()).hexdigest()
        lines.append(f"{digest}  {name}")
    (root / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def handover(tmp_path):
    episode = {"_id": "e1", "_source": {"episode_id": "e1", "podcast_id": "p1", "audio_url": "https://example.test/1.mp3"}}
    segment = {"_id": "s1", "_source": {
        "segment_id": "s1", "episode_id": "e1", "podcast_id": "p1",
        "audio_url": "https://example.test/1.mp3", "text": "A searchable sentence.",
        "start_ms": 1200, "end_ms": 2500, "text_vector": [1.0] + [0.0] * 1023,
    }}
    for kind, document in (("episode", episode), ("segment", segment)):
        (tmp_path / f"{kind}_index.json").write_text(json.dumps(document) + "\n", encoding="utf-8")
        properties = {"text_vector": {"type": "dense_vector", "dims": 1024}, "text": {"analyzer": "ik_max_word"}}
        mapping = {f"{kind}_index_v1": {"mappings": {"properties": properties}}}
        (tmp_path / f"{kind}_index_v1.mapping.json").write_text(json.dumps(mapping), encoding="utf-8")
    schema = "".join(f"CREATE TABLE `{name}` (\n);\n" for name in sorted(checker.REQUIRED_TABLES))
    dump = (
        b"-- MySQL dump 10.13\n-- Server version\t8.0.46\n"
        + schema.encode()
        + b"INSERT INTO `alembic_version` VALUES ('0006_topic_releases');\n"
        + b"INSERT INTO `vector_embeddings` VALUES ('SEGMENT_s1','s1','SEGMENT',1024,'BAAI/bge-m3',_binary '\xff\xbc\\n',NULL);\n"
        + b"-- Dump completed on 2026-11-06 10:00:00\n"
    )
    (tmp_path / "podcastark.sql").write_bytes(dump)
    _write_manifest(tmp_path)
    return tmp_path


def _change_segment(root, change):
    path = root / "segment_index.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document["_source"])
    path.write_text(json.dumps(document) + "\n", encoding="utf-8")
    _write_manifest(root)


def _codes(report):
    return {issue["code"] for issue in report["issues"]}


def test_checks_data_and_binary_sql_without_decoding_blob(handover):
    report = checker.check_handover(handover, require_vectors=True)
    assert report["errors"] == 0
    assert all(item["matches"] for item in report["checksums"])
    assert report["segment_index"]["vector_coverage"] == 1.0
    assert report["segment_index"]["orphan_segments"] == 0
    assert report["sql"]["server_version"] == "8.0.46"
    assert report["sql"]["migration"] == "0006_topic_releases"
    assert report["sql"]["embedding_metadata"] == [
        {"kind": "SEGMENT", "dim": 1024, "model": "BAAI/bge-m3", "records_matched": 1}
    ]
    assert "single_podcast" in _codes(report)


def test_bad_checksum_fails_even_when_json_still_valid(handover):
    with (handover / "segment_index.json").open("ab") as target:
        target.write(b"\n")
    report = checker.check_handover(handover)
    assert report["errors"] == 1
    assert "checksum_mismatch" in _codes(report)


@pytest.mark.parametrize("bad_line", [b"{broken}\n", b"\xff\n", b'{"_source": []}\n', b"[" * 1200 + b"]" * 1200 + b"\n"])
def test_invalid_ndjson_fails_without_echoing_data(handover, bad_line):
    with (handover / "segment_index.json").open("ab") as target:
        target.write(bad_line)
    _write_manifest(handover)
    report = checker.check_handover(handover)
    assert report["errors"] == 1
    assert _codes(report) & {"invalid_ndjson", "invalid_source"}
    assert "broken" not in json.dumps(report)


def test_missing_vectors_warns_by_default_and_fails_strict_mode(handover, capsys):
    _change_segment(handover, lambda source: source.pop("text_vector"))
    assert checker.main([str(handover)]) == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["segment_index"]["vectors_missing"] == 1
    assert report["errors"] == 0
    assert "keyword" in captured.err and "rebuild_es_from_active_release.py" in captured.err
    assert checker.main([str(handover), "--require-vectors"]) == 1
    assert json.loads(capsys.readouterr().out)["errors"] == 1


@pytest.mark.parametrize("vector", [[1.0] * 1023, [float("nan")] * 1024, [True] * 1024, [0.0] * 1024, [10**400] * 1024, None])
def test_invalid_vectors_fail(handover, vector):
    _change_segment(handover, lambda source: source.update(text_vector=vector))
    report = checker.check_handover(handover)
    assert report["errors"] == 1
    assert "invalid_vector" in _codes(report)
    assert report["segment_index"]["vectors_valid"] == 0


@pytest.mark.parametrize("change,code", [
    ({"episode_id": "missing"}, "orphan_segment"),
    ({"podcast_id": "other"}, "podcast_mismatch"),
    ({"end_ms": 1}, "invalid_timestamp"),
    ({"start_ms": True}, "invalid_timestamp"),
    ({"text": ""}, "invalid_field"),
    ({"segment_id": "other"}, "id_mismatch"),
])
def test_segment_integrity_errors(handover, change, code):
    _change_segment(handover, lambda source: source.update(change))
    report = checker.check_handover(handover)
    assert report["errors"] == 1
    assert code in _codes(report)


def test_duplicate_segments_fail(handover):
    path = handover / "segment_index.json"
    path.write_bytes(path.read_bytes() * 2)
    _write_manifest(handover)
    report = checker.check_handover(handover)
    assert report["segment_index"]["documents"] == 2
    assert report["segment_index"]["unique_ids"] == 1
    assert report["segment_index"]["duplicate_ids"] == 1
    assert "duplicate_id" in _codes(report)


def test_sql_metadata_matches_across_chunks_once(handover, monkeypatch):
    # Smaller chunks force headers, table names and embedding metadata across boundaries.
    monkeypatch.setattr(checker, "SQL_CHUNK_BYTES", 37)
    report = checker.check_handover(handover)
    assert report["errors"] == 0
    assert len(report["sql"]["tables"]) == len(checker.REQUIRED_TABLES)
    assert report["sql"]["embedding_metadata"][0]["records_matched"] == 1


def test_truncated_sql_is_reported(handover):
    path = handover / "podcastark.sql"
    path.write_bytes(path.read_bytes().split(b"-- Dump completed")[0])
    _write_manifest(handover)
    report = checker.check_handover(handover)
    assert "sql_incomplete" in _codes(report)


def test_wrong_sql_model_is_reported(handover):
    path = handover / "podcastark.sql"
    path.write_bytes(path.read_bytes().replace(b"BAAI/bge-m3", b"rule-hash-1024"))
    _write_manifest(handover)
    assert "sql_embedding_model" in _codes(checker.check_handover(handover))


def test_manifest_path_traversal_is_rejected(handover):
    with (handover / "SHA256SUMS.txt").open("a", encoding="utf-8") as target:
        target.write("0" * 64 + "  ../outside.sql\n")
    report = checker.check_handover(handover)
    assert "manifest_path" in _codes(report)
    assert len(report["checksums"]) == 5


def test_missing_directory_returns_json_failure(tmp_path, capsys):
    assert checker.main([str(tmp_path / "missing")]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"
