"""faster-whisper 真实转写实现（OP-014）。

- 实现现有 `Transcriber` 协议（**引擎无关接口不变**），供 `TranscribeProcessor` 调用。
- CPU 推理，默认模型 `small`、`compute_type=int8`；模型缓存目录可配置（`download_root`）。
- **构造即加载模型**：启用真实转写时在 Worker 启动阶段初始化；失败抛 `TranscriberInitError`
  （由 `build_components` 释放已创建资源并 **fail-fast**，绝不静默回退 `FakeTranscriber`）。
- 片段映射基于 **segment 级输出**（不假设词级时间戳一定可用）：`start/end`（秒，float）→ 毫秒；
  `text` 去空白；`language` 取 `info.language`（缺失回退入参）；`transcribe_ms` 为**实际转写墙钟耗时**
  （需物化惰性生成器以计入全部转写时间）；`asr_confidence` 置 `None`
  （`avg_logprob` 非 0–1 置信度，**不填造**）。
- 运行期引擎/解码异常 → `TranscriberError`（**可重试**）；空/非法输出由 Processor 判定（不可重试）。
"""
from __future__ import annotations

import time
from typing import Any, Callable, List, Optional

from services.worker.transcriber import (
    TranscriberError,
    TranscriptResult,
    TranscriptSegment,
)

DEFAULT_MODEL = "small"
DEFAULT_DEVICE = "cpu"
DEFAULT_COMPUTE_TYPE = "int8"


class TranscriberInitError(RuntimeError):
    """转写引擎初始化（模型加载/下载）失败：启动阶段 fail-fast，不静默回退。"""


def _default_model_factory(model_name: str, **kwargs: Any) -> Any:
    # 延迟导入：仅在真正启用转写时加载重型依赖（未启用不导入、不加载、不下载）。
    from faster_whisper import WhisperModel

    return WhisperModel(model_name, **kwargs)


class WhisperTranscriber:
    """基于 faster-whisper 的 CPU 转写实现。"""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        *,
        device: str = DEFAULT_DEVICE,
        compute_type: str = DEFAULT_COMPUTE_TYPE,
        download_root: Optional[str] = None,
        language: Optional[str] = None,
        model_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.model_name = model_name
        self.language = language or None
        factory = model_factory or _default_model_factory
        try:
            self._model = factory(
                model_name,
                device=device,
                compute_type=compute_type,
                download_root=download_root,
            )
        except Exception as exc:  # noqa: BLE001 - 初始化失败 → 启动 fail-fast
            raise TranscriberInitError(
                f"Whisper 模型初始化失败（model={model_name}, device={device}, "
                f"compute_type={compute_type}）：{exc}"
            ) from exc

    def transcribe(
        self, audio_path: str, *, language: Optional[str] = None
    ) -> TranscriptResult:
        effective_language = language or self.language
        started = time.perf_counter()
        try:
            segments_iter, info = self._model.transcribe(
                audio_path, language=effective_language
            )
            segments: List[TranscriptSegment] = [
                TranscriptSegment(
                    start_ms=int(round(segment.start * 1000)),
                    end_ms=int(round(segment.end * 1000)),
                    text=(segment.text or "").strip(),
                    asr_confidence=None,
                )
                for segment in segments_iter  # 物化生成器：计入完整转写耗时
            ]
        except TranscriberError:
            raise
        except Exception as exc:  # noqa: BLE001 - 运行期引擎/解码异常 → 可重试
            raise TranscriberError(f"转写运行失败：{exc}") from exc

        transcribe_ms = int((time.perf_counter() - started) * 1000)
        detected = getattr(info, "language", None) if info is not None else None
        return TranscriptResult(
            language=detected or effective_language,
            segments=segments,
            transcribe_ms=transcribe_ms,
        )