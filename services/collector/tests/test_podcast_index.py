"""Podcast Index 客户端测试（离线：MockTransport；不访问真实 API，不输出秘密）。"""
import hashlib
import json

import httpx
import pytest

from services.collector.podcast_index import (
    ENV_BASE,
    ENV_KEY,
    ENV_SECRET,
    PodcastIndexClient,
    PodcastIndexConfig,
    PodcastIndexConfigError,
    PodcastIndexError,
    build_auth_headers,
)

SECRET_MARKER = "s3cr3t-marker-do-not-log"


def _config(**overrides):
    base = {
        "api_key": "test-key",
        "api_secret": "test-secret",
        "base_url": "https://api.example.invalid/api/1.0",
        "timeout": 5.0,
        "max_retries": 0,
    }
    base.update(overrides)
    return PodcastIndexConfig(**base)


# ---- 签名 ----

def test_build_auth_headers_signature():
    headers = build_auth_headers("key1", "secret1", date_seconds=1700000000)
    expected = hashlib.sha1(b"key1secret11700000000").hexdigest()
    assert headers["X-Auth-Key"] == "key1"
    assert headers["X-Auth-Date"] == "1700000000"
    assert headers["Authorization"] == expected
    assert "User-Agent" in headers


# ---- 配置加载 / 缺失凭据 ----

def test_config_from_env_requires_key_and_secret():
    with pytest.raises(PodcastIndexConfigError):
        PodcastIndexConfig.from_env({})
    with pytest.raises(PodcastIndexConfigError):
        PodcastIndexConfig.from_env({ENV_KEY: "k"})
    with pytest.raises(PodcastIndexConfigError):
        PodcastIndexConfig.from_env({ENV_SECRET: "s"})


def test_config_from_env_reads_values_and_default_base():
    cfg = PodcastIndexConfig.from_env({ENV_KEY: "k", ENV_SECRET: SECRET_MARKER})
    assert cfg.api_key == "k" and cfg.api_secret == SECRET_MARKER
    assert cfg.base_url.startswith("https://api.podcastindex.org")
    assert PodcastIndexConfig.from_env({ENV_KEY: "k", ENV_SECRET: "s", ENV_BASE: "https://x/y"}).base_url == "https://x/y"


def test_config_repr_and_errors_do_not_leak_secret():
    cfg = _config(api_secret=SECRET_MARKER)
    assert SECRET_MARKER not in repr(cfg)
    try:
        PodcastIndexConfig.from_env({})
    except PodcastIndexConfigError as exc:
        assert SECRET_MARKER not in str(exc)


# ---- 成功路径（MockTransport）----

def test_search_by_term_success_sends_signed_headers_and_parses():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        seen["auth"] = request.headers.get("Authorization")
        seen["key"] = request.headers.get("X-Auth-Key")
        return httpx.Response(200, json={"feeds": [{"id": 123, "title": "T"}]})

    client = PodcastIndexClient(_config(), transport=httpx.MockTransport(handler))
    feeds = client.search_by_term("python", max_results=5)
    assert feeds == [{"id": 123, "title": "T"}]
    assert seen["path"].endswith("/search/byterm")
    assert seen["query"] == {"q": "python", "max": "5"}
    assert seen["key"] == "test-key" and seen["auth"]


def test_podcast_by_feed_id_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert dict(request.url.params) == {"id": "42"}
        return httpx.Response(200, json={"feed": {"id": 42, "title": "Feed"}})

    client = PodcastIndexClient(_config(), transport=httpx.MockTransport(handler))
    assert client.podcast_by_feed_id(42) == {"id": 42, "title": "Feed"}


def test_search_empty_term_rejected():
    with pytest.raises(ValueError):
        PodcastIndexClient(_config()).search_by_term("   ")


# ---- HTTP / 超时错误 ----

@pytest.mark.parametrize("status", [401, 404, 500])
def test_http_error_raises(status):
    client = PodcastIndexClient(
        _config(), transport=httpx.MockTransport(lambda r: httpx.Response(status, json={}))
    )
    with pytest.raises(PodcastIndexError) as exc:
        client.search_by_term("x")
    assert str(status) in str(exc.value)


def test_timeout_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timeout", request=request)

    client = PodcastIndexClient(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(PodcastIndexError):
        client.search_by_term("x")


def test_invalid_json_raises():
    client = PodcastIndexClient(
        _config(), transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"not-json"))
    )
    with pytest.raises(PodcastIndexError):
        client.search_by_term("x")


# ---- 有界重试（仅网络/超时；默认 0 次）----

def test_retry_on_timeout_is_bounded_and_can_succeed():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.TimeoutException("first", request=request)
        return httpx.Response(200, json={"feeds": []})

    client = PodcastIndexClient(_config(max_retries=1), transport=httpx.MockTransport(handler))
    assert client.search_by_term("x") == []
    assert calls["n"] == 2  # 重试 1 次后成功


def test_no_retry_by_default_on_timeout():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.TimeoutException("t", request=request)

    client = PodcastIndexClient(_config(max_retries=0), transport=httpx.MockTransport(handler))
    with pytest.raises(PodcastIndexError):
        client.search_by_term("x")
    assert calls["n"] == 1  # 默认不重试


def test_status_error_not_retried_even_with_retries():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, json={})

    client = PodcastIndexClient(_config(max_retries=3), transport=httpx.MockTransport(handler))
    with pytest.raises(PodcastIndexError):
        client.search_by_term("x")
    assert calls["n"] == 1  # 状态码错误不重试