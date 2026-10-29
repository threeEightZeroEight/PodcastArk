"""真实音频下载处理器（OP-009；OP-019 安全加固）。

职责：**授权门控** → **目标安全校验（每一跳）** → 流式 HTTP 下载（超时 / 大小上限 / 完整性 /
磁盘空间 / 临时文件 / 失败清理）→ 写入 `AudioStore`（约定键）→ 返回 `ProcessorResult`（成功目标态 `TRANSCRIBING`）。

安全要点（OP-019）：
- **仅允许 http/https 公网目标**：初始 URL 与**每个重定向目标**都经 `assert_safe_url` 校验
  （协议、端口、解析到的全部地址是否公网）；不安全目标 → `NonRetryableError`（确定性拒绝，不重试）。
- **手动重定向**：`follow_redirects=False`，最多 `max_redirects` 跳，逐跳校验，避免"跟随到内网"。
- **完整性**：响应声明 `Content-Length` 时，实际字节数不一致 → `DownloadError`（不落盘）。
- **磁盘空间**：下载前检查目标盘可用空间 ≥ `min_free_bytes`（**不能完全避免**并发/其他进程导致的耗尽）。
- **路径**：`AudioStore.save` 校验最终路径规范化后仍位于音频根目录内。
- **异常清理**：任何失败/超限/完整性不符/取消 → 临时文件被清理，**不**产生半成品目标文件。
- 未授权 / 缺 `audio_url` / 不安全目标 → `NonRetryableError`；网络/非 2xx/超时/超限/不完整/磁盘/存储失败 → `DownloadError`（可重试）。
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable, Iterable, Optional

import httpx

from services.api.app.models.episode import EpisodeStatus
from services.api.app.models.processing_job import JobType
from services.worker.processors import (
    NonRetryableError,
    ProcessorContext,
    ProcessorResult,
)
from services.worker.storage import AudioStore, audio_key
from services.worker.url_safety import (
    DEFAULT_ALLOWED_PORTS,
    UnsafeUrlError,
    assert_safe_url,
)

DEFAULT_USER_AGENT = (
    "PodcastArkDownloader/0.1 (+https://github.com/threeEightZeroEight/PodcastArk)"
)
DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 30.0
DEFAULT_MAX_BYTES = 200 * 1024 * 1024  # 200 MiB
DEFAULT_CHUNK_SIZE = 64 * 1024
DEFAULT_MAX_REDIRECTS = 3
DEFAULT_MIN_FREE_BYTES = 256 * 1024 * 1024  # 下载前要求的最低可用空间（256 MiB）

_REDIRECT_STATUS = (301, 302, 303, 307, 308)

_NON_AUDIO_CONTENT_TYPES = frozenset(
    {"text/html", "text/plain", "application/json", "application/xml", "text/xml"}
)


class DownloadError(RuntimeError):
    """可重试的下载/存储错误（网络、非 2xx、超时、超限、不完整、磁盘/存储失败）。"""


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


def is_probably_audio(content_type: Optional[str]) -> bool:
    """宽松判断：缺失/空 → 允许（无法判断）；明显非音频（`text/*`、HTML/JSON/XML）→ False。

    避免误伤 `application/octet-stream` 等常见二进制音频响应。
    """
    if not content_type:
        return True
    main = content_type.split(";", 1)[0].strip().lower()
    return not (main in _NON_AUDIO_CONTENT_TYPES or main.startswith("text/"))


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
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
        allowed_ports=DEFAULT_ALLOWED_PORTS,
        allow_non_public: bool = False,
        resolver=None,
        disk_usage: Callable[[str], object] = shutil.disk_usage,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.store = store
        self._timeout = httpx.Timeout(read_timeout, connect=connect_timeout)
        self.max_bytes = max_bytes
        self.chunk_size = chunk_size
        self.max_redirects = max_redirects
        self.min_free_bytes = min_free_bytes
        self.allowed_ports = allowed_ports
        self.allow_non_public = allow_non_public
        self._resolver = resolver
        self._disk_usage = disk_usage
        self.user_agent = user_agent
        self._transport = transport

    # ---- 目标安全 ----

    def _assert_safe(self, url: str) -> None:
        kwargs = {"allowed_ports": self.allowed_ports, "allow_non_public": self.allow_non_public}
        if self._resolver is not None:
            kwargs["resolver"] = self._resolver
        assert_safe_url(url, **kwargs)

    # ---- 磁盘空间（尽力而为，不能完全避免耗尽）----

    def _ensure_disk_space(self, key: str) -> None:
        try:
            target = Path(self.store.path_for(key))
        except Exception:  # noqa: BLE001 - 无法定位 → 交由存储层报错
            return
        probe = target.parent
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            usage = self._disk_usage(str(probe))
            free = int(usage.free)
        except Exception:  # noqa: BLE001 - 无法判断时**不阻塞**（如实限制）
            return
        if free < self.min_free_bytes:
            raise DownloadError(
                f"磁盘可用空间不足：{free} < {self.min_free_bytes} 字节"
            )

    # ---- 主流程 ----

    def run(self, context: ProcessorContext) -> ProcessorResult:
        episode = context.episode
        if episode is None:
            raise NonRetryableError("episode 不存在")
        if not episode.allowed_for_processing:
            raise NonRetryableError(
                f"未授权处理（allowed_for_processing=False, license_status={episode.license_status}）"
            )
        if not episode.audio_url:
            raise NonRetryableError("缺少 audio_url")

        key = audio_key(episode.podcast_id, episode.id, ext_from_url(episode.audio_url))
        self._ensure_disk_space(key)
        chunks = self._download_chunks(episode.audio_url)
        try:
            self.store.save(key, chunks)
        except UnsafeUrlError as exc:
            raise NonRetryableError(f"不安全的下载目标：{exc}") from exc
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
                follow_redirects=False,  # 手动逐跳校验
                headers=headers,
                transport=self._transport,
            ) as client:
                current = url
                hops = 0
                while True:
                    self._assert_safe(current)  # 每一跳（含重定向目标）都校验
                    with client.stream("GET", current) as response:
                        if response.status_code in _REDIRECT_STATUS:
                            location = response.headers.get("location")
                            if not location:
                                raise DownloadError("重定向响应缺少 Location")
                            hops += 1
                            if hops > self.max_redirects:
                                raise DownloadError(f"重定向次数超过上限（{self.max_redirects}）")
                            current = str(httpx.URL(current).join(location))
                            continue

                        response.raise_for_status()
                        content_type = response.headers.get("content-type")
                        if not is_probably_audio(content_type):
                            raise DownloadError(f"响应不是音频（Content-Type={content_type}）")

                        declared = response.headers.get("content-length")
                        expected = int(declared) if declared and declared.isdigit() else None
                        if expected is not None and expected > self.max_bytes:
                            raise DownloadSizeExceeded(
                                f"声明大小 {expected} 超过上限 {self.max_bytes} 字节"
                            )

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
                        if expected is not None and total != expected:
                            raise DownloadError(
                                f"下载不完整：收到 {total} 字节，声明 {expected} 字节"
                            )
                        return
        except httpx.HTTPStatusError as exc:
            raise DownloadError(f"HTTP 非成功状态：{exc.response.status_code}") from exc
        except httpx.TimeoutException as exc:
            raise DownloadError("下载超时") from exc
        except httpx.HTTPError as exc:
            raise DownloadError(f"网络错误：{type(exc).__name__}") from exc