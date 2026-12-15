"""Dual-path (Direct vs System Proxy) per-host route racing with 24h persistent decisions."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from backend.network.cache import (
    DEFAULT_CACHE_TTL_SEC,
    DEFAULT_PROBE_TIMEOUT_SEC,
    SHORT_FALLBACK_CACHE_TTL_SEC,
    RouteCacheKey,
    RouteDecision,
    ensure_disk_cache_loaded,
    get_cached_route,
    get_inflight_probe,
    register_inflight_probe,
    store_cached_route,
)
from backend.network.system_proxy import (
    discover_system_proxy,
    is_local_or_lan_url,
    is_proxy_reachable,
)

logger = logging.getLogger("sniffcast.router")


async def _probe_http_path(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    proxy_url: str | None = None,
    timeout: float = DEFAULT_PROBE_TIMEOUT_SEC,
    follow_redirects: bool = True,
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
            follow_redirects=follow_redirects,
            trust_env=False,
            proxy=proxy_url,
            timeout=client_timeout,
        ) as client:
            req = client.build_request("GET", url, headers=req_headers)
            resp = await client.send(req, stream=True)
            try:
                elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
                upper = 300 if follow_redirects else 400
                ok = 200 <= resp.status_code < upper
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
    cache_key: RouteCacheKey,
    cache_ttl: float,
    probe_timeout: float,
    follow_redirects: bool = True,
) -> RouteDecision:
    if not await is_proxy_reachable(sys_proxy):
        logger.debug("System proxy %s is not reachable; using direct route for %s", sys_proxy, host)
        decision = RouteDecision(
            use_proxy=False,
            proxy_url=None,
            route="direct",
            reason="system_proxy_unreachable",
        )
        store_cached_route(
            cache_key,
            decision,
            ttl_sec=min(cache_ttl, SHORT_FALLBACK_CACHE_TTL_SEC),
        )
        return decision

    extra_kwargs: dict[str, Any] = {} if follow_redirects else {"follow_redirects": False}
    direct_task: asyncio.Task[tuple[bool, float | None, int | None]] = asyncio.create_task(
        _probe_http_path(
            url, headers=headers, proxy_url=None, timeout=probe_timeout, **extra_kwargs
        )
    )
    proxy_task: asyncio.Task[tuple[bool, float | None, int | None]] = asyncio.create_task(
        _probe_http_path(
            url, headers=headers, proxy_url=sys_proxy, timeout=probe_timeout, **extra_kwargs
        )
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
            direct_ok, direct_ms, direct_status = direct_task.result()
            proxy_ok, proxy_ms, _ = proxy_task.result()
        elif not prefer_direct:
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
        if direct_ok and (
            proxy_cancelled
            or not proxy_ok
            or (direct_ms is not None and proxy_ms is not None and direct_ms <= proxy_ms)
        ):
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

    if should_cache:
        store_cached_route(
            cache_key,
            decision,
            ttl_sec=cache_ttl,
            persist=(cache_ttl > SHORT_FALLBACK_CACHE_TTL_SEC),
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
    follow_redirects: bool = True,
) -> RouteDecision:
    """Choose between Direct and OS System Proxy for `url`, cached per (host, prefer_direct, sys_proxy)."""
    if is_local_or_lan_url(url):
        return RouteDecision(
            use_proxy=False,
            proxy_url=None,
            route="direct",
            reason="local_or_lan",
        )

    ensure_disk_cache_loaded()
    host = (urlparse(url).hostname or "").strip().lower()
    sys_proxy = discover_system_proxy()
    cache_key: RouteCacheKey = (host, bool(prefer_direct), sys_proxy)
    now = time.monotonic()

    if host and cache_ttl > 0:
        cached = get_cached_route(cache_key, now)
        if cached is not None:
            return cached

    if not sys_proxy:
        decision = RouteDecision(
            use_proxy=False,
            proxy_url=None,
            route="direct",
            reason="no_system_proxy",
        )
        store_cached_route(
            cache_key,
            decision,
            ttl_sec=min(cache_ttl, SHORT_FALLBACK_CACHE_TTL_SEC),
        )
        return decision

    loop = asyncio.get_running_loop()
    existing = get_inflight_probe(cache_key, loop)
    if existing is not None:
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
            follow_redirects=follow_redirects,
        )
    )
    register_inflight_probe(cache_key, task)
    return await asyncio.shield(task)
