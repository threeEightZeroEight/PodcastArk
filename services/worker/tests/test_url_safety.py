"""URL 安全校验测试（离线：注入解析器，不做真实 DNS/网络）。"""
import pytest

from services.worker.url_safety import (
    UnsafeUrlError,
    assert_safe_url,
    is_public_address,
)


def _resolver(*addresses):
    return lambda host, port: addresses


@pytest.mark.parametrize(
    "address,public",
    [
        ("93.184.216.34", True),
        ("8.8.8.8", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("192.168.1.10", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),  # CGNAT
        ("0.0.0.0", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("not-an-ip", False),
    ],
)
def test_is_public_address(address, public):
    assert is_public_address(address) is public


def test_rejects_non_http_scheme():
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("ftp://example.com/a.mp3", resolver=_resolver("93.184.216.34"))
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("file:///a.mp3", resolver=_resolver("93.184.216.34"))


def test_rejects_disallowed_port():
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("https://example.com:22/a.mp3", resolver=_resolver("93.184.216.34"))
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("https://example.com:8080/a.mp3", resolver=_resolver("93.184.216.34"))


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1"])
def test_rejects_non_public_resolved_address(address):
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("http://internal.example/a.mp3", resolver=_resolver(address))


def test_rejects_when_any_resolved_address_is_non_public():
    # 解析到多个地址时，任一为内网即拒绝（保守）
    with pytest.raises(UnsafeUrlError):
        assert_safe_url(
            "http://mixed.example/a.mp3", resolver=_resolver("93.184.216.34", "10.0.0.5")
        )


def test_accepts_public_http_and_https():
    assert assert_safe_url("http://example.com/a.mp3", resolver=_resolver("93.184.216.34"))
    assert assert_safe_url("https://cdn.example/a.mp3", resolver=_resolver("93.184.216.34"))


def test_explicit_ports_80_443_allowed():
    assert_safe_url("http://example.com:80/a.mp3", resolver=_resolver("93.184.216.34"))
    assert_safe_url("https://example.com:443/a.mp3", resolver=_resolver("93.184.216.34"))


def test_missing_host_rejected():
    with pytest.raises(UnsafeUrlError):
        assert_safe_url("http:///a.mp3", resolver=_resolver("93.184.216.34"))


def test_resolution_failure_rejected():
    def boom(host, port):
        raise UnsafeUrlError("无法解析主机")

    with pytest.raises(UnsafeUrlError):
        assert_safe_url("http://nope.invalid/a.mp3", resolver=boom)