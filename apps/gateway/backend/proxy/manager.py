"""Anti-leech HTTP proxy session manager: pooled clients, route failover, and session registry."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
import secrets
import time
from urllib.parse import urljoin, urlparse

import httpx

from backend.core.config import config_manager
from backend.core.http import HLS_MIME_TYPE, guess_mime_type
from backend.network.cache import invalidate_http_route
from backend.network.router import select_http_route
from backend.network.system_proxy import is_local_or_lan_url
from backend.proxy.handlers.m3u8 import ProxyM3u8Mixin
from backend.proxy.handlers.media import ProxyMediaMixin
from backend.proxy.handlers.prefetch import ProxyPrefetchMixin
from backend.proxy.models import (
    CACHED_SEGMENT_TTL_SEC,
    PREFETCH_AHEAD_SEGMENTS,
    ROUTE_FAILOVER_STATUSES,
    TRANSIENT_RETRY_STATUSES,
    MediaHeadersModel,
    StreamSession,
    _detect_is_hls,
    _infer_media_ext,
    normalize_upstream_headers,
)
from backend.sniff.models import validate_public_http_url_async

logger = logging.getLogger("sniffcast.proxy")

_DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)
_POOL_LIMITS = httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=60.0)
_SENSITIVE_REDIRECT_HEADERS = frozenset({"cookie", "authorization"})


def _normalized_origin(url: str) -> tuple[str, str, int]:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if scheme == "https" else 80)
    return (scheme, host, port)


class ProxyManager(ProxyM3u8Mixin, ProxyMediaMixin, ProxyPrefetchMixin):
    """Manages short-ID anti-leech proxy sessions, HLS rewriting, prefetching, and Range streaming."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 6 * 3600.0,
        max_sessions: int = 128,
        prefetch_ahead: int = PREFETCH_AHEAD_SEGMENTS,
        prefetch_local: bool = False,
        allow_local_urls: bool = False,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self.allow_local_urls = bool(allow_local_urls)
        self._prefetch_ahead = max(0, int(prefetch_ahead))
        self._prefetch_local = bool(prefetch_local)
        self._sessions: dict[str, StreamSession] = {}
        self._public_client: httpx.AsyncClient | None = None
        self._public_loop_id: int | None = None
        self._local_client: httpx.AsyncClient | None = None
        self._local_loop_id: int | None = None
        self._proxy_clients: dict[str, tuple[int, httpx.AsyncClient]] = {}

    def _get_pooled_client(
        self,
        target_url: str,
        *,
        proxy_url: str | None = None,
    ) -> httpx.AsyncClient:
        """Return a reusable keep-alive httpx.AsyncClient bound to the current event loop."""
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = 0

        def _new(proxy: str | None = None) -> httpx.AsyncClient:
            return httpx.AsyncClient(
                follow_redirects=False,
                timeout=_DEFAULT_TIMEOUT,
                limits=_POOL_LIMITS,
                trust_env=False,
                proxy=proxy,
            )

        if is_local_or_lan_url(target_url):
            if self._local_client is None or self._local_client.is_closed or self._local_loop_id != loop_id:
                self._local_client = _new()
                self._local_loop_id = loop_id
            return self._local_client

        if proxy_url:
            cached = self._proxy_clients.get(proxy_url)
            if cached is not None and cached[0] == loop_id and not cached[1].is_closed:
                return cached[1]
            new_client = _new(proxy_url)
            self._proxy_clients[proxy_url] = (loop_id, new_client)
            return new_client

        if self._public_client is None or self._public_client.is_closed or self._public_loop_id != loop_id:
            self._public_client = _new()
            self._public_loop_id = loop_id
        return self._public_client

    async def aclose(self) -> None:
        """Close all pooled HTTP clients and cancel prefetch tasks cleanly on gateway shutdown."""
        for sess in list(self._sessions.values()):
            sess.clear_prefetch_state()
        clients = [self._public_client, self._local_client, *(c for _, c in self._proxy_clients.values())]
        self._public_client = None
        self._local_client = None
        self._proxy_clients.clear()
        for client in clients:
            if client is not None and not client.is_closed:
                try:
                    await client.aclose()
                except Exception:
                    pass

    def _build_client(
        self,
        target_url: str,
        *,
        timeout: float | None = None,
        proxy_url: str | None = None,
    ) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(timeout) if timeout is not None else _DEFAULT_TIMEOUT,
            trust_env=False,
            proxy=None if is_local_or_lan_url(target_url) else proxy_url,
        )

    async def _resolve_session_proxy(
        self,
        session: StreamSession,
        target_url: str | None = None,
    ) -> str | None:
        url = target_url or session.upstream_url
        if is_local_or_lan_url(url):
            return None
        decision = await select_http_route(url, headers=session.headers, prefer_direct=True)
        resolved = decision.proxy_url if decision.use_proxy else None
        session.proxy_url = resolved
        return resolved

    async def _send_with_redirects(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        headers: dict[str, str],
        *,
        stream: bool = False,
        max_redirects: int = 10,
    ) -> httpx.Response:
        """Follow HTTP redirects with SSRF validation and cross-origin sensitive header stripping."""
        current_url = url
        current_method = method
        current_headers = dict(headers)
        for _ in range(max_redirects + 1):
            req = client.build_request(current_method, current_url, headers=current_headers)
            resp = await client.send(req, stream=stream)
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if location:
                    prev_url = str(resp.url)
                    next_url = urljoin(prev_url, location)
                    await resp.aclose()
                    next_url = await validate_public_http_url_async(
                        next_url, allow_local_urls=self.allow_local_urls
                    )
                    if _normalized_origin(prev_url) != _normalized_origin(next_url):
                        current_headers = {
                            k: v
                            for k, v in current_headers.items()
                            if k.lower() not in _SENSITIVE_REDIRECT_HEADERS
                        }
                    if resp.status_code == 303 and current_method not in ("GET", "HEAD"):
                        current_method = "GET"
                    current_url = next_url
                    continue
            return resp
        raise httpx.TooManyRedirects(f"Exceeded {max_redirects} redirects for {url}")

    async def _send_with_route_failover(
        self,
        session: StreamSession,
        target_url: str,
        headers: dict[str, str],
    ) -> httpx.Response:
        """Stream GET with one retry: on 403/5xx or transport errors invalidate the cached
        route (AGENTS.md 24h route cache), re-race direct vs proxy, and retry once.

        Raises the final httpx.HTTPError if both attempts fail at the transport layer.
        """
        route_proxy = await self._resolve_session_proxy(session, target_url)
        client = self._get_pooled_client(target_url, proxy_url=route_proxy)
        for attempt in range(2):
            last = attempt == 1
            try:
                resp = await self._send_with_redirects(client, "GET", target_url, headers, stream=True)
            except httpx.HTTPError:
                if last:
                    raise
                if invalidate_http_route(target_url, prefer_direct=True) > 0:
                    route_proxy = await self._resolve_session_proxy(session, target_url)
                    client = self._get_pooled_client(target_url, proxy_url=route_proxy)
                await asyncio.sleep(0.08)
                continue
            if last or resp.status_code not in ROUTE_FAILOVER_STATUSES:
                return resp
            route_switched = False
            if invalidate_http_route(target_url, prefer_direct=True) > 0:
                new_proxy = await self._resolve_session_proxy(session, target_url)
                if new_proxy != route_proxy:
                    route_proxy = new_proxy
                    client = self._get_pooled_client(target_url, proxy_url=route_proxy)
                    route_switched = True
            if resp.status_code not in TRANSIENT_RETRY_STATUSES and not route_switched:
                return resp
            await resp.aclose()
            await asyncio.sleep(0.08)
        raise AssertionError("unreachable")  # pragma: no cover

    def prune_sessions(self, now: float | None = None) -> int:
        """Remove expired sessions and enforce max session cap."""
        ts = time.time() if now is None else now
        expired = [sid for sid, sess in self._sessions.items() if (ts - sess.created_at) > self.ttl_seconds]
        overflow = len(self._sessions) - len(expired) - self.max_sessions
        if overflow > 0:
            alive = sorted(
                (s for sid, s in self._sessions.items() if sid not in expired), key=lambda s: s.created_at
            )
            expired.extend(s.stream_id for s in alive[:overflow])
        for sid in expired:
            evicted = self._sessions.pop(sid, None)
            if evicted is not None:
                evicted.clear_prefetch_state()
        for sess in self._sessions.values():
            if (ts - sess.last_accessed) > CACHED_SEGMENT_TTL_SEC:
                sess.clear_prefetch_state()
        return len(expired)

    def clear_sessions(self) -> None:
        for sess in list(self._sessions.values()):
            sess.clear_prefetch_state()
        self._sessions.clear()

    def build_stream_url(self, session: StreamSession, base_url: str | None = None) -> str:
        base = (base_url or config_manager.config.base_url()).rstrip("/")
        if session.is_hls:
            return f"{base}/proxy/{session.stream_id}/index.m3u8"
        return f"{base}/proxy/{session.stream_id}/media.{session.ext}"

    def register_stream_session(
        self,
        url: str,
        headers: Mapping[str, str | None] | MediaHeadersModel | None = None,
        format: str | None = None,
        mime_type: str | None = None,
        title: str = "",
        base_url: str | None = None,
        cached_manifest: str | None = None,
    ) -> tuple[StreamSession, str]:
        """Register an upstream stream and return (StreamSession, lan_proxy_url)."""
        self.prune_sessions()
        clean_url = url.strip()
        if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            raise ValueError("Upstream URL must start with http:// or https://")

        is_hls = _detect_is_hls(clean_url, format, mime_type)
        ext = "m3u8" if is_hls else _infer_media_ext(clean_url, format, mime_type)
        resolved_fmt = "hls" if is_hls else (format or ext or "other").strip().lower()
        resolved_mime = HLS_MIME_TYPE if is_hls and not mime_type else (mime_type or guess_mime_type(clean_url))

        stream_id = secrets.token_hex(5)
        while stream_id in self._sessions:
            stream_id = secrets.token_hex(5)

        cleaned_manifest = cached_manifest.strip() if cached_manifest and cached_manifest.strip() else None
        session = StreamSession(
            stream_id=stream_id,
            upstream_url=clean_url,
            headers=normalize_upstream_headers(headers),
            format=resolved_fmt,
            mime_type=resolved_mime,
            title=title,
            ext=ext,
            is_hls=is_hls,
            cached_manifest=cleaned_manifest,
            cached_manifest_url=clean_url if cleaned_manifest else "",
            cached_manifest_at=time.time() if cleaned_manifest else 0.0,
        )
        self._sessions[stream_id] = session
        return session, self.build_stream_url(session, base_url=base_url)

    def register_stream(
        self,
        url: str,
        headers: Mapping[str, str | None] | MediaHeadersModel | None = None,
        format: str | None = None,
        mime_type: str | None = None,
        title: str = "",
        base_url: str | None = None,
    ) -> str:
        """Register an upstream stream and return its short LAN proxy URL."""
        _, proxy_url = self.register_stream_session(
            url=url, headers=headers, format=format, mime_type=mime_type, title=title, base_url=base_url
        )
        return proxy_url

    def get_session(self, stream_id: str) -> StreamSession | None:
        self.prune_sessions()
        session = self._sessions.get(stream_id)
        if session is not None:
            session.last_accessed = time.time()
        return session


proxy_manager = ProxyManager()


def get_proxy_manager() -> ProxyManager:
    """FastAPI dependency returning the process-wide ProxyManager (patchable in tests)."""
    return proxy_manager
