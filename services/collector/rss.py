"""feedparser 封装：解析 RSS/Atom 内容。"""
from __future__ import annotations

from typing import Any

import feedparser


def parse_feed(content: str | bytes) -> Any:
    """解析 feed 内容（字符串或字节），返回 feedparser 结果对象。"""
    return feedparser.parse(content)


def iter_entries(parsed: Any) -> list[Any]:
    """返回 feed 中的条目列表（缺失时为空列表）。"""
    entries = parsed.get("entries") if hasattr(parsed, "get") else None
    return list(entries or [])


def feed_title(parsed: Any) -> str | None:
    """返回 feed 级标题（缺失时为 None）。"""
    feed = parsed.get("feed") if hasattr(parsed, "get") else None
    title = feed.get("title") if feed and hasattr(feed, "get") else None
    return str(title) if title else None