"""collector 领域模型。

字段对齐：
- 契约 `packages/contracts/events/episode_discovered.json` 的 payload；
- 实现文档 §4.1 / 规格书 §2.1 的 `episodes` 表
  （id / podcast_id / guid / title / audio_url / duration_sec / published_at）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

# `podcasts.license_status`(VARCHAR(32)) 的取值域未在契约中定义；
# 此处仅使用保守占位，绝不将未知授权解释为已授权。
LICENSE_STATUS_UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class NormalizedEpisode:
    """标准化后的单集记录（未持久化）。"""

    episode_id: str
    podcast_id: str
    guid: str
    title: str
    audio_url: str
    published_at: Optional[datetime]
    duration_sec: Optional[int]
    license_status: str = LICENSE_STATUS_UNKNOWN
    allowed_for_processing: bool = False
    image_url: Optional[str] = None

    @property
    def ep_key(self) -> str:
        """去重用的稳定键（= guid）。"""
        return self.guid


@dataclass(frozen=True, slots=True)
class SkippedEntry:
    """因缺少必要字段而无法标准化的条目。"""

    reason: str
    title: Optional[str] = None
    guid: Optional[str] = None


@dataclass(frozen=True, slots=True)
class FeedResult:
    """一次 feed 标准化的结果。"""

    podcast_id: str
    episodes: list[NormalizedEpisode]
    skipped: list[SkippedEntry]
