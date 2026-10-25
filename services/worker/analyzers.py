"""Analyzer Provider 协议与离线 Fake 实现（OP-011）。

- 定义 `EmbeddingProvider / TopicProvider / ClaimExtractor / SummaryProvider` 四个协议，
  对应 embedding、在线主题、观点抽取、摘要+章节四类能力。
- 本阶段**只提供 Fake**：确定性、离线，仅用于打通处理流程与测试；
  **不得**作为真实分析结果用于生产（真实接线留待后续批准，保留扩展点）。
- Provider 抛 `AnalyzerError` 表示**可重试**的瞬时故障（由 Runner 走重试）。
"""
from __future__ import annotations

import hashlib
import random
from typing import List, Optional, Protocol, runtime_checkable

from services.worker.analysis_types import (
    Chapter,
    ClaimRecord,
    SegmentSnapshot,
    SegmentTopicRecord,
    SummaryOutcome,
    TopicDraft,
    TopicExtraction,
)


class AnalyzerError(Exception):
    """Analyzer 可重试错误（Provider 瞬时故障/依赖未就绪）。"""


# ---------------------------------------------------------------------------
# 协议
# ---------------------------------------------------------------------------


@runtime_checkable
class EmbeddingProvider(Protocol):
    """文本 → 向量；`dim` 为期望维度，`model` 为模型标识。"""

    model: str
    dim: int

    def embed(self, texts: List[str]) -> List[List[float]]:
        ...


@runtime_checkable
class TopicProvider(Protocol):
    """在线主题发现：由片段与片段向量得到主题列表 + 片段关联。"""

    def extract(
        self, segments: List[SegmentSnapshot], segment_vectors: List[List[float]]
    ) -> TopicExtraction:
        ...


@runtime_checkable
class ClaimExtractor(Protocol):
    """观点抽取：由单个片段与所属主题得到观点列表。"""

    def extract(
        self, segment: SegmentSnapshot, topic_ids: List[str]
    ) -> List[ClaimRecord]:
        ...


@runtime_checkable
class SummaryProvider(Protocol):
    """摘要与章节生成。"""

    def summarize(
        self, episode_id: str, segments: List[SegmentSnapshot], topic_ids: List[str]
    ) -> SummaryOutcome:
        ...


# ---------------------------------------------------------------------------
# Fake（离线、确定性）
# ---------------------------------------------------------------------------


def _stable_id(prefix: str, value: str, length: int = 16) -> str:
    return hashlib.sha1(f"{prefix}:{value}".encode("utf-8")).hexdigest()[:length]


def _deterministic_vector(text: str, dim: int, salt: str = "") -> List[float]:
    seed = hashlib.sha256(f"{salt}{text}".encode("utf-8")).digest()
    rnd = random.Random(int.from_bytes(seed[:8], "big"))
    return [rnd.uniform(-1.0, 1.0) for _ in range(dim)]


class FakeEmbeddingProvider:
    """确定性 Fake：同一文本恒得同一向量（仅测试/离线）。"""

    def __init__(self, *, dim: int = 1024, model: str = "fake-embedding", salt: str = "") -> None:
        self.dim = dim
        self.model = model
        self._salt = salt

    def embed(self, texts: List[str]) -> List[List[float]]:
        return [_deterministic_vector(text, self.dim, self._salt) for text in texts]


class FakeTopicProvider:
    """确定性 Fake：每个片段派生一个主题（按文本去重）。"""

    def extract(
        self, segments: List[SegmentSnapshot], segment_vectors: List[List[float]]
    ) -> TopicExtraction:
        topics: dict = {}
        assignments: List[SegmentTopicRecord] = []
        for segment in segments:
            topic_id = _stable_id("topic", segment.text)
            topics.setdefault(topic_id, TopicDraft(id=topic_id, name=segment.text[:30]))
            assignments.append(SegmentTopicRecord(segment_id=segment.id, topic_id=topic_id, score=1.0))
        return TopicExtraction(topics=list(topics.values()), assignments=assignments)


class FakeClaimExtractor:
    """确定性 Fake：每个片段产出一个中性观点（仅测试/离线）。"""

    def extract(
        self, segment: SegmentSnapshot, topic_ids: List[str]
    ) -> List[ClaimRecord]:
        return [
            ClaimRecord(
                id=_stable_id("claim", segment.id),
                segment_id=segment.id,
                topic_id=(topic_ids[0] if topic_ids else None),
                stance="NEUTRAL",
                claim_text=segment.text,
                evidence_text=segment.text,
                confidence=0.5,
                confidence_raw=0.4,
            )
        ]


class FakeSummaryProvider:
    """确定性 Fake：生成占位摘要与按片段的章节（仅测试/离线）。"""

    def summarize(
        self, episode_id: str, segments: List[SegmentSnapshot], topic_ids: List[str]
    ) -> SummaryOutcome:
        chapters = [
            Chapter(title=f"Part {index + 1}", start_ms=seg.start_ms, end_ms=seg.end_ms)
            for index, seg in enumerate(segments)
        ]
        return SummaryOutcome(summary=f"summary:{episode_id}:{len(segments)}", chapters=chapters)