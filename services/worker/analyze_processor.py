"""Analyzer 处理器（OP-011）。

职责：读取 Episode 的**只读 Segment 快照** → 调 Fake Provider 完成 embedding/主题/观点/摘要 →
返回 `ProcessorResult`（含 `AnalysisResult`、`SegmentAnalyzed` 事件意图、`next_job_type=INDEX`）。

- **不写库、不 commit、不改 Episode 状态、不持事务**（持久化与状态推进由 Runner 统一收尾）。
- 无 Episode / 无 Segment / Provider 输出确定性非法（数量/维度不一致）→ `NonRetryableError`（终态、不重试）。
- Provider 瞬时故障（`AnalyzerError`）→ **可重试**（上抛，Runner 独立事务 fail_job）。
- 成功：`next_episode_status=ANALYZING`（`TRANSCRIBED→ANALYZING`），`next_job_type=INDEX`（由 Indexer 后续推进 `INDEXED`）。
"""
from __future__ import annotations

from typing import List

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.analysis_types import AnalysisResult, EmbeddingRecord
from services.worker.analyzers import (
    AnalyzerError,
    ClaimExtractor,
    EmbeddingProvider,
    SummaryProvider,
    TopicProvider,
)
from services.worker.events import EVENT_SEGMENT_ANALYZED, EventIntent
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
)


class AnalyzerProcessor:
    job_type = JobType.ANALYZE

    def __init__(
        self,
        embedding_provider: EmbeddingProvider,
        topic_provider: TopicProvider,
        claim_extractor: ClaimExtractor,
        summary_provider: SummaryProvider,
    ) -> None:
        self.embedding_provider = embedding_provider
        self.topic_provider = topic_provider
        self.claim_extractor = claim_extractor
        self.summary_provider = summary_provider

    def run(self, context: ProcessorContext) -> ProcessorResult:
        episode = context.episode
        if episode is None:
            raise NonRetryableError("episode 不存在")
        segments = list(context.segments or [])
        if not segments:
            raise NonRetryableError("无 segment 可分析")

        dim = self.embedding_provider.dim

        try:
            segment_vectors = self.embedding_provider.embed([s.text for s in segments])
        except AnalyzerError:
            raise  # 可重试
        self._validate_vectors(segment_vectors, len(segments), dim)

        try:
            extraction = self.topic_provider.extract(segments, segment_vectors)
        except AnalyzerError:
            raise  # 可重试
        topics = list(extraction.topics)

        topic_vectors: List[List[float]] = []
        if topics:
            try:
                topic_vectors = self.embedding_provider.embed([t.name for t in topics])
            except AnalyzerError:
                raise  # 可重试
            self._validate_vectors(topic_vectors, len(topics), dim)

        topic_ids_by_segment: dict = {}
        for assignment in extraction.assignments:
            topic_ids_by_segment.setdefault(assignment.segment_id, []).append(assignment.topic_id)

        claims = []
        for segment in segments:
            try:
                claims.extend(
                    self.claim_extractor.extract(segment, topic_ids_by_segment.get(segment.id, []))
                )
            except AnalyzerError:
                raise  # 可重试

        try:
            summary_outcome = self.summary_provider.summarize(
                episode.id, segments, [t.id for t in topics]
            )
        except AnalyzerError:
            raise  # 可重试

        embeddings = [
            EmbeddingRecord(
                ref_id=segment.id, kind="SEGMENT", vector=vector, model=self.embedding_provider.model
            )
            for segment, vector in zip(segments, segment_vectors)
        ]
        embeddings += [
            EmbeddingRecord(
                ref_id=topic.id, kind="TOPIC", vector=vector, model=self.embedding_provider.model
            )
            for topic, vector in zip(topics, topic_vectors)
        ]

        analysis = AnalysisResult(
            analyzed_segment_ids=[s.id for s in segments],
            topics=topics,
            segment_topics=list(extraction.assignments),
            claims=claims,
            embeddings=embeddings,
            summary=summary_outcome.summary,
            chapters=list(summary_outcome.chapters),
        )
        return ProcessorResult(
            next_episode_status=EpisodeStatus.ANALYZING,
            next_job_type=JobType.INDEX,
            analysis=analysis,
            events=[EventIntent(EVENT_SEGMENT_ANALYZED, episode.id)],
        )

    @staticmethod
    def _validate_vectors(vectors: List[List[float]], expected_count: int, dim: int) -> None:
        if len(vectors) != expected_count:
            raise NonRetryableError("embedding 数量与来源数量不一致")
        for vector in vectors:
            if len(vector) != dim:
                raise NonRetryableError("embedding 维度与 Provider.dim 不一致")