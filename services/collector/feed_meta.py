"""feed 级元数据解析（Podcast 频道信息）。

仅提取 `podcasts` 表所需的频道字段；字段缺失返回 `None`，不臆造。
"""
from __future__ import annotations

from typing import Any, Optional


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def extract_feed_metadata(
    parsed: Any, *, rss_url: Optional[str] = None
) -> dict[str, Optional[str]]:
    """从 feedparser 结果提取 feed 级元数据（title/author/description/rss_url/image_url/language）。"""
    feed = parsed.get("feed") if hasattr(parsed, "get") else None
    feed = feed or {}
    image = feed.get("image") if hasattr(feed, "get") else None
    image = image or {}
    image_href = image.get("href") if hasattr(image, "get") else None

    return {
        "title": _text(feed.get("title")) if hasattr(feed, "get") else None,
        "author": _text(feed.get("author")) if hasattr(feed, "get") else None,
        "description": _text(feed.get("subtitle")) or _text(feed.get("description")),
        "rss_url": _text(rss_url),
        "image_url": _text(image_href),
        "language": _text(feed.get("language")) if hasattr(feed, "get") else None,
    }