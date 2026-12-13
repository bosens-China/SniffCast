"""Proxy URL normalization, LAN detection, and TCP reachability helpers."""

from __future__ import annotations

import asyncio
import ipaddress
from urllib.parse import urlparse

DEFAULT_TCP_CHECK_TIMEOUT_SEC = 0.25

_ALLOWED_PROXY_SCHEMES = frozenset({"http", "https"})
_UNSUPPORTED_PROXY_SCHEMES = frozenset(
    {"socks", "socks4", "socks4a", "socks5", "socks5h"}
)


def is_local_or_lan_url(url: str) -> bool:
    """Return True for loopback, private LAN, or link-local hosts (never proxied)."""
    host = (urlparse(url).hostname or "").strip().lower()
    if not host:
        return False
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def normalize_proxy_server(raw: str | None) -> str | None:
    """Normalize OS HTTP/HTTPS proxy strings into a clean URL; reject unsupported SOCKS schemes."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None

    chosen: str | None = None
    if "=" in text and (";" in text or "://" not in text):
        parts: dict[str, str] = {}
        for segment in text.split(";"):
            seg = segment.strip()
            if not seg or "=" not in seg:
                continue
            scheme, addr = seg.split("=", 1)
            scheme_l = scheme.strip().lower()
            addr_s = addr.strip()
            if addr_s:
                parts[scheme_l] = addr_s
        if "http" in parts:
            chosen = parts["http"]
            if "://" not in chosen:
                chosen = f"http://{chosen}"
        elif "https" in parts:
            chosen = parts["https"]
            if "://" not in chosen:
                chosen = f"http://{chosen}"
        else:
            return None
    else:
        chosen = text
        if "://" not in chosen:
            chosen = f"http://{chosen}"

    if not chosen:
        return None

    try:
        parsed = urlparse(chosen)
        port = parsed.port
    except ValueError:
        return None

    scheme = (parsed.scheme or "").lower()
    if scheme in _UNSUPPORTED_PROXY_SCHEMES or scheme not in _ALLOWED_PROXY_SCHEMES:
        return None

    host = parsed.hostname
    if not host or port is None:
        return None

    host_str = (
        f"[{host}]"
        if (":" in host and not (host.startswith("[") and host.endswith("]")))
        else host
    )
    return f"{scheme}://{host_str}:{port}"


async def is_proxy_reachable(
    proxy_url: str,
    *,
    timeout: float = DEFAULT_TCP_CHECK_TIMEOUT_SEC,
) -> bool:
    """Fast TCP reachability probe (~250ms) to ignore stale/dead OS proxy entries."""
    parsed = urlparse(proxy_url)
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return False
    writer: asyncio.StreamWriter | None = None
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout,
        )
        return True
    except Exception:
        return False
    finally:
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
