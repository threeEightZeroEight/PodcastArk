"""Analyzer 分析结果的轻量数据类型与只读快照（OP-011）。

- 供 `processors`（Context/Result 字段）、`analyzers`（Provider 输入输出）与
  `analyze_processor`（结果组装）共用，避免循环依赖（本模块不导入其它内部模块）。
- 均为纯 dataclass，`Runner` 与 api 层的持久化以**鸭子类型**消费，避免 worker↔api 类型耦合。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True, slots=True)
class SegmentSnapshot:
    """执行阶段的只读 Segment 快照（供 Analyzer 读取转写分段）。"""

    id: str
    episode_id: str
    start_ms: int
    end_ms: int
    text: str
    language: Optional[str] = None
    asr_confidence: Optional[float] = None


@dataclass(frozen=True, slots=True)
class Chapter:
    """章节（对齐 `SegmentAnalyzedPayload.chapters` 项）。"""

    title: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class TopicDraft:
    """主题草稿（Provider 输出；`id` 由 Provider 确定性生成）。"""

    id: str
    name: str
    slug: Optional[str] = None


@dataclass(frozen=True, slots=True)
class SegmentTopicRecord:
    """片段↔主题关联记录。"""

    segment_id: str
    topic_id: str
    score: Optional[float] = None


@dataclass(frozen=True, slots=True)
class ClaimRecord:
    """观点记录（落 `claims` 表；`stance` 取值对齐契约 `Stance`）。"""

    id: str
    segment_id: str
    topic_id: Optional[str] = None
    stance: Optional[str] = None
    claim_text: Optional[str] = None
    evidence_text: Optional[str] = None
    confidence: Optional[float] = None
    confidence_raw: Optional[float] = None


@dataclass(frozen=True, slots=True)
class EmbeddingRecord:
    """向量记录（`kind ∈ {SEGMENT, TOPIC}`；`id = f"{kind}_{ref_id}"` 由持久化层派生）。"""

    ref_id: str
    kind: str
    vector: List[float]
    model: Optional[str] = None


@dataclass(frozen=True, slots=True)
class TopicExtraction:
    """`TopicProvider` 输出：主题列表 + 片段关联。"""

    topics: List[TopicDraft] = field(default_factory=list)
    assignments: List[SegmentTopicRecord] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SummaryOutcome:
    """`SummaryProvider` 输出：摘要文本 + 章节。"""

    summary: Optional[str] = None
    chapters: List[Chapter] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """Analyzer 的完整分析结果（由 `Runner` 在收尾事务内持久化）。"""

    analyzed_segment_ids: List[str]
    topics: List[TopicDraft] = field(default_factory=list)
    segment_topics: List[SegmentTopicRecord] = field(default_factory=list)
    claims: List[ClaimRecord] = field(default_factory=list)
    embeddings: List[EmbeddingRecord] = field(default_factory=list)
    summary: Optional[str] = None
    chapters: List[Chapter] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SegmentAnalyzedSnapshot:
    """`SegmentAnalyzed` 发布所需的只读快照（发布时从 MySQL 组装，非事件内容持久化）。"""

    episode_id: str
    analyzed_segment_ids: List[str]
    topic_ids: List[str]
    summary_ref: Optional[str] = None