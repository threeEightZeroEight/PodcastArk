"""Indexer 的只读快照与结果类型（OP-012）。

- `Runner` 为 `INDEX` 任务加载只读 `IndexSnapshot`（Episode/Podcast 元数据 + Segment + 向量 + 主题），
  执行阶段不持有事务（与 Analyzer 一致）。
- 纯 dataclass，无内部依赖；api 层持久化以鸭子类型消费。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass(frozen=True, slots=True)
class IndexEpisodeMeta:
    """`episode_index` 文档所需的 Episode/Podcast 元数据。"""

    episode_id: str
    podcast_id: str
    title: Optional[str] = None
    description: Optional[str] = None
    author: Optional[str] = None
    category: Optional[str] = None
    podcast_title: Optional[str] = None
    published_at: Optional[datetime] = None
    duration_sec: Optional[int] = None
    audio_url: Optional[str] = None


@dataclass(frozen=True, slots=True)
class IndexSegment:
    """`segment_index` 文档所需的单段数据（含向量与主题）。"""

    segment_id: str
    start_ms: int
    end_ms: int
    text: str
    vector: List[float] = field(default_factory=list)
    topic_ids: List[str] = field(default_factory=list)
    topic_names: List[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class IndexSnapshot:
    """某 Episode 的索引快照。"""

    episode: IndexEpisodeMeta
    segments: List[IndexSegment] = field(default_factory=list)
    topic_ids: List[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class IndexResult:
    """Indexer 执行结果（由 `Runner` 在收尾事务内落双时间戳）。"""

    episode_id: str
    indexed_segments: int
    index_name: str
    took_ms: int
    metadata_indexed: bool = True
    full_indexed: bool = True


@dataclass(frozen=True, slots=True)
class IndexUpdatedSnapshot:
    """`IndexUpdated` 发布快照（`took_ms` 不可从 MySQL 重建，发布时取 0）。"""

    episode_id: str
    indexed_segments: int
    index_name: str
    took_ms: int = 0