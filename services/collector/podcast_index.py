"""Podcast Index API 客户端（OP-016）。

- 凭据从**进程环境变量**读取：`PODCAST_INDEX_API_KEY` / `PODCAST_INDEX_API_SECRET` /
  `PODCAST_INDEX_API_BASE`（默认 `https://api.podcastindex.org/api/1.0`）。
  项目**不会自动加载** `.env`；调用方需先将变量注入进程环境。
- 认证（Podcast Index 规范）请求头：
  - `X-Auth-Key`：API Key
  - `X-Auth-Date`：Unix 秒时间戳
  - `Authorization`：`sha1(api_key + api_secret + date_seconds)` 的十六进制
  - `User-Agent`：项目标识
- 能力：按关键词搜索（`/search/byterm`）、按 Feed ID 获取（`/podcasts/byfeedid`）。
- 错误：非 2xx / 网络 / 超时 → `PodcastIndexError`（含状态码，**不含凭据**）。
- 重试：**有界**（`max_retries`，默认 0=不重试）；仅对**网络/超时**重试，状态码错误不重试。
- **绝不**把凭据写入日志/异常/`repr`。
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import httpx

DEFAULT_BASE_URL = "https://api.podcastindex.org/api/1.0"
DEFAULT_USER_AGENT = (
    "PodcastArkCollector/0.1 (+https://github.com/threeEightZeroEight/PodcastArk)"
)
DEFAULT_TIMEOUT = 10.0

ENV_KEY = "PODCAST_INDEX_API_KEY"
ENV_SECRET = "PODCAST_INDEX_API_SECRET"
ENV_BASE = "PODCAST_INDEX_API_BASE"


class PodcastIndexConfigError(ValueError):
    """配置缺失/非法（**不包含凭据值**）。"""


class PodcastIndexError(RuntimeError):
    """Podcast Index 请求失败（HTTP/网络/解析；**不包含凭据**）。"""


def build_auth_headers(
    api_key: str,
    api_secret: str,
    *,
    date_seconds: Optional[int] = None,
    user_agent: str = DEFAULT_USER_AGENT,
) -> Dict[str, str]:
    """构造 Podcast Index 认证请求头（签名 = `sha1(key+secret+date)`）。"""
    date = int(date_seconds if date_seconds is not None else time.time())
    authorization = hashlib.sha1(f"{api_key}{api_secret}{date}".encode("utf-8")).hexdigest()
    return {
        "X-Auth-Key": api_key,
        "X-Auth-Date": str(date),
        "Authorization": authorization,
        "User-Agent": user_agent,
        "Accept": "application/json",
    }


@dataclass(frozen=True, slots=True)
class PodcastIndexConfig:
    api_key: str
    api_secret: str
    base_url: str = DEFAULT_BASE_URL
    user_agent: str = DEFAULT_USER_AGENT
    timeout: float = DEFAULT_TIMEOUT
    max_retries: int = 0

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "PodcastIndexConfig":
        import os

        source = env if env is not None else os.environ
        key = (source.get(ENV_KEY) or "").strip()
        secret = (source.get(ENV_SECRET) or "").strip()
        if not key:
            raise PodcastIndexConfigError(f"{ENV_KEY} 未配置（不打印其值）")
        if not secret:
            raise PodcastIndexConfigError(f"{ENV_SECRET} 未配置（不打印其值）")
        base = (source.get(ENV_BASE) or "").strip() or DEFAULT_BASE_URL
        return cls(api_key=key, api_secret=secret, base_url=base)

    def __repr__(self) -> str:
        # 只暴露是否已配置，不暴露任何凭据值
        return (
            f"PodcastIndexConfig(api_key=<set>, api_secret=<set>, "
            f"base_url={self.base_url!r}, timeout={self.timeout}, max_retries={self.max_retries})"
        )


class PodcastIndexClient:
    """Podcast Index 只读客户端（搜索 / 按 Feed ID 获取）。"""

    def __init__(
        self, config: PodcastIndexConfig, *, transport: Optional[httpx.BaseTransport] = None
    ) -> None:
        self._config = config
        self._transport = transport

    def _get(self, path: str, params: Dict[str, object]) -> Dict:
        url = f"{self._config.base_url}{path}"
        attempts = self._config.max_retries + 1
        last_exc: Optional[Exception] = None
        for attempt in range(attempts):
            headers = build_auth_headers(
                self._config.api_key, self._config.api_secret, user_agent=self._config.user_agent
            )
            try:
                with httpx.Client(
                    timeout=self._config.timeout,
                    transport=self._transport,
                    follow_redirects=True,
                ) as client:
                    response = client.get(url, params=params, headers=headers)
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    continue
                raise PodcastIndexError("Podcast Index 请求超时（网络/超时）") from exc
            except httpx.HTTPError as exc:  # 传输层错误
                last_exc = exc
                if attempt < attempts - 1:
                    continue
                raise PodcastIndexError(f"Podcast Index 网络错误：{type(exc).__name__}") from exc

            if response.status_code != 200:
                raise PodcastIndexError(f"Podcast Index 返回非 200：{response.status_code}")
            try:
                return response.json()
            except Exception as exc:  # noqa: BLE001
                raise PodcastIndexError("Podcast Index 响应不是合法 JSON") from exc
        raise PodcastIndexError(f"Podcast Index 请求失败：{last_exc}")

    def search_by_term(self, term: str, *, max_results: Optional[int] = None) -> List[Dict]:
        """按关键词搜索播客（`/search/byterm`），返回 `feeds` 列表。"""
        if not term or not term.strip():
            raise ValueError("搜索关键词不能为空")
        params: Dict[str, object] = {"q": term}
        if max_results is not None:
            params["max"] = max_results
        data = self._get("/search/byterm", params)
        return list(data.get("feeds") or [])

    def podcast_by_feed_id(self, feed_id: int) -> Optional[Dict]:
        """按 Feed ID 获取播客（`/podcasts/byfeedid`），返回 `feed` 或 None。"""
        data = self._get("/podcasts/byfeedid", {"id": feed_id})
        return data.get("feed")