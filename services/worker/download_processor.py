"""真实音频下载处理器（OP-009）。

职责：**授权门控** → 流式 HTTP 下载（超时 / 大小上限 / 临时文件 / 失败清理）→
写入 `AudioStore`（约定键）→ 返回 `ProcessorResult`（成功目标态 `TRANSCRIBING`）。

- **不**实现 FFmpeg / 转写 / Kafka / ES / 调度器 / MinIO。
- Processor **不 commit、不改 Episode 状态**（由 Runner 收尾）。
- 未授权 / 缺 `audio_url` → 抛 `NonRetryableError`（不可重试终态，不消耗重试）。
- 网络 / 非 2xx / 超时 / 超限 / 存储失败 → 抛 `DownloadError`（可重试）。
"""
from __future__ import annotations

from typing import Iterable, Optional

import httpx

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
)
from services.worker.storage import AudioStore, audio_key

DEFAULT_USER_AGENT = (
    "PodcastArkDownloader/0.1 (+https://github.com/threeEightZeroEight/PodcastArk)"
)
DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 30.0
DEFAULT_MAX_BYTES = 200 * 1024 * 1024  # 200 MiB
DEFAULT_CHUNK_SIZE = 64 * 1024


class DownloadError(RuntimeError):
    """可重试的下载/存储错误（网络、非 2xx、超时、超限、存储失败）。"""


class DownloadSizeExceeded(DownloadError):
    """下载内容超过大小上限。"""


def ext_from_url(url: str) -> str:
    """从 URL 推断扩展名（无法可靠推断时回退 `.audio`）。"""
    path = url.split("?", 1)[0].split("#", 1)[0]
    name = path.rsplit("/", 1)[-1]
    if "." in name:
        candidate = "." + name.rsplit(".", 1)[-1].lower()
        if 1 <= len(candidate) <= 6 and candidate[1:].isascii() and candidate[1:].isalnum():
            return candidate
    return ".audio"


class DownloadProcessor:
    job_type = JobType.DOWNLOAD

    def __init__(
        self,
        store: AudioStore,
        *,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_bytes: int = DEFAULT_MAX_BYTES,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.store = store
        self._timeout = httpx.Timeout(read_timeout, connect=connect_timeout)
        self.max_bytes = max_bytes
        self.chunk_size = chunk_size
        self.user_agent = user_agent
        self._transport = transport

    def run(self, context: ProcessorContext) -> ProcessorResult:
        episode = context.episode
        if episode is None:
            raise NonRetryableError("episode 不存在")
        # 授权门控：仅允许明确授权（allowed_for_processing is True）的音频下载
        if not episode.allowed_for_processing:
            raise NonRetryableError(
                f"未授权处理（allowed_for_processing=False, license_status={episode.license_status}）"
            )
        if not episode.audio_url:
            raise NonRetryableError("缺少 audio_url")

        key = audio_key(episode.podcast_id, episode.id, ext_from_url(episode.audio_url))
        chunks = self._download_chunks(episode.audio_url)
        try:
            self.store.save(key, chunks)
        except DownloadError:
            raise
        except Exception as exc:  # noqa: BLE001 - 统一归为可重试的存储错误
            raise DownloadError(f"存储失败：{exc}") from exc

        return ProcessorResult(
            next_episode_status=EpisodeStatus.TRANSCRIBING,
            next_job_type=JobType.TRANSCRIBE,  # 链式：下载成功 → 创建转写任务（同一事务，见 Runner）
        )

    def _download_chunks(self, url: str) -> Iterable[bytes]:
        headers = {"User-Agent": self.user_agent}
        try:
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=True,
                headers=headers,
                transport=self._transport,
            ) as client:
                with client.stream("GET", url) as response:
                    response.raise_for_status()
                    total = 0
                    for chunk in response.iter_bytes(self.chunk_size):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > self.max_bytes:
                            raise DownloadSizeExceeded(
                                f"下载超过大小上限 {self.max_bytes} 字节"
                            )
                        yield chunk
        except httpx.HTTPStatusError as exc:
            raise DownloadError(f"HTTP 非成功状态：{exc.response.status_code}") from exc
        except httpx.TimeoutException as exc:
            raise DownloadError("下载超时") from exc
        except httpx.HTTPError as exc:
            raise DownloadError(f"网络错误：{exc}") from exc