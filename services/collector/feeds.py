"""Feed 来源解析（配置驱动的采集列表），OP-013。

- `FeedSpec(podcast_id, rss_url)`：**显式配置** `podcast_id` 与 `rss_url`；**不生成、不推导 `podcast_id`**。
- 来源优先级：`COLLECTOR_FEEDS_FILE` **优先**；两者同时配置时**只取文件、忽略 `COLLECTOR_FEEDS`（不合并）**，
  以避免同一 feed 被重复采集。
- 文件格式：每行一条 `podcast_id|rss_url`；**空行与以 `#` 开头的整行注释跳过**。
- `COLLECTOR_FEEDS`：多条以 `;` 或换行分隔的 `podcast_id|rss_url`。
- 明确行为：空文件/仅注释 → 返回空列表（视为未配置）；文件不存在、缺分隔符、空 `podcast_id`、
  非法 `rss_url` → 抛 `FeedConfigError`（fail-fast）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

ENV_FEEDS = "COLLECTOR_FEEDS"
ENV_FEEDS_FILE = "COLLECTOR_FEEDS_FILE"


class FeedConfigError(ValueError):
    """Feed 配置非法（fail-fast，不得静默忽略）。"""


@dataclass(frozen=True, slots=True)
class FeedSpec:
    podcast_id: str
    rss_url: str


def _location(source: str, line_no: Optional[int]) -> str:
    return f"{source}:{line_no}" if line_no is not None else source


def _parse_entry(raw: str, *, source: str, line_no: Optional[int] = None) -> FeedSpec:
    entry = raw.strip()
    if "|" not in entry:
        raise FeedConfigError(
            f"{source} 条目缺少分隔符 '|'（{_location(source, line_no)}）：{raw!r}"
        )
    podcast_id, rss_url = (part.strip() for part in entry.split("|", 1))
    if not podcast_id:
        raise FeedConfigError(f"{source} 条目 podcast_id 为空（{_location(source, line_no)}）")
    if not (rss_url.startswith("http://") or rss_url.startswith("https://")):
        raise FeedConfigError(
            f"{source} 条目 rss_url 非法（{_location(source, line_no)}）：{rss_url!r}"
        )
    return FeedSpec(podcast_id=podcast_id, rss_url=rss_url)


def parse_feed_file(path) -> List[FeedSpec]:
    """解析 Feed 文件（每行 `podcast_id|rss_url`）；空行/整行注释跳过；文件不存在即报错。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise FeedConfigError(f"COLLECTOR_FEEDS_FILE 指向的文件不存在：{path}")
    specs: List[FeedSpec] = []
    for line_no, raw_line in enumerate(
        file_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue  # 空行 / 整行注释
        specs.append(_parse_entry(line, source=ENV_FEEDS_FILE, line_no=line_no))
    return specs


def parse_feed_string(raw: str) -> List[FeedSpec]:
    """解析 `COLLECTOR_FEEDS`（`;` 或换行分隔）；空条目/注释跳过。"""
    specs: List[FeedSpec] = []
    for part in raw.replace("\n", ";").split(";"):
        entry = part.strip()
        if not entry or entry.startswith("#"):
            continue
        specs.append(_parse_entry(entry, source=ENV_FEEDS))
    return specs


def load_feed_specs(env: Optional[Dict[str, str]] = None) -> List[FeedSpec]:
    """按优先级加载 Feed 列表：**`COLLECTOR_FEEDS_FILE` 优先**；两者同时配置时只取文件（不合并）。"""
    source = env if env is not None else os.environ
    file_path = (source.get(ENV_FEEDS_FILE) or "").strip()
    if file_path:
        return parse_feed_file(file_path)  # 忽略 COLLECTOR_FEEDS，避免重复采集
    raw = (source.get(ENV_FEEDS) or "").strip()
    if raw:
        return parse_feed_string(raw)
    return []