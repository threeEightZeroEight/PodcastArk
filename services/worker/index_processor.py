"""Indexer 处理器（OP-012）。

职责：读取某 Episode 的只读**索引快照**（元数据 + 片段 + 向量 + 主题）→ 分两阶段写入 ES：
① `episode_index` 元数据文档；② `segment_index` 全部片段文档 →
返回 `ProcessorResult`（双时间戳标记、`IndexUpdated` 事件意图、`next_episode_status=INDEXED`）。

- **不写 MySQL、不 commit、不改状态**（双时间戳与状态推进由 Runner 收尾事务完成）。
- 写入以确定性文档 id 覆盖（`episode_id` / `segment_id`）→ 重复任务幂等、不产生重复文档。
- 增量写入走**别名**（`episode_index` / `segment_index`）；版本物理索引创建与**原子别名切换**由
  `search_index` 的版本/别名工具负责（`ensure_physical_indexes` / `switch_aliases`）。
- 无 Episode / 无快照 / 无 Segment → `NonRetryableError`（终态）；索引客户端瞬时故障（`SearchIndexError`）→ 可重试。
- 成功：`ANALYZING→INDEXED`；`INDEXED` 为终态，无下一任务。
"""
from __future__ import annotations

import time

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.events import EVENT_INDEX_UPDATED, EventIntent
from services.worker.index_types import IndexResult
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
)
from services.worker.search_index import (
    EPISODE_INDEX_ALIAS,
    SEGMENT_INDEX_ALIAS,
    SearchIndexClient,
    SearchIndexError,
    build_episode_document,
    build_segment_documents,
)


class IndexProcessor:
    job_type = JobType.INDEX

    def __init__(self, client: SearchIndexClient) -> None:
        self.client = client

    def run(self, context: ProcessorContext) -> ProcessorResult:
        episode = context.episode
        if episode is None:
            raise NonRetryableError("episode 不存在")
        snapshot = context.index_snapshot
        if snapshot is None:
            raise NonRetryableError("缺少索引快照")
        if not snapshot.segments:
            raise NonRetryableError("无 segment 可索引")

        started = time.perf_counter()
        try:
            # 阶段①：`episode_index` 元数据文档（topic_ids = 全段去重并集）
            episode_document = build_episode_document(snapshot.episode, snapshot.topic_ids)
            self.client.index_document(
                EPISODE_INDEX_ALIAS, snapshot.episode.episode_id, episode_document
            )
            # 阶段②：`segment_index` 全部片段文档（含向量与主题）
            documents = build_segment_documents(snapshot)
            self.client.bulk_index(SEGMENT_INDEX_ALIAS, documents)
        except SearchIndexError:
            raise  # 可重试

        took_ms = int((time.perf_counter() - started) * 1000)
        return ProcessorResult(
            next_episode_status=EpisodeStatus.INDEXED,
            index_result=IndexResult(
                episode_id=snapshot.episode.episode_id,
                indexed_segments=len(snapshot.segments),
                index_name=SEGMENT_INDEX_ALIAS,
                took_ms=took_ms,
                metadata_indexed=True,
                full_indexed=True,
            ),
            events=[EventIntent(EVENT_INDEX_UPDATED, snapshot.episode.episode_id)],
        )