"""将 feed 条目标准化为 `NormalizedEpisode`。

规则（对齐契约与边界要求）：
- `audio_url` 缺失 → 跳过该条目（契约 `EpisodeDiscovered.payload.audio_url` 必填，不产出非法事件）。
- `guid` 缺失 → 依次回退到 `entry.guid` / `entry.id` / `entry.link` / 由 (podcast_id+title+audio_url)
  派生的稳定值（前缀 `derived-`）。
- 时间 → 由 `published_parsed` / `updated_parsed` 转 UTC `datetime`；缺失为 `None`。
- `duration` → 支持纯秒数字符串与 `HH:MM:SS` / `MM:SS`；不可解析为 `None`。
- `episode_id` → 由 (podcast_id, guid) 确定性派生（实现文档 §4.1：`episode_id` 按 `guid` 复用）。
- 授权字段仅用保守占位，不将未知授权解释为已授权。
"""
from __future__ import annotations

import hashlib
from calendar import timegm
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from services.collector.dedupe import dedupe_by_guid
from services.collector.models import (
    LICENSE_STATUS_UNKNOWN,
    FeedResult,
    NormalizedEpisode,
    SkippedEntry,
)
from services.collector.rss import iter_entries, parse_feed

DEFAULT_PODCAST_ID = "unknown"


def derive_episode_id(podcast_id: str, guid: str) -> str:
    """由 (podcast_id, guid) 确定性派生 episode_id（长度 <= 64）。"""
    digest = hashlib.sha1(f"{podcast_id}\x00{guid}".encode("utf-8")).hexdigest()
    return f"ep_{digest[:29]}"


def parse_duration_sec(raw: Any) -> Optional[int]:
    """解析时长：支持纯秒数字符串与 `HH:MM:SS` / `MM:SS`；不可解析返回 None。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    parts = text.split(":")
    if len(parts) in (2, 3) and all(p.strip().isdigit() for p in parts):
        nums = [int(p.strip()) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return None


def _entry_audio_url(entry: Any) -> Optional[str]:
    for enc in entry.get("enclosures") or []:
        href = enc.get("href") if hasattr(enc, "get") else None
        if href:
            return str(href).strip()
    for link in entry.get("links") or []:
        rel = link.get("rel") if hasattr(link, "get") else None
        href = link.get("href") if hasattr(link, "get") else None
        if rel == "enclosure" and href:
            return str(href).strip()
    return None


def _entry_guid(entry: Any) -> Optional[str]:
    for key in ("guid", "id"):
        val = entry.get(key)
        if val:
            text = str(val).strip()
            if text:
                return text
    link = entry.get("link")
    if link:
        text = str(link).strip()
        if text:
            return text
    return None


def _entry_image_url(entry: Any) -> Optional[str]:
    image = entry.get("image")
    href = image.get("href") if isinstance(image, dict) else None
    if not isinstance(href, str):
        return None
    url = href.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if len(url) <= 2048 and parts.scheme in ("http", "https") and parts.hostname else None


def _fallback_guid(podcast_id: str, entry: Any, audio_url: str) -> str:
    title = str(entry.get("title") or "").strip()
    raw = f"{podcast_id}\x00{title}\x00{audio_url}"
    return "derived-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:40]


def _entry_published(entry: Any) -> Optional[datetime]:
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            try:
                return datetime.fromtimestamp(timegm(st), tz=timezone.utc)
            except (ValueError, OverflowError, TypeError, OSError):
                continue
    return None


def normalize_entry(
    entry: Any,
    podcast_id: str,
    *,
    license_status: str = LICENSE_STATUS_UNKNOWN,
    allowed_for_processing: bool = False,
) -> NormalizedEpisode | SkippedEntry:
    """标准化单个条目；不可用时返回 `SkippedEntry`。"""
    title = str(entry.get("title") or "").strip()
    audio_url = _entry_audio_url(entry)
    if not audio_url:
        return SkippedEntry(reason="missing_audio_url", title=title or None)

    guid = _entry_guid(entry) or _fallback_guid(podcast_id, entry, audio_url)

    return NormalizedEpisode(
        episode_id=derive_episode_id(podcast_id, guid),
        podcast_id=podcast_id,
        guid=guid,
        title=title,
        audio_url=audio_url,
        published_at=_entry_published(entry),
        duration_sec=parse_duration_sec(entry.get("itunes_duration")),
        image_url=_entry_image_url(entry),
        license_status=license_status,
        allowed_for_processing=allowed_for_processing,
    )


def normalize_feed(
    content: str | bytes,
    podcast_id: str = DEFAULT_PODCAST_ID,
    *,
    license_status: str = LICENSE_STATUS_UNKNOWN,
    allowed_for_processing: bool = False,
) -> FeedResult:
    """解析并标准化整个 feed，返回去重后的单集与跳过的条目。"""
    parsed = parse_feed(content)
    episodes: list[NormalizedEpisode] = []
    skipped: list[SkippedEntry] = []
    for entry in iter_entries(parsed):
        outcome = normalize_entry(
            entry,
            podcast_id,
            license_status=license_status,
            allowed_for_processing=allowed_for_processing,
        )
        if isinstance(outcome, SkippedEntry):
            skipped.append(outcome)
        else:
            episodes.append(outcome)

    return FeedResult(
        podcast_id=podcast_id,
        episodes=dedupe_by_guid(episodes),
        skipped=skipped,
    )
