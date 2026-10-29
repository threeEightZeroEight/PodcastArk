"""URL 安全校验（OP-019）：仅允许可路由的 **HTTP/HTTPS 公网**目标。

用于下载**每一跳**（含重定向目标）校验；拒绝：
- 非 `http/https` 协议；
- 异常端口（默认仅允许未指定、`80`、`443`）；
- 解析到 **环回 / 私有 / 链路本地 / 保留 / 组播 / 未指定 / CGNAT(100.64.0.0/10)** 的主机。

**残余风险（如实说明）**：DNS 解析与真正连接之间存在 TOCTOU（DNS 重绑定）。本模块通过
"对每一跳重新解析并校验**全部** A/AAAA 地址"降低风险，但**未**采用 IP pinning，
无法完全消除重绑定；如需更强保证，需在连接层固定解析结果（后续可评估）。
"""
from __future__ import annotations

import ipaddress
import socket
from typing import Iterable, Optional, Tuple
from urllib.parse import SplitResult, urlsplit

DEFAULT_ALLOWED_PORTS: Tuple[Optional[int], ...] = (None, 80, 443)
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


class UnsafeUrlError(ValueError):
    """URL 不安全或不受支持（确定性拒绝，不应重试）。"""


def is_public_address(address: str) -> bool:
    """IP 是否属于可路由公网（保守：任一非公网类别即 False）。"""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT:
        return False
    return True


def resolve_addresses(host: str, port: int) -> Tuple[str, ...]:
    """解析主机全部地址（去重）。失败抛 `UnsafeUrlError`。"""
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise UnsafeUrlError(f"无法解析主机：{type(exc).__name__}") from exc
    return tuple({info[4][0] for info in infos})


def assert_safe_url(
    url: str,
    *,
    allowed_ports: Iterable[Optional[int]] = DEFAULT_ALLOWED_PORTS,
    resolver=resolve_addresses,
    allow_non_public: bool = False,
) -> SplitResult:
    """校验 URL 协议/端口/解析地址；不安全则抛 `UnsafeUrlError`。返回解析结果。

    `allow_non_public=True`（默认 False）→ **跳过** IP 公网校验，仅校验协议与端口；
    仅用于**本机代理 fake-IP（如 198.18.0.0/15）**等已知开发环境，生产默认严格拒绝。
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeUrlError(f"不支持的协议：{parts.scheme!r}")
    host = parts.hostname
    if not host:
        raise UnsafeUrlError("URL 缺少主机名")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError("URL 端口非法") from exc
    if port not in tuple(allowed_ports):
        raise UnsafeUrlError(f"端口不受支持：{port}")
    if allow_non_public:
        return parts
    effective_port = port if port is not None else (443 if parts.scheme == "https" else 80)
    addresses = resolver(host, effective_port)
    if not addresses:
        raise UnsafeUrlError("主机未解析到任何地址")
    for address in addresses:
        if not is_public_address(address):
            raise UnsafeUrlError(f"目标解析到非公网地址：{address}")
    return parts