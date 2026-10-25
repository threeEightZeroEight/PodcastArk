"""`PUBLISH_EVENT` 处理器（OP-011）。

职责：按 `job.event_type`/`event_ref`（经 `ProcessorContext` 传入）从**只读快照**重建事件 → 调用
`EventPublisher.publish`。

- **不写库、不 commit、不改 Episode 状态、不持事务**；发布为事务外外部 I/O。
- 缺必需字段 / 未知 `event_type` → `NonRetryableError`（**明确终态、不消耗重试**，错误信息含缺失字段）。
- 发布失败（`EventPublishError` 等）→ 可重试（由 Runner 的 `fail_job` 处理，沿用 `MAX_RETRIES=3`，S2 保证不置 Episode FAILED）。
- 成功 → 空 `ProcessorResult`（无状态推进、无下一任务）。
"""
from __future__ import annotations

from services.api.app.models.processing_job import JobType
from services.worker.events import (
    EVENT_EPISODE_DISCOVERED,
    EVENT_INDEX_UPDATED,
    EVENT_JOB_FAILED,
    EVENT_SEGMENT_ANALYZED,
    EventPublisher,
    EventRebuildError,
    build_episode_discovered,
    build_index_updated,
    build_job_failed,
    build_segment_analyzed,
)
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
)


class PublishEventProcessor:
    job_type = JobType.PUBLISH_EVENT

    def __init__(self, publisher: EventPublisher) -> None:
        self.publisher = publisher

    def run(self, context: ProcessorContext) -> ProcessorResult:
        event_type = context.event_type
        if event_type == EVENT_EPISODE_DISCOVERED:
            event = self._build(build_episode_discovered, context.episode, event_type)
        elif event_type == EVENT_JOB_FAILED:
            event = self._build(build_job_failed, context.source_job, event_type)
        elif event_type == EVENT_SEGMENT_ANALYZED:
            snapshot = context.analysis_snapshot
            if snapshot is None:
                raise NonRetryableError("SegmentAnalyzed 缺少组装快照")
            # chapters 当前无持久化来源，MVP 发空数组（契约允许）；payload 从 MySQL 组装重建。
            event = build_segment_analyzed(
                snapshot.episode_id,
                analyzed_segment_ids=snapshot.analyzed_segment_ids,
                topic_ids=snapshot.topic_ids,
                summary_ref=snapshot.summary_ref,
                chapters=[],
            )
        elif event_type == EVENT_INDEX_UPDATED:
            snapshot = context.index_updated_snapshot
            if snapshot is None:
                raise NonRetryableError("IndexUpdated 缺少组装快照")
            event = build_index_updated(
                snapshot.episode_id,
                indexed_segments=snapshot.indexed_segments,
                index_name=snapshot.index_name,
                took_ms=snapshot.took_ms,
            )
        else:
            raise NonRetryableError(f"未知或缺失 event_type：{event_type!r}")

        # 发布在数据库事务之外；失败 → 可重试（Runner 独立事务 fail_job）
        self.publisher.publish(event)
        return ProcessorResult()

    @staticmethod
    def _build(builder, source, event_type):
        try:
            return builder(source)
        except EventRebuildError as exc:
            # 不填造值、不静默省略：明确不可重试失败并保留缺失字段信息
            raise NonRetryableError(str(exc)) from exc