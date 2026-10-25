"""转写处理器（OP-010）。

职责：**授权二次校验** → `AudioStore.resolve` 定位音频 → 调 `Transcriber` → 输出校验 → 返回结果。

- **不 commit、不改 Episode/Job、不在事务中运行 ASR**（Runner 传入只读快照并独立收尾）。
- 未授权 / 缺 `audio_url` → `NonRetryableError`（**不调用转写引擎**）。
- 音频缺失 / 不可读 → `AudioInputUnavailableError`（**可重试**）。
- `AudioStore.resolve` 多候选（`MultipleAudioCandidatesError`）→ `NonRetryableError`（**不可重试**）。
- 引擎临时故障（`TranscriberError`）→ **可重试**（直接上抛，Runner 走重试）。
- 输出无效（空分段 / 起止时间非法）→ `NonRetryableError`（**确定性，不重试**）。
- 成功 → `ProcessorResult(next_episode_status=TRANSCRIBED, next_job_type=ANALYZE, transcript=result)`
  （同一事务内推进状态并创建 `ANALYZE` 任务，衔接 Analyzer）。
"""
from __future__ import annotations

from typing import Optional

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
)
from services.worker.storage import AudioStore, MultipleAudioCandidatesError
from services.worker.transcriber import Transcriber, TranscriberError, TranscriptResult


class AudioInputUnavailableError(Exception):
    """可重试：音频缺失或不可读（可能瞬时/依赖未就绪）。"""


def _validate_transcript(result: Optional[TranscriptResult]) -> None:
    """校验引擎输出；确定性无效 → 不可重试。

    仅拒绝与规格书 `segments` 表 NOT NULL / 时间语义相悖的确定性无效输出，不添加额外强制约束。
    """
    if result is None:
        raise NonRetryableError("转写结果为空")
    if not result.segments:
        raise NonRetryableError("转写结果无分段")
    for segment in result.segments:
        if segment.end_ms <= segment.start_ms:
            raise NonRetryableError(
                f"分段起止时间非法：{segment.start_ms} -> {segment.end_ms}"
            )


class TranscribeProcessor:
    job_type = JobType.TRANSCRIBE

    def __init__(
        self,
        store: AudioStore,
        transcriber: Transcriber,
        *,
        language: Optional[str] = None,
    ) -> None:
        self.store = store
        self.transcriber = transcriber
        self.language = language

    def run(self, context: ProcessorContext) -> ProcessorResult:
        episode = context.episode
        if episode is None:
            raise NonRetryableError("episode 不存在")
        if not episode.allowed_for_processing:
            raise NonRetryableError(
                f"未授权处理（allowed_for_processing=False, license_status={episode.license_status}）"
            )
        if not episode.audio_url:
            raise NonRetryableError("缺少 audio_url")  # 不调用引擎

        try:
            audio_path = self.store.resolve(episode.podcast_id, episode.id)
        except MultipleAudioCandidatesError as exc:
            raise NonRetryableError(f"音频候选不唯一：{exc}") from exc
        if audio_path is None:
            raise AudioInputUnavailableError(
                f"音频缺失：podcast_id={episode.podcast_id}, episode_id={episode.id}"
            )

        try:
            result = self.transcriber.transcribe(audio_path, language=self.language)
        except TranscriberError:
            raise  # 可重试
        except OSError as exc:
            raise AudioInputUnavailableError(f"音频不可读：{exc}") from exc

        _validate_transcript(result)
        return ProcessorResult(
            next_episode_status=EpisodeStatus.TRANSCRIBED,
            next_job_type=JobType.ANALYZE,
            transcript=result,
        )