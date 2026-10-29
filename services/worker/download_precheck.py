"""单 Job 下载的**只读预检**（OP-018）。

用于在 `WorkerRunner.run_once(..., only_job_id=<id>)` **领取之前**，仅用 `SELECT` 校验：
任务存在、类型 `DOWNLOAD`、状态 `PENDING`、Episode/Podcast 存在、Feed **已授权**、
`audio_url` 合法、目标路径安全（`podcast_id`/`episode_id` 不含路径分隔符或 `..`）。

**不领取、不改状态、不写库**：任一检查失败 → 调用方必须在领取前终止（不产生任何 DB 状态变更）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from services.api.app.models.episode import Episode
from services.api.app.models.podcast import Podcast
from services.api.app.models.processing_job import JobStatus, JobType, ProcessingJob
from services.worker.url_safety import (
    DEFAULT_ALLOWED_PORTS,
    UnsafeUrlError,
    assert_safe_url,
)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def is_safe_id_part(value) -> bool:
    """ID 是否可安全用于文件路径（拒绝空、`.`、`..`、路径分隔符、非常规字符）。"""
    if not isinstance(value, str) or not value:
        return False
    if value in (".", ".."):
        return False
    if "/" in value or "\\" in value:
        return False
    return _SAFE_ID_RE.match(value) is not None


def _redact_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    parts = urlsplit(url)
    query = "?<redacted>" if parts.query else ""
    return f"{parts.scheme}://{parts.netloc}{parts.path}{query}"


@dataclass(frozen=True, slots=True)
class PrecheckResult:
    ok: bool
    reasons: Tuple[str, ...] = ()
    job_id: Optional[str] = None
    episode_id: Optional[str] = None
    podcast_id: Optional[str] = None
    audio_url_redacted: Optional[str] = None


def preflight_download_job(
    session: Session,
    job_id: str,
    *,
    allowed_ports=DEFAULT_ALLOWED_PORTS,
    resolver=None,
    allow_non_public: bool = False,
) -> PrecheckResult:
    """只读预检指定 DOWNLOAD job（不领取、不 flush/commit）。

    `resolver` 可注入（测试用）；默认使用系统 DNS 解析（校验协议/端口/公网地址）。
    `allow_non_public=True` 仅用于本机代理 fake-IP 等已知开发环境（默认严格）。
    """
    job = session.get(ProcessingJob, job_id)
    if job is None:
        return PrecheckResult(ok=False, reasons=("job 不存在",), job_id=job_id)

    reasons = []
    if job.job_type != JobType.DOWNLOAD:
        reasons.append(f"job 类型不是 DOWNLOAD（{job.job_type.value}）")
    if job.status != JobStatus.PENDING:
        reasons.append(f"job 状态不是 PENDING（{job.status.value}）")

    episode = None
    if not job.episode_id:
        reasons.append("job 缺少 episode_id")
    else:
        episode = session.get(Episode, job.episode_id)
        if episode is None:
            reasons.append("episode 不存在")

    if episode is not None:
        if not is_safe_id_part(episode.id):
            reasons.append("episode_id 含不安全字符（路径穿越风险）")
        if not is_safe_id_part(episode.podcast_id):
            reasons.append("podcast_id 含不安全字符（路径穿越风险）")
        podcast = session.get(Podcast, episode.podcast_id)
        if podcast is None:
            reasons.append("podcast 不存在")
        elif not bool(podcast.allowed_for_processing):
            reasons.append("podcast 未授权（allowed_for_processing=False）")
        url = (episode.audio_url or "").strip()
        if not url:
            reasons.append("缺少 audio_url")
        else:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                reasons.append("audio_url 非法（需 http/https 且含 host）")
            else:
                kwargs = {"allowed_ports": allowed_ports, "allow_non_public": allow_non_public}
                if resolver is not None:
                    kwargs["resolver"] = resolver
                try:
                    assert_safe_url(url, **kwargs)
                except UnsafeUrlError as exc:
                    reasons.append(f"audio_url 不安全：{exc}")

    return PrecheckResult(
        ok=not reasons,
        reasons=tuple(reasons),
        job_id=job.id,
        episode_id=episode.id if episode is not None else None,
        podcast_id=episode.podcast_id if episode is not None else None,
        audio_url_redacted=_redact_url(episode.audio_url if episode is not None else None),
    )