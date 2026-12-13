"""Persistent 24-hour per-host HTTP route decision cache and inflight probe registry."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
import time
from typing import Any, Literal
from urllib.parse import urlparse

from backend.core.storage import DATA_DIR, read_json, write_json_atomic

logger = logging.getLogger("sniffcast.router")

DEFAULT_CACHE_TTL_SEC = 86400.0  # 24 hours per host
SHORT_FALLBACK_CACHE_TTL_SEC = 30.0
DEFAULT_PROBE_TIMEOUT_SEC = 2.5
DEFAULT_ROUTE_CACHE_FILE = DATA_DIR / "route_cache.json"
_TEST_HOST_SUFFIXES = (".example.com", ".example.org", ".example.net", ".invalid", ".test")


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
    expires_epoch: float = 0.0
    persistable: bool = False


RouteCacheKey = tuple[str, bool, str | None]
_route_cache: dict[RouteCacheKey, _CacheEntry] = {}
_inflight_probes: dict[RouteCacheKey, asyncio.Task[RouteDecision]] = {}
_route_cache_file: Path | None = DEFAULT_ROUTE_CACHE_FILE
_custom_cache_file_active = False
_disk_loaded = False


def _should_persist_host(host: str) -> bool:
    if not host:
        return False
    if _custom_cache_file_active:
        return True
    if host in ("example.com", "example.org", "example.net", "testserver"):
        return False
    return not host.endswith(_TEST_HOST_SUFFIXES)


def configure_route_cache_file(path: Path | None) -> None:
    """Override the persistent route cache file path (or pass None to disable disk I/O)."""
    global _route_cache_file, _custom_cache_file_active, _disk_loaded
    _route_cache_file = path
    _custom_cache_file_active = path is not None and path != DEFAULT_ROUTE_CACHE_FILE
    _disk_loaded = False


def ensure_disk_cache_loaded() -> None:
    global _disk_loaded
    if _disk_loaded:
        return
    _disk_loaded = True
    if _route_cache_file is None or not _route_cache_file.exists():
        return
    try:
        raw = read_json(_route_cache_file, None)
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, list):
            return
        now_epoch = time.time()
        now_mono = time.monotonic()
        loaded = 0
        for item in entries:
            if not isinstance(item, dict):
                continue
            host = str(item.get("host") or "").strip().lower()
            prefer_direct = bool(item.get("prefer_direct", True))
            sys_proxy_raw = item.get("sys_proxy")
            sys_proxy = (
                str(sys_proxy_raw).strip()
                if isinstance(sys_proxy_raw, str) and sys_proxy_raw.strip()
                else None
            )
            expires_epoch = float(item.get("expires_epoch") or 0.0)
            remaining = expires_epoch - now_epoch
            if not host or remaining <= 0.0:
                continue
            route_val = str(item.get("route") or "direct")
            if route_val not in ("direct", "proxy"):
                continue
            route_lit: Literal["direct", "proxy"] = "proxy" if route_val == "proxy" else "direct"
            use_proxy = bool(item.get("use_proxy")) and route_lit == "proxy"
            proxy_url_raw = item.get("proxy_url")
            proxy_url = (
                str(proxy_url_raw).strip()
                if (use_proxy and isinstance(proxy_url_raw, str) and proxy_url_raw.strip())
                else None
            )
            direct_ms = (
                float(item["direct_ms"])
                if isinstance(item.get("direct_ms"), (int, float))
                else None
            )
            proxy_ms = (
                float(item["proxy_ms"])
                if isinstance(item.get("proxy_ms"), (int, float))
                else None
            )
            decision = RouteDecision(
                use_proxy=use_proxy,
                proxy_url=proxy_url,
                route=route_lit,
                reason=str(item.get("reason") or "restored_from_disk"),
                direct_ms=direct_ms,
                proxy_ms=proxy_ms,
            )
            key: RouteCacheKey = (host, prefer_direct, sys_proxy)
            if key not in _route_cache:
                _route_cache[key] = _CacheEntry(
                    decision=decision,
                    expires_at=now_mono + remaining,
                    expires_epoch=expires_epoch,
                    persistable=True,
                )
                loaded += 1
        if loaded:
            logger.debug("Loaded %d persistent route decision(s) from %s", loaded, _route_cache_file)
    except Exception as exc:
        logger.debug("Skipped loading route cache from %s: %s", _route_cache_file, exc)


def _save_disk_cache() -> None:
    if _route_cache_file is None:
        return
    now_epoch = time.time()
    now_mono = time.monotonic()
    serialized: list[dict[str, Any]] = []
    for (host, prefer_direct, sys_proxy), entry in list(_route_cache.items()):
        if not entry.persistable or not _should_persist_host(host):
            continue
        if now_mono >= entry.expires_at or (entry.expires_epoch > 0 and now_epoch >= entry.expires_epoch):
            continue
        exp_epoch = (
            entry.expires_epoch
            if entry.expires_epoch > 0
            else (now_epoch + (entry.expires_at - now_mono))
        )
        serialized.append(
            {
                "host": host,
                "prefer_direct": prefer_direct,
                "sys_proxy": sys_proxy,
                "use_proxy": entry.decision.use_proxy,
                "proxy_url": entry.decision.proxy_url,
                "route": entry.decision.route,
                "reason": entry.decision.reason,
                "direct_ms": entry.decision.direct_ms,
                "proxy_ms": entry.decision.proxy_ms,
                "expires_epoch": round(exp_epoch, 3),
            }
        )
    try:
        write_json_atomic(_route_cache_file, {"version": 1, "entries": serialized})
    except OSError as exc:
        logger.debug("Failed to persist route cache to %s: %s", _route_cache_file, exc)


def get_cached_route(cache_key: RouteCacheKey, now_mono: float) -> RouteDecision | None:
    cached = _route_cache.get(cache_key)
    if cached is not None and now_mono < cached.expires_at:
        return cached.decision
    return None


def store_cached_route(
    cache_key: RouteCacheKey,
    decision: RouteDecision,
    *,
    ttl_sec: float,
    persist: bool = False,
) -> None:
    host = cache_key[0]
    if not host or ttl_sec <= 0:
        return
    _route_cache[cache_key] = _CacheEntry(
        decision=decision,
        expires_at=time.monotonic() + ttl_sec,
        expires_epoch=(time.time() + ttl_sec) if persist else 0.0,
        persistable=persist,
    )
    if persist and _should_persist_host(host):
        _save_disk_cache()


def clear_route_cache(*, clear_disk: bool = False) -> None:
    """Clear the host-level route decision cache and inflight map (for tests/resets)."""
    global _disk_loaded
    _route_cache.clear()
    _inflight_probes.clear()
    _disk_loaded = True
    if clear_disk and _route_cache_file is not None:
        try:
            _route_cache_file.unlink(missing_ok=True)
        except OSError:
            pass


def invalidate_http_route(url: str, *, prefer_direct: bool | None = None) -> int:
    """Invalidate cached route decision(s) for `url`'s host so the next call immediately re-probes."""
    ensure_disk_cache_loaded()
    host = (urlparse(url).hostname or "").strip().lower()
    if not host:
        return 0
    removed = 0
    persisted_changed = False
    for key in list(_route_cache.keys()):
        k_host, k_pref, _ = key
        if k_host == host and (prefer_direct is None or k_pref == bool(prefer_direct)):
            entry = _route_cache.pop(key, None)
            if entry is not None:
                removed += 1
                if entry.persistable and _should_persist_host(host):
                    persisted_changed = True
    if persisted_changed:
        _save_disk_cache()
    if removed:
        logger.info("Invalidated %d cached route(s) for %s; will re-probe on next request", removed, host)
    return removed


def get_inflight_probe(
    cache_key: RouteCacheKey,
    loop: asyncio.AbstractEventLoop,
) -> asyncio.Task[RouteDecision] | None:
    existing = _inflight_probes.get(cache_key)
    if existing is not None and not existing.done() and existing.get_loop() is loop:
        return existing
    return None


def register_inflight_probe(cache_key: RouteCacheKey, task: asyncio.Task[RouteDecision]) -> None:
    _inflight_probes[cache_key] = task

    def _cleanup(_t: asyncio.Task[RouteDecision]) -> None:
        if _inflight_probes.get(cache_key) is _t:
            _inflight_probes.pop(cache_key, None)

    task.add_done_callback(_cleanup)
