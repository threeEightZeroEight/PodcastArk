"""引擎无关的转写接口与结果模型（OP-010）。

- `Transcriber` 协议：`transcribe(audio_path, *, language=None) -> TranscriptResult`，**不绑定**任何 ASR 服务。
- 结果模型对齐规格书 §2.1 `segments` 表与契约 `episode_transcribed`（`language`/`segment_count`）。
- `TranscriberError` = **可重试**的引擎临时故障；输出有效性由 Processor 校验后抛不可重试错误。
- `FakeTranscriber`：确定性、无外部 I/O 的**占位**引擎（本地/测试用），**不是**真实 ASR。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Protocol, runtime_checkable


class TranscriberError(Exception):
    """可重试的转写引擎临时故障（超时/瞬时异常）。"""


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    start_ms: int
    end_ms: int
    text: str
    asr_confidence: Optional[float] = None


@dataclass(frozen=True, slots=True)
class TranscriptResult:
    language: Optional[str]
    segments: List[TranscriptSegment]
    transcribe_ms: int = 0


@runtime_checkable
class Transcriber(Protocol):
    def transcribe(
        self, audio_path: str, *, language: Optional[str] = None
    ) -> TranscriptResult:
        ...


class FakeTranscriber:
    """确定性占位引擎：返回固定分段，**不读取真实音频、不联网**。"""

    def __init__(self, *, language: str = "en", segment_count: int = 2) -> None:
        self._language = language
        self._segment_count = segment_count

    def transcribe(
        self, audio_path: str, *, language: Optional[str] = None
    ) -> TranscriptResult:
        segments = [
            TranscriptSegment(
                start_ms=index * 1000,
                end_ms=(index + 1) * 1000,
                text=f"segment {index}",
                asr_confidence=0.9,
            )
            for index in range(self._segment_count)
        ]
        return TranscriptResult(
            language=language or self._language,
            segments=segments,
            transcribe_ms=1,
        )