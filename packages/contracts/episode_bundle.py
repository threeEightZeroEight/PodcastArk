"""Validated, single-episode handoff between the processing and indexing sides.

The bundle contains already computed BGE-M3 vectors; loading it never downloads
audio or models, performs inference, or changes the database.
"""
from __future__ import annotations

import json
import math
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

MAX_BUNDLE_BYTES = 64 * 1024 * 1024
MAX_TIMESTAMP_MS = 2_147_483_647
MAX_DURATION_SEC = MAX_TIMESTAMP_MS // 1000
FLOAT32_MAX = struct.unpack("<f", bytes.fromhex("ffff7f7f"))[0]
_HTTP_URL = TypeAdapter(AnyHttpUrl)


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("must contain non-whitespace text")
    return value


def _http_url(value: str) -> str:
    if (
        not value.lower().startswith(("http://", "https://"))
        or value != value.strip()
        or any(character.isspace() for character in value)
    ):
        raise ValueError("must be an HTTP or HTTPS URL without whitespace")
    try:
        _HTTP_URL.validate_python(value)
    except ValidationError:
        raise ValueError("must be a valid HTTP or HTTPS URL") from None
    return value


def _finite_float32(value: float) -> float:
    try:
        stored = struct.unpack("<f", struct.pack("<f", value))[0]
    except (OverflowError, struct.error):
        raise ValueError("must be representable as finite float32") from None
    if not math.isfinite(stored):
        raise ValueError("must be representable as finite float32")
    return value


def _utc_datetime(value: object) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            raise ValueError("must be an ISO datetime with a timezone") from None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("must be an ISO datetime with a timezone")
    try:
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        raise ValueError("datetime must be representable in UTC") from None


Identifier = Annotated[
    str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
]
Float32 = Annotated[
    float,
    Field(allow_inf_nan=False, ge=-FLOAT32_MAX, le=FLOAT32_MAX),
    AfterValidator(_finite_float32),
]
UtcDatetime = Annotated[datetime, BeforeValidator(_utc_datetime)]
HttpUrl512 = Annotated[
    str,
    Field(max_length=512, json_schema_extra={"format": "uri", "pattern": "^[Hh][Tt][Tt][Pp][Ss]?://"}),
    AfterValidator(_http_url),
]
HttpUrl1024 = Annotated[
    str,
    Field(max_length=1024, json_schema_extra={"format": "uri", "pattern": "^[Hh][Tt][Tt][Pp][Ss]?://"}),
    AfterValidator(_http_url),
]


class _BundleModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class PodcastBundle(_BundleModel):
    id: Identifier
    title: Annotated[str, Field(min_length=1, max_length=255), AfterValidator(_nonblank)]
    rss_url: HttpUrl512
    author: str | None = Field(default=None, max_length=255)
    description: str | None = None
    category: str | None = Field(default=None, max_length=128)
    image_url: HttpUrl512 | None = None
    language: str | None = Field(default=None, max_length=16)
    license_status: Annotated[
        str, Field(min_length=1, max_length=32), AfterValidator(_nonblank)
    ] = "unknown"
    allowed_for_processing: bool = False


class EpisodeMetadata(_BundleModel):
    id: Identifier
    podcast_id: Identifier
    guid: Annotated[str, Field(min_length=1, max_length=512), AfterValidator(_nonblank)]
    title: Annotated[str, Field(min_length=1, max_length=512), AfterValidator(_nonblank)]
    audio_url: HttpUrl1024
    description: str | None = None
    summary: str | None = None
    published_at: UtcDatetime | None = None
    duration_sec: int | None = Field(default=None, gt=0, le=MAX_DURATION_SEC)


class SegmentBundle(_BundleModel):
    id: Identifier
    start_ms: int = Field(ge=0, le=MAX_TIMESTAMP_MS)
    end_ms: int = Field(gt=0, le=MAX_TIMESTAMP_MS)
    text: Annotated[str, Field(min_length=1), AfterValidator(_nonblank)]
    vector: list[Float32] = Field(min_length=1024, max_length=1024)
    language: str | None = Field(default=None, max_length=16)
    asr_confidence: Annotated[float, Field(allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def valid_interval_and_vector(self) -> Self:
        if self.start_ms >= self.end_ms:
            raise ValueError("start_ms must be less than end_ms")
        if not any(struct.unpack("<f", struct.pack("<f", value))[0] != 0.0 for value in self.vector):
            raise ValueError("vector must remain nonzero when stored as float32")
        return self


class EpisodeBundle(_BundleModel):
    schema_version: Literal[1]
    embedding_model: Literal["BAAI/bge-m3"]
    embedding_dim: Literal[1024]
    podcast: PodcastBundle
    episode: EpisodeMetadata
    segments: list[SegmentBundle] = Field(min_length=1)

    @field_validator("schema_version", "embedding_dim", mode="before")
    @classmethod
    def strict_integer_constants(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("must be an integer")
        return value

    @model_validator(mode="after")
    def one_episode_with_ordered_segments(self) -> Self:
        if self.episode.podcast_id != self.podcast.id:
            raise ValueError("episode.podcast_id must match podcast.id")
        seen: set[str] = set()
        previous_start = -1
        for segment in self.segments:
            if segment.id in seen:
                raise ValueError("segment IDs must be unique within the bundle")
            if segment.start_ms < previous_start:
                raise ValueError("segments must be ordered by nondecreasing start_ms")
            seen.add(segment.id)
            previous_start = segment.start_ms
        return self


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON keys are not allowed")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    raise ValueError("NaN and Infinity are not valid bundle numbers")


def load_bundle(path: Path) -> EpisodeBundle:
    """Read UTF-8 JSON, rejecting duplicate keys and oversized handoffs.

    Validation errors contain field paths and short messages, never vector data.
    Cross-field checks (source identity, time ordering, nonzero vectors) also
    require this model validator; the JSON Schema describes structural checks.
    """
    with Path(path).open("rb") as source:
        raw = source.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise ValueError("episode bundle exceeds the 64 MiB size limit")
    try:
        document = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique_keys,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("episode bundle must contain valid UTF-8 JSON") from None
    try:
        return EpisodeBundle.model_validate(document)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        details = []
        for error in errors[:5]:
            location = ".".join(str(part)[:64] for part in error["loc"]) or "bundle"
            details.append(f"{location}: {error['msg']}")
        if len(errors) > 5:
            details.append(f"and {len(errors) - 5} more validation errors")
        raise ValueError("invalid episode bundle: " + "; ".join(details)) from None
