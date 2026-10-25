"""抓取器测试（httpx.MockTransport，离线，不访问真实外网）。"""
import httpx
import pytest

from services.collector.fetcher import FeedFetcher, HttpFeedFetcher


def test_fake_fetcher_satisfies_protocol():
    class _Fake:
        def fetch(self, url: str) -> bytes:
            return b"x"

    assert isinstance(_Fake(), FeedFetcher)


def test_http_fetcher_returns_body():
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"<rss/>"))
    fetcher = HttpFeedFetcher(transport=transport)
    assert fetcher.fetch("https://example.invalid/feed") == b"<rss/>"


def test_http_fetcher_raises_on_error_status():
    transport = httpx.MockTransport(lambda req: httpx.Response(503, content=b"x"))
    fetcher = HttpFeedFetcher(transport=transport)
    with pytest.raises(httpx.HTTPStatusError):
        fetcher.fetch("https://example.invalid/feed")


def test_http_fetcher_sends_user_agent():
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers.get("user-agent", "")
        return httpx.Response(200, content=b"ok")

    fetcher = HttpFeedFetcher(transport=httpx.MockTransport(handler))
    fetcher.fetch("https://example.invalid/feed")
    assert "PodcastArkCollector" in seen["ua"]