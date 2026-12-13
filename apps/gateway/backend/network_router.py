"""Auto system-proxy discovery and dual-path (Direct vs System Proxy) route racing."""

from __future__ import annotations

import asyncio
import logging
import sys
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

import httpx

from backend.proxy_utils import (
    DEFAULT_TCP_CHECK_TIMEOUT_SEC,
    is_local_or_lan_url,
    is_proxy_reachable,
    normalize_proxy_server,
)

logger = logging.getLogger("sniffcast.router")

DEFAULT_CACHE_TTL_SEC = 300.0
SHORT_FALLBACK_CACHE_TTL_SEC = 30.0
DEFAULT_PROBE_TIMEOUT_SEC = 2.5


@dataclass(frozen=True)
class RouteDecision:
    use_proxy: bool
    proxy_url: str | None
    route: Literal["direct", "proxy"]
    reason: str
    direct_ms: float | None = None
    proxy_ms: float | None = None


@dataclass
class _CacheEntry:
    decision: RouteDecision
    expires_at: float


_RouteCacheKey = tuple[str, bool, str | None]
_route_cache: dict[_RouteCacheKey, _CacheEntry] = {}
_inflight_probes: dict[_RouteCacheKey, asyncio.Task[RouteDecision]] = {}


def clear_route_cache() -> None:
    """Clear the host-level route decision cache and inflight map (for tests/resets)."""
    _route_cache.clear()
    _inflight_probes.clear()


def _read_windows_system_proxy() -> tuple[bool, str | None]:
    """Read Windows Internet Settings registry proxy.

    Returns (registry_read_ok, normalized_proxy_or_none).
    When ProxyEnable == 0, returns (True, None) so disabled Windows proxies stay off.
    """
    if sys.platform != "win32":
        return False, None
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            try:
                enabled_val, _ = winreg.QueryValueEx(key, "ProxyEnable")
            except OSError:
                return True, None
            if int(enabled_val) != 1:
                return True, None
            try:
                server_val, _ = winreg.QueryValueEx(key, "ProxyServer")
            except OSError:
                return True, None
            return True, normalize_proxy_server(str(server_val))
    except Exception:
        return False, None


def discover_system_proxy() -> str | None:
    """Detect the active OS system proxy URL, or None if no system proxy is enabled.

    Strictly respects user setup: if no OS system proxy is active (e.g. pure direct
    or transparent TUN mode), returns None and applies zero proxy overrides.
    """
    if sys.platform == "win32":
        ok, reg_proxy = _read_windows_system_proxy()
        if ok:
            return reg_proxy

    try:
        proxies = urllib.request.getproxies()
    except Exception:
        proxies = {}

    for key in ("http", "https", "all"):
        candidate = proxies.get(key)
        normalized = normalize_proxy_server(candidate)
        if normalized:
            return normalized
    return None


async def _probe_http_path(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    proxy_url: str | None = None,
    timeout: float = DEFAULT_PROBE_TIMEOUT_SEC,
) -> tuple[bool, float | None, int | None]:
    """Probe a single path (direct or proxy) measuring TTFB until headers arrive."""
    req_headers: dict[str, str] = {"Accept-Encoding": "identity"}
    if headers:
        for k, v in headers.items():
            if v is not None and k.lower() not in ("host", "content-length", "accept-encoding", "range"):
                req_headers[k] = str(v)

    if "generate_204" not in urlparse(url).path.lower():
        req_headers["Range"] = "bytes=0-65535"

    client_timeout = httpx.Timeout(connect=timeout, read=timeout, write=timeout, pool=timeout)
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            trust_env=False,
            proxy=proxy_url,
            timeout=client_timeout,
        ) as client:
            req = client.build_request("GET", url, headers=req_headers)
            resp = await client.send(req, stream=True)
            try:
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
                ok = 200 <= resp.status_code < 300
                return ok, (elapsed_ms if ok else None), resp.status_code
            finally:
                await resp.aclose()
    except Exception:
        return False, None, None


async def _cancel_tasks(tasks: set[asyncio.Task[Any]]) -> None:
    pending = [t for t in tasks if not t.done()]
    for t in pending:
        t.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def _race_and_decide(
    url: str,
    *,
    host: str,
    sys_proxy: str,
    headers: dict[str, str] | None,
    prefer_direct: bool,
    cache_key: _RouteCacheKey,
    cache_ttl: float,
    probe_timeout: float,
) -> RouteDecision:
    now = time.monotonic()
    if not await is_proxy_reachable(sys_proxy):
        logger.debug("System proxy %s is not reachable; using direct route for %s", sys_proxy, host)
        decision = RouteDecision(
            use_proxy=False,
            proxy_url=None,
            route="direct",
            reason="system_proxy_unreachable",
        )
        if host and cache_ttl > 0:
            _route_cache[cache_key] = _CacheEntry(
                decision=decision,
                expires_at=now + min(cache_ttl, SHORT_FALLBACK_CACHE_TTL_SEC),
            )
        return decision

    direct_task: asyncio.Task[tuple[bool, float | None, int | None]] = asyncio.create_task(
        _probe_http_path(url, headers=headers, proxy_url=None, timeout=probe_timeout)
    )
    proxy_task: asyncio.Task[tuple[bool, float | None, int | None]] = asyncio.create_task(
        _probe_http_path(url, headers=headers, proxy_url=sys_proxy, timeout=probe_timeout)
    )

    direct_ok = False
    direct_ms: float | None = None
    direct_status: int | None = None
    proxy_ok = False
    proxy_ms: float | None = None
    proxy_cancelled = False
    direct_cancelled = False

    try:
        done, pending = await asyncio.wait(
            {direct_task, proxy_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if not pending:
            # Both probes completed in the same tick; inspect both results.
            direct_ok, direct_ms, direct_status = direct_task.result()
            proxy_ok, proxy_ms, _ = proxy_task.result()
        elif not prefer_direct:
            # Fastest 2xx/204 wins immediately; cancel pending loser without waiting.
            if direct_task in done:
                direct_ok, direct_ms, direct_status = direct_task.result()
                if direct_ok:
                    proxy_cancelled = True
                    await _cancel_tasks(pending)
                else:
                    await asyncio.wait(pending)
                    proxy_ok, proxy_ms, _ = proxy_task.result()
            else:
                proxy_ok, proxy_ms, _ = proxy_task.result()
                if proxy_ok:
                    direct_cancelled = True
                    await _cancel_tasks(pending)
                else:
                    await asyncio.wait(pending)
                    direct_ok, direct_ms, direct_status = direct_task.result()
        else:
            # prefer_direct=True: if direct finishes first with 2xx/206 and <= 800ms, cancel proxy immediately.
            if direct_task in done:
                direct_ok, direct_ms, direct_status = direct_task.result()
                if direct_ok and direct_ms is not None and direct_ms <= 800.0:
                    proxy_cancelled = True
                    await _cancel_tasks(pending)
                else:
                    await asyncio.wait(pending)
                    proxy_ok, proxy_ms, _ = proxy_task.result()
            else:
                proxy_ok, proxy_ms, _ = proxy_task.result()
                await asyncio.wait(pending)
                direct_ok, direct_ms, direct_status = direct_task.result()
    finally:
        await _cancel_tasks({direct_task, proxy_task})

    should_cache = True
    if prefer_direct:
        if direct_ok and (
            proxy_cancelled
            or not proxy_ok
            or proxy_ms is None
            or (direct_ms is not None and (direct_ms <= 800.0 or direct_ms <= proxy_ms * 1.8))
        ):
            reason = "direct_preferred_fast" if (proxy_cancelled or proxy_ok) else "direct_only_ok"
            decision = RouteDecision(
                use_proxy=False,
                proxy_url=None,
                route="direct",
                reason=reason,
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )
        elif proxy_ok:
            reason = (
                f"direct_failed_http_{direct_status}_fallback_proxy"
                if (not direct_ok and direct_status is not None)
                else ("direct_failed_fallback_proxy" if not direct_ok else "proxy_significantly_faster")
            )
            decision = RouteDecision(
                use_proxy=True,
                proxy_url=sys_proxy,
                route="proxy",
                reason=reason,
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )
        else:
            should_cache = False
            decision = RouteDecision(
                use_proxy=False,
                proxy_url=None,
                route="direct",
                reason="both_probes_failed_default_direct",
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )
    else:
        if direct_ok and (proxy_cancelled or not proxy_ok or (direct_ms is not None and proxy_ms is not None and direct_ms <= proxy_ms)):
            reason = "direct_faster" if (proxy_cancelled or proxy_ok) else "direct_only_ok"
            decision = RouteDecision(
                use_proxy=False,
                proxy_url=None,
                route="direct",
                reason=reason,
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )
        elif proxy_ok:
            reason = "proxy_faster" if (direct_cancelled or direct_ok) else "proxy_only_ok"
            decision = RouteDecision(
                use_proxy=True,
                proxy_url=sys_proxy,
                route="proxy",
                reason=reason,
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )
        else:
            should_cache = False
            decision = RouteDecision(
                use_proxy=True,
                proxy_url=sys_proxy,
                route="proxy",
                reason="both_probes_failed_fallback_proxy",
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )

    if host and cache_ttl > 0 and should_cache:
        _route_cache[cache_key] = _CacheEntry(
            decision=decision,
            expires_at=time.monotonic() + cache_ttl,
        )

    logger.info(
        "Route selected for %s (prefer_direct=%s): %s (%s) | direct=%sms proxy=%sms",
        host or url[:60],
        prefer_direct,
        decision.route,
        decision.reason,
        decision.direct_ms,
        decision.proxy_ms,
    )
    return decision


async def select_http_route(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    prefer_direct: bool = True,
    cache_ttl: float = DEFAULT_CACHE_TTL_SEC,
    probe_timeout: float = DEFAULT_PROBE_TIMEOUT_SEC,
) -> RouteDecision:
    """Choose between Direct and OS System Proxy for `url`, cached per (host, prefer_direct, sys_proxy)."""
    if is_local_or_lan_url(url):
        return RouteDecision(
            use_proxy=False,
            proxy_url=None,
            route="direct",
            reason="local_or_lan",
        )

    host = (urlparse(url).hostname or "").strip().lower()
    sys_proxy = discover_system_proxy()
    cache_key: _RouteCacheKey = (host, bool(prefer_direct), sys_proxy)
    now = time.monotonic()

    if host and cache_ttl > 0:
        cached = _route_cache.get(cache_key)
        if cached is not None and now < cached.expires_at:
            return cached.decision

    if not sys_proxy:
        decision = RouteDecision(
            use_proxy=False,
            proxy_url=None,
            route="direct",
            reason="no_system_proxy",
        )
        if host and cache_ttl > 0:
            _route_cache[cache_key] = _CacheEntry(
                decision=decision,
                expires_at=now + min(cache_ttl, SHORT_FALLBACK_CACHE_TTL_SEC),
            )
        return decision

    loop = asyncio.get_running_loop()
    existing = _inflight_probes.get(cache_key)
    if existing is not None and not existing.done() and existing.get_loop() is loop:
        return await asyncio.shield(existing)

    task = asyncio.create_task(
        _race_and_decide(
            url,
            host=host,
            sys_proxy=sys_proxy,
            headers=headers,
            prefer_direct=prefer_direct,
            cache_key=cache_key,
            cache_ttl=cache_ttl,
            probe_timeout=probe_timeout,
        )
    )
    _inflight_probes[cache_key] = task

    def _cleanup(_t: asyncio.Task[RouteDecision]) -> None:
        if _inflight_probes.get(cache_key) is _t:
            _inflight_probes.pop(cache_key, None)

    task.add_done_callback(_cleanup)
    return await asyncio.shield(task)
