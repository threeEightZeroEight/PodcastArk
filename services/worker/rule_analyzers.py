"""Analyzer 的最小**真实**（规则式）Provider 实现（OP-020）。

目的：让 `ANALYZE_ENABLED=true` 的生产路径使用**真实确定性算法**，而不是 Fake 随机向量。

能力边界（如实说明，禁止冒充语义模型）：
- `RuleEmbeddingProvider`：**词袋 + 特征哈希**向量（dim=1024，L2 归一化）。真实计算、可重复，
  但**不是语义 embedding 模型**（无上下文/同义能力）。
- `RuleClaimExtractor`：按**主张线索词**（`should/because/I think/认为/应该/因为…`）抽取句子，
  规则判定 `stance`（SUPPORT/OPPOSE/NEUTRAL）；`confidence` 为**规则评分**（固定 0.5，非概率）。
- `RuleSummaryProvider`：**抽取式**摘要（前 N 句 + 最长句），章节按 segment 分组。
- `RuleTopicProvider`：**返回空**（全局主题由 Spark 权威负责，在线 Analyzer 不写 topics）。
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Dict, List, Optional, Sequence

from services.worker.analysis_types import (
    Chapter,
    ClaimRecord,
    SegmentSnapshot,
    SummaryOutcome,
    TopicExtraction,
)

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9']*|[\u4e00-\u9fff]", re.UNICODE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。！？])\s+|\n+")

_CLAIM_CUES = (
    "i think", "i believe", "should", "must", "because", "therefore", "in my opinion",
    "认为", "觉得", "应该", "必须", "因为", "所以", "在我看来",
)
_SUPPORT_CUES = ("agree", "support", "good", "great", "useful", "支持", "赞成", "有用", "好")
_OPPOSE_CUES = ("disagree", "oppose", "bad", "wrong", "problem", "反对", "不赞成", "错误", "问题")


def _stable_id(prefix: str, value: str, length: int = 16) -> str:
    return hashlib.sha1(f"{prefix}:{value}".encode("utf-8")).hexdigest()[:length]


class RuleEmbeddingProvider:
    """确定性特征哈希词袋向量（1024 维，L2 归一化）——真实计算、非语义模型。"""

    PREFIX = "rule-hash-1024"

    def __init__(self, *, dim: int = 1024) -> None:
        self.dim = dim
        self.model = self.PREFIX

    def embed(self, texts: List[str]) -> List[List[float]]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> List[float]:
        vector = [0.0] * self.dim
        for token in _TOKEN_RE.findall((text or "").lower()):
            bucket = int(hashlib.sha1(token.encode("utf-8")).hexdigest()[:8], 16) % self.dim
            vector[bucket] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            # 空文本：用极小均匀值保证非零（避免入库全零向量）
            return [1.0 / self.dim] * self.dim
        return [value / norm for value in vector]


class RuleTopicProvider:
    """在线不产生主题：返回空（Spark 为全局主题权威）。"""

    def extract(self, segments: Sequence[SegmentSnapshot], segment_vectors) -> TopicExtraction:
        return TopicExtraction(topics=[], assignments=[])


class RuleClaimExtractor:
    """按线索词抽取主张句，规则判定立场（`confidence` 为规则评分，非概率）。"""

    def extract(self, segment: SegmentSnapshot, topic_ids: List[str]) -> List[ClaimRecord]:
        claims: List[ClaimRecord] = []
        for sentence in _SENTENCE_SPLIT.split(segment.text or ""):
            text = sentence.strip()
            if not text:
                continue
            lowered = text.lower()
            if not any(cue in lowered for cue in _CLAIM_CUES):
                continue
            if any(cue in lowered for cue in _SUPPORT_CUES):
                stance = "SUPPORT"
            elif any(cue in lowered for cue in _OPPOSE_CUES):
                stance = "OPPOSE"
            else:
                stance = "NEUTRAL"
            claims.append(
                ClaimRecord(
                    id=_stable_id("ruleclaim", f"{segment.id}:{text}"),
                    segment_id=segment.id,
                    topic_id=(topic_ids[0] if topic_ids else None),
                    stance=stance,
                    claim_text=text,
                    evidence_text=text,
                    confidence=0.5,  # 规则评分（非概率）
                    confidence_raw=None,
                )
            )
        return claims


class RuleSummaryProvider:
    """抽取式摘要（前 N 句 + 最长句）+ 按 segment 分组的章节。"""

    def __init__(self, *, leading_sentences: int = 2, max_sentences: int = 4) -> None:
        self.leading_sentences = leading_sentences
        self.max_sentences = max_sentences

    def summarize(
        self, episode_id: str, segments: Sequence[SegmentSnapshot], topic_ids: List[str]
    ) -> SummaryOutcome:
        sentences: List[str] = []
        for segment in segments:
            for sentence in _SENTENCE_SPLIT.split(segment.text or ""):
                cleaned = sentence.strip()
                if cleaned:
                    sentences.append(cleaned)
        picked = list(dict.fromkeys(sentences[: self.leading_sentences]))
        if sentences:
            longest = max(sentences, key=len)
            if longest not in picked:
                picked.append(longest)
        summary = " ".join(picked[: self.max_sentences]) if picked else None

        chapters: List[Chapter] = []
        group = 5
        for index in range(0, len(segments), group):
            chunk = segments[index : index + group]
            chapters.append(
                Chapter(
                    title=f"Part {index // group + 1}",
                    start_ms=chunk[0].start_ms,
                    end_ms=chunk[-1].end_ms,
                )
            )
        return SummaryOutcome(summary=summary, chapters=chapters)