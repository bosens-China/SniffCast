"""Anti-leech HTTP proxy and recursive HLS (.m3u8) rewriter for DLNA casting."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from backend.config import config_manager
from backend.dlna_controller import dlna_controller, guess_mime_type
from backend.network_router import select_http_route
from backend.proxy_m3u8 import ProxyM3u8Mixin
from backend.proxy_media import ProxyMediaMixin
from backend.proxy_models import (
    DEFAULT_USER_AGENT,
    DLNA_CONTENT_FEATURES,
    HLS_MIME_TYPE,
    HOP_BY_HOP_HEADERS,
    KNOWN_MEDIA_EXTENSIONS,
    MIME_TO_EXT,
    CastProxyRequest,
    InspectHlsRequest,
    MediaHeadersModel,
    StreamSession,
    SubResource,
    _detect_is_hls,
    _infer_media_ext,
    _is_hls_url,
    _is_local_or_lan_url,
    _is_playlist_content_type,
    calculate_m3u8_duration,
    normalize_upstream_headers,
)
from backend.proxy_routes import router

__all__ = [
    "DEFAULT_USER_AGENT",
    "DLNA_CONTENT_FEATURES",
    "HLS_MIME_TYPE",
    "HOP_BY_HOP_HEADERS",
    "KNOWN_MEDIA_EXTENSIONS",
    "MIME_TO_EXT",
    "CastProxyRequest",
    "InspectHlsRequest",
    "MediaHeadersModel",
    "ProxyManager",
    "StreamSession",
    "SubResource",
    "_detect_is_hls",
    "_infer_media_ext",
    "_is_hls_url",
    "_is_local_or_lan_url",
    "_is_playlist_content_type",
    "calculate_m3u8_duration",
    "dlna_controller",
    "guess_mime_type",
    "normalize_upstream_headers",
    "proxy_manager",
    "router",
    "select_http_route",
]

logger = logging.getLogger("sniffcast.proxy")


class ProxyManager(ProxyM3u8Mixin, ProxyMediaMixin):
    """Manages short-ID anti-leech proxy sessions, HLS rewriting, and Range streaming."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 6 * 3600.0,
        max_sessions: int = 128,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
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
        is_local = _is_local_or_lan_url(target_url)
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = 0

        limits = httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=60.0)
        timeout = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)

        if is_local:
            if self._local_client is None or self._local_client.is_closed or self._local_loop_id != loop_id:
                self._local_client = httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=timeout,
                    limits=limits,
                    trust_env=False,
                )
                self._local_loop_id = loop_id
            return self._local_client

        if proxy_url:
            cached = self._proxy_clients.get(proxy_url)
            if cached is not None:
                cached_loop_id, cached_client = cached
                if cached_loop_id == loop_id and not cached_client.is_closed:
                    return cached_client
            new_client = httpx.AsyncClient(
                follow_redirects=False,
                timeout=timeout,
                limits=limits,
                trust_env=False,
                proxy=proxy_url,
            )
            self._proxy_clients[proxy_url] = (loop_id, new_client)
            return new_client

        if self._public_client is None or self._public_client.is_closed or self._public_loop_id != loop_id:
            self._public_client = httpx.AsyncClient(
                follow_redirects=False,
                timeout=timeout,
                limits=limits,
                trust_env=False,
            )
            self._public_loop_id = loop_id
        return self._public_client

    async def aclose(self) -> None:
        """Close all pooled HTTP clients cleanly on gateway shutdown."""
        for attr in ("_public_client", "_local_client"):
            client = getattr(self, attr, None)
            setattr(self, attr, None)
            if client is not None and not client.is_closed:
                try:
                    await client.aclose()
                except Exception:
                    pass
        proxy_entries = list(self._proxy_clients.values())
        self._proxy_clients.clear()
        for _loop_id, client in proxy_entries:
            if not client.is_closed:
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
        req_timeout = (
            httpx.Timeout(timeout)
            if timeout is not None
            else httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)
        )
        effective_proxy = None if _is_local_or_lan_url(target_url) else proxy_url
        return httpx.AsyncClient(
            follow_redirects=False,
            timeout=req_timeout,
            trust_env=False,
            proxy=effective_proxy,
        )

    async def _resolve_session_proxy(
        self,
        session: StreamSession,
        target_url: str | None = None,
    ) -> str | None:
        url = target_url or session.upstream_url
        if _is_local_or_lan_url(url):
            return None
        decision = await select_http_route(
            url,
            headers=session.headers,
            prefer_direct=True,
        )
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
        """Follow HTTP redirects while preserving anti-leech headers including Cookie."""
        current_url = url
        current_method = method
        for _ in range(max_redirects + 1):
            req = client.build_request(current_method, current_url, headers=headers)
            resp = await client.send(req, stream=stream)
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if location:
                    next_url = urljoin(str(resp.url), location)
                    await resp.aclose()
                    if resp.status_code == 303 and current_method not in ("GET", "HEAD"):
                        current_method = "GET"
                    current_url = next_url
                    continue
            return resp
        raise httpx.TooManyRedirects(f"Exceeded {max_redirects} redirects for {url}")

    def prune_sessions(self, now: float | None = None) -> int:
        """Remove expired sessions and enforce max session cap."""
        ts = time.time() if now is None else now
        removed = 0
        expired_ids = [
            sid
            for sid, sess in self._sessions.items()
            if (ts - sess.created_at) > self.ttl_seconds
        ]
        for sid in expired_ids:
            self._sessions.pop(sid, None)
            removed += 1

        if len(self._sessions) > self.max_sessions:
            ordered = sorted(self._sessions.values(), key=lambda s: s.created_at)
            excess = len(self._sessions) - self.max_sessions
            for sess in ordered[:excess]:
                self._sessions.pop(sess.stream_id, None)
                removed += 1

        return removed

    def clear_sessions(self) -> None:
        self._sessions.clear()

    def build_stream_url(self, session: StreamSession, base_url: str | None = None) -> str:
        base = (base_url or config_manager.config.base_url()).rstrip("/")
        if session.is_hls:
            return f"{base}/proxy/{session.stream_id}/index.m3u8"
        return f"{base}/proxy/{session.stream_id}/media.{session.ext}"

    def register_stream_session(
        self,
        url: str,
        headers: dict[str, str | None] | MediaHeadersModel | None = None,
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

        normalized_headers = normalize_upstream_headers(headers)
        is_hls = _detect_is_hls(clean_url, format, mime_type)
        ext = "m3u8" if is_hls else _infer_media_ext(clean_url, format, mime_type)
        resolved_fmt = "hls" if is_hls else (format or ext or "other").strip().lower()
        resolved_mime = (
            HLS_MIME_TYPE
            if is_hls and not mime_type
            else (mime_type or guess_mime_type(clean_url))
        )

        stream_id = secrets.token_hex(5)
        while stream_id in self._sessions:
            stream_id = secrets.token_hex(5)

        cleaned_manifest = cached_manifest.strip() if cached_manifest and cached_manifest.strip() else None
        session = StreamSession(
            stream_id=stream_id,
            upstream_url=clean_url,
            headers=normalized_headers,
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
        proxy_url = self.build_stream_url(session, base_url=base_url)
        return session, proxy_url

    def register_stream(
        self,
        url: str,
        headers: dict[str, str | None] | MediaHeadersModel | None = None,
        format: str | None = None,
        mime_type: str | None = None,
        title: str = "",
        base_url: str | None = None,
    ) -> str:
        """Register an upstream stream and return its short LAN proxy URL."""
        _, proxy_url = self.register_stream_session(
            url=url,
            headers=headers,
            format=format,
            mime_type=mime_type,
            title=title,
            base_url=base_url,
        )
        return proxy_url

    def get_session(self, stream_id: str) -> StreamSession | None:
        self.prune_sessions()
        session = self._sessions.get(stream_id)
        if session is not None:
            session.last_accessed = time.time()
        return session


proxy_manager = ProxyManager()
