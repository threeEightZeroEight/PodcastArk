"""Single-episode handoffs reject unsafe or ambiguous input before import."""
import copy
import json
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from packages.contracts.episode_bundle import (
    EpisodeBundle,
    FLOAT32_MAX,
    MAX_BUNDLE_BYTES,
    MAX_DURATION_SEC,
    load_bundle,
)


@pytest.fixture
def payload():
    return {
        "schema_version": 1, "embedding_model": "BAAI/bge-m3", "embedding_dim": 1024,
        "podcast": {"id": "pod", "title": "播客来源", "rss_url": "https://example.org/rss"},
        "episode": {
            "id": "ep", "podcast_id": "pod", "guid": "guid", "title": "跨播客交接",
            "audio_url": "https://example.org/episode.mp3",
            "published_at": "2026-11-07T08:00:00+08:00",
        },
        "segments": [{
            "id": "seg", "start_ms": 0, "end_ms": 1000,
            "text": "  这是原文。\nDo not trim it.\n", "vector": [1.0] + [0.0] * 1023,
        }],
    }


def test_unicode_bom_roundtrip_preserves_text_and_normalizes_utc(tmp_path, payload):
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8-sig")
    bundle = load_bundle(path)
    assert bundle.segments[0].text == payload["segments"][0]["text"]
    assert bundle.episode.published_at.utcoffset() == timedelta(0)
    exported = bundle.model_dump(mode="json")
    assert exported["episode"]["published_at"] == "2026-11-07T00:00:00Z"
    assert exported["podcast"]["license_status"] == "unknown"
    assert exported["podcast"]["allowed_for_processing"] is False
    assert EpisodeBundle.model_validate(exported) == bundle


def test_checked_in_schema_matches_model_and_forbids_extra_fields():
    path = Path(__file__).resolve().parents[3] / "packages/contracts/episode_bundle.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    assert schema == EpisodeBundle.model_json_schema()
    assert schema["additionalProperties"] is False
    assert {"schema_version", "embedding_model", "embedding_dim"} <= set(schema["required"])
    assert all(definition["additionalProperties"] is False for definition in schema["$defs"].values())
    vector = schema["$defs"]["SegmentBundle"]["properties"]["vector"]
    assert vector["minItems"] == vector["maxItems"] == 1024


@pytest.mark.parametrize("field,value", [
    ("schema_version", 2), ("schema_version", True), ("schema_version", 1.0),
    ("embedding_model", "other-model"), ("embedding_dim", 768), ("embedding_dim", 1024.0),
])
def test_rejects_incompatible_bundle_versions_and_embeddings(payload, field, value):
    payload[field] = value
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


@pytest.mark.parametrize("field", ["schema_version", "embedding_model", "embedding_dim"])
def test_embedding_and_schema_metadata_must_be_explicit(payload, field):
    del payload[field]
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


@pytest.mark.parametrize("location", ["bundle", "podcast", "episode", "segment"])
def test_rejects_unknown_fields_at_every_level(payload, location):
    target = payload if location == "bundle" else (
        payload["segments"][0] if location == "segment" else payload[location]
    )
    target["unexpected"] = True
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


@pytest.mark.parametrize("value", ["/escape", "bad?query", "bad#fragment", "bad id", "中文", "_prefix", "id\n"])
@pytest.mark.parametrize("location", ["podcast", "episode", "segment"])
def test_rejects_identifiers_unsafe_for_playback_links(payload, location, value):
    if location == "podcast":
        payload["podcast"]["id"] = payload["episode"]["podcast_id"] = value
    elif location == "episode":
        payload["episode"]["id"] = value
    else:
        payload["segments"][0]["id"] = value
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


@pytest.mark.parametrize("field,value", [
    ("start_ms", True), ("start_ms", -1), ("end_ms", 1.0), ("end_ms", 0),
    ("start_ms", 1000), ("end_ms", 2_147_483_648), ("text", " \n\t"),
    ("id", "x" * 65), ("asr_confidence", True), ("asr_confidence", float("nan")),
])
def test_rejects_invalid_segment_fields(payload, field, value):
    payload["segments"][0][field] = value
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


@pytest.mark.parametrize("value", [True, "0.5", float("nan"), float("inf"), -float("inf"), 3.5e38])
def test_rejects_non_numeric_nonfinite_or_overflowing_vector_values(payload, value):
    payload["segments"][0]["vector"][0] = value
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


@pytest.mark.parametrize("vector", [[1.0] * 1023, [1.0] * 1025, [0.0] * 1024, [1e-50] * 1024])
def test_rejects_wrong_dimension_and_vectors_zero_after_float32_storage(payload, vector):
    payload["segments"][0]["vector"] = vector
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


def test_accepts_finite_float32_limits_and_partially_zero_vectors(payload):
    payload["segments"][0]["vector"][:2] = [FLOAT32_MAX, -FLOAT32_MAX]
    bundle = EpisodeBundle.model_validate(payload)
    assert bundle.segments[0].vector[:2] == [FLOAT32_MAX, -FLOAT32_MAX]
    assert bundle.segments[0].vector[2] == 0.0


@pytest.mark.parametrize("case", ["wrong_podcast", "empty_segments", "duplicate_id", "unordered"])
def test_rejects_inconsistent_sources_or_segment_collections(payload, case):
    if case == "wrong_podcast":
        payload["episode"]["podcast_id"] = "another-podcast"
    elif case == "empty_segments":
        payload["segments"] = []
    else:
        second = copy.deepcopy(payload["segments"][0])
        if case == "unordered":
            second["id"] = "second"
            payload["segments"][0]["start_ms"] = 500
        payload["segments"].append(second)
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


def test_equal_start_times_are_allowed_when_ids_differ(payload):
    payload["segments"].append(dict(copy.deepcopy(payload["segments"][0]), id="second"))
    assert len(EpisodeBundle.model_validate(payload).segments) == 2


@pytest.mark.parametrize("section,field,value", [
    ("podcast", "rss_url", "file:///local/rss"),
    ("episode", "audio_url", "https:example.org/episode.mp3"),
    ("podcast", "rss_url", "https://example.org/a b"),
    ("podcast", "allowed_for_processing", 1),
    ("episode", "duration_sec", True), ("episode", "duration_sec", 0),
    ("episode", "duration_sec", MAX_DURATION_SEC + 1),
    ("episode", "published_at", "2026-11-07T00:00:00"),
    ("episode", "published_at", 123456789),
    ("episode", "published_at", "0001-01-01T00:00:00+14:00"),
])
def test_rejects_invalid_source_metadata(payload, section, field, value):
    payload[section][field] = value
    with pytest.raises(ValidationError):
        EpisodeBundle.model_validate(payload)


def test_duration_fits_the_search_index_millisecond_integer(payload):
    payload["episode"]["duration_sec"] = MAX_DURATION_SEC
    bundle = EpisodeBundle.model_validate(payload)
    assert bundle.episode.duration_sec * 1000 <= 2_147_483_647


@pytest.mark.parametrize("contents", [
    b'{"podcast":{},"podcast":{}}', b'{"podcast":{"id":"a","id":"b"}}',
    b'{"vector":[NaN]}', b'{"vector":[Infinity]}', b'{', b'\xff',
])
def test_loader_rejects_duplicate_keys_nonfinite_constants_and_invalid_json(tmp_path, contents):
    path = tmp_path / "invalid.json"
    path.write_bytes(contents)
    with pytest.raises(ValueError):
        load_bundle(path)


def test_loader_enforces_file_size_before_json_parsing(tmp_path):
    path = tmp_path / "oversized.json"
    with path.open("wb") as source:
        source.truncate(MAX_BUNDLE_BYTES + 1)
    with pytest.raises(ValueError, match="64 MiB"):
        load_bundle(path)


def test_validation_errors_do_not_print_vector_data(tmp_path, payload):
    secret = "DO_NOT_PRINT_VECTOR_INPUT"
    payload["segments"][0]["vector"][0] = secret
    with pytest.raises(ValidationError) as direct:
        EpisodeBundle.model_validate(payload)
    assert secret not in str(direct.value)
    path = tmp_path / "invalid-vector.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError) as loaded:
        load_bundle(path)
    message = str(loaded.value)
    assert "segments.0.vector.0" in message
    assert secret not in message and len(message) < 1000
