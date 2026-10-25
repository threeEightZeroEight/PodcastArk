"""RSS/Atom 内容抓取抽象与默认 HTTP 实现。

- `FeedFetcher` 协议：`fetch(url) -> bytes`，便于测试注入假实现（不联网）。
- `HttpFeedFetcher`：基于 httpx，设置连接/读取超时；HTTP 非成功状态明确抛错。
  按 OP-006 边界：不实现重试框架、调度器或并发抓取。
"""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

import httpx

DEFAULT_USER_AGENT = (
    "PodcastArkCollector/0.1 (+https://github.com/threeEightZeroEight/PodcastArk)"
)
DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 10.0
DEFAULT_ACCEPT = (
    "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"
)


@runtime_checkable
class FeedFetcher(Protocol):
    """抓取器协议：返回 feed 的原始字节内容。"""

    def fetch(self, url: str) -> bytes:
        ...


class HttpFeedFetcher:
    """基于 httpx 的默认抓取实现。"""

    def __init__(
        self,
        *,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self._timeout = httpx.Timeout(read_timeout, connect=connect_timeout)
        self._user_agent = user_agent
        self._transport = transport

    def fetch(self, url: str) -> bytes:
        headers = {"User-Agent": self._user_agent, "Accept": DEFAULT_ACCEPT}
        with httpx.Client(
            timeout=self._timeout,
            follow_redirects=True,
            headers=headers,
            transport=self._transport,
        ) as client:
            response = client.get(url)
            # 非 2xx → httpx.HTTPStatusError
            response.raise_for_status()
            return response.content