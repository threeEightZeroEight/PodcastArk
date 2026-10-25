"""Worker 处理器协议、注册表与占位处理器。

Processor 契约（OP-008）：
- 只负责“执行”并返回 `ProcessorResult`；
- **不得**自行推进 Episode 状态、**不得** commit 或管理事务（事务由 Runner 控制）；
- 执行过程中不持有数据库事务（Runner 传入只读快照 `ProcessorContext`）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Protocol, runtime_checkable

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.analysis_types import (
    AnalysisResult,
    SegmentAnalyzedSnapshot,
    SegmentSnapshot,
)
from services.worker.events import EventIntent
from services.worker.index_types import (
    IndexResult,
    IndexSnapshot,
    IndexUpdatedSnapshot,
)
from services.worker.transcriber import TranscriptResult


class NonRetryableError(Exception):
    """不可重试错误（如未授权、缺少 `audio_url`）。

    由 Processor 抛出后，Runner 将 Job 置为**终态 `FAILED`**（**不消耗**重试次数），
    并按状态机将 Episode 置为 `FAILED`（仅当当前状态允许）。
    """


@dataclass(frozen=True, slots=True)
class EpisodeSnapshot:
    """执行阶段的**只读** Episode 快照（脱离 ORM 会话，避免执行期持有事务）。"""

    id: str
    podcast_id: str
    guid: str
    audio_url: Optional[str]
    status: EpisodeStatus
    title: Optional[str]
    allowed_for_processing: bool = False
    license_status: str = "unknown"
    published_at: Optional[datetime] = None
    duration_sec: Optional[int] = None


@dataclass(frozen=True, slots=True)
class JobSnapshot:
    """执行阶段的**只读** Job 快照（供 `JobFailed` 事件重建）。"""

    id: str
    episode_id: Optional[str]
    job_type: JobType
    error: Optional[str]
    retry_count: int


@dataclass(frozen=True, slots=True)
class ProcessorContext:
    job_id: str
    job_type: JobType
    episode: Optional[EpisodeSnapshot]
    event_type: Optional[str] = None
    event_ref: Optional[str] = None
    source_job: Optional[JobSnapshot] = None
    segments: Optional[List[SegmentSnapshot]] = None
    analysis_snapshot: Optional[SegmentAnalyzedSnapshot] = None
    index_snapshot: Optional[IndexSnapshot] = None
    index_updated_snapshot: Optional[IndexUpdatedSnapshot] = None


@dataclass(frozen=True, slots=True)
class ProcessorResult:
    """处理器执行结果。

    `next_episode_status`：成功后希望 Episode 进入的目标状态，由 **Runner 统一应用**
    （经 Episode 状态机校验），处理器自身不推进状态。
    """

    next_episode_status: Optional[EpisodeStatus] = None
    next_job_type: Optional[JobType] = None
    transcript: Optional[TranscriptResult] = None
    events: List[EventIntent] = field(default_factory=list)
    analysis: Optional[AnalysisResult] = None
    index_result: Optional[IndexResult] = None


@runtime_checkable
class Processor(Protocol):
    job_type: JobType

    def run(self, context: ProcessorContext) -> ProcessorResult:
        ...


class ProcessorRegistry:
    """按 `job_type` 注册处理器；Runner 仅领取已注册类型的任务。"""

    def __init__(self) -> None:
        self._processors: Dict[JobType, Processor] = {}

    def register(self, processor: Processor) -> Processor:
        job_type = getattr(processor, "job_type", None)
        if not isinstance(job_type, JobType):
            raise ValueError("processor 必须提供合法的 job_type")
        self._processors[job_type] = processor
        return processor

    def get(self, job_type: JobType) -> Optional[Processor]:
        return self._processors.get(job_type)

    def registered_types(self) -> List[JobType]:
        return list(self._processors.keys())


class PlaceholderDownloadProcessor:
    """DOWNLOAD **占位**处理器。

    **不执行真实下载**；仅用于演示成功路径 `QUEUED → DOWNLOADING` 与执行闭环。
    真实下载（含授权二次校验、音频落盘）留待后续独立模块实现。
    """

    job_type = JobType.DOWNLOAD

    def run(self, context: ProcessorContext) -> ProcessorResult:
        return ProcessorResult(next_episode_status=EpisodeStatus.DOWNLOADING)