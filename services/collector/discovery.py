"""Podcast Index 只读“发现与预览”（OP-017）。

- 将 Podcast Index `feed` 映射为候选（`FeedCandidate`），并与**现有 podcasts 表**做**只读**比对。
- **只读**：仅 `SELECT`；不 INSERT/UPDATE/DELETE、不建任务、不发 Kafka、不改授权。
- 去重依据与**不确定情况**：
  - 现有模型**没有 Podcast Index feed id 字段** → **无法按 feed id 判重**；
  - 唯一可用的强依据是 `podcasts.rss_url`（**唯一约束**）的**精确匹配**；
  - `rss_url` 的规范化差异（尾斜杠、大小写、http/https、重定向）可能导致**漏判** → 标记为不确定；
  - `title` **非唯一**，仅作人工线索，**不参与自动判重/合并**。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.api.app.models.podcast import Podcast

_REDACTED = "<redacted>"


@dataclass(frozen=True, slots=True)
class FeedCandidate:
    """Podcast Index 返回的候选（缺失字段显式标记）。"""

    feed_id: Optional[int]
    title: Optional[str]
    rss_url: Optional[str]
    missing_fields: Tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PreviewRow:
    """预览行（`exists=None` 表示未做 DB 比对，如 DB 不可用）。"""

    feed_id: Optional[int]
    title: Optional[str]
    rss_url_display: Optional[str]
    exists: Optional[bool]
    matched_podcast_id: Optional[str] = None
    basis: str = "none"
    missing_fields: Tuple[str, ...] = ()
    note: str = ""


def redact_url(url: Optional[str]) -> Optional[str]:
    """RSS 地址展示用脱敏：保留 scheme/host/path，隐藏 query（可能含 token）。"""
    if not url:
        return url
    parts = urlsplit(url)
    query = _REDACTED if parts.query else ""
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _as_int(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_str(value) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value
    return None


def build_candidate(raw: Dict) -> FeedCandidate:
    """映射 Podcast Index `feed` 字典 → `FeedCandidate`（缺失字段记录在 `missing_fields`）。"""
    feed_id = _as_int(raw.get("id")) if isinstance(raw, dict) else None
    title = _as_str(raw.get("title")) if isinstance(raw, dict) else None
    rss_url = _as_str(raw.get("url")) if isinstance(raw, dict) else None
    missing = tuple(
        name
        for name, value in (("id", feed_id), ("title", title), ("rss_url", rss_url))
        if value is None
    )
    return FeedCandidate(feed_id=feed_id, title=title, rss_url=rss_url, missing_fields=missing)


def find_existing_podcast_id(session: Session, rss_url: Optional[str]) -> Optional[str]:
    """按 `podcasts.rss_url` **精确**匹配（参数化，只读）；无匹配 → None。"""
    if not rss_url:
        return None
    return session.execute(
        select(Podcast.id).where(Podcast.rss_url == rss_url)
    ).scalar()


_UNAMBIGUOUS_NOTE = (
    "无法按 Podcast Index feed id 判重（模型无该字段）；仅按 rss_url 精确匹配，"
    "规范化差异（尾斜杠/大小写/协议/重定向）可能漏判"
)


def preview(session: Session, candidates: Sequence[FeedCandidate]) -> List[PreviewRow]:
    """对候选执行**只读** DB 比对，返回预览行。"""
    rows: List[PreviewRow] = []
    for candidate in candidates:
        matched = find_existing_podcast_id(session, candidate.rss_url)
        exists = matched is not None
        basis = "rss_url_exact" if exists else "none"
        note = "" if exists else _UNAMBIGUOUS_NOTE
        if candidate.rss_url is None:
            note = "候选缺少 rss_url，无法与现有记录比对（" + note + "）" if note else "候选缺少 rss_url，无法比对"
        rows.append(
            PreviewRow(
                feed_id=candidate.feed_id,
                title=candidate.title,
                rss_url_display=redact_url(candidate.rss_url),
                exists=exists,
                matched_podcast_id=matched,
                basis=basis,
                missing_fields=candidate.missing_fields,
                note=note,
            )
        )
    return rows


def unknown_preview(candidates: Sequence[FeedCandidate]) -> List[PreviewRow]:
    """DB 不可用时的预览行（`exists=None`，不做比对）。"""
    return [
        PreviewRow(
            feed_id=c.feed_id,
            title=c.title,
            rss_url_display=redact_url(c.rss_url),
            exists=None,
            basis="db_unavailable",
            missing_fields=c.missing_fields,
            note="数据库不可用：未做存在性比对",
        )
        for c in candidates
    ]