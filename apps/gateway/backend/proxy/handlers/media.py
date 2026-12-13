"""Upstream media streaming and Range/HEAD passthrough mixin for ProxyManager."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, AsyncIterator

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from backend.core.http import (
    CONTENT_RANGE_TOTAL_RE,
    DLNA_CONTENT_FEATURES,
    pick_media_type,
    playlist_response,
)
from backend.proxy.models import (
    CACHED_SEGMENT_TTL_SEC,
    MAX_CACHED_SEGMENT_SINGLE_BYTES,
    CachedSegment,
    StreamSession,
    _is_playlist_content_type,
)

logger = logging.getLogger("sniffcast.proxy")

_STREAM_HEADERS = {
    "transferMode.dlna.org": "Streaming",
    "contentFeatures.dlna.org": DLNA_CONTENT_FEATURES,
    "Access-Control-Allow-Origin": "*",
}


def _upstream_http_error(exc: httpx.HTTPError, what: str) -> HTTPException:
    if isinstance(exc, httpx.TimeoutException):
        return HTTPException(status_code=504, detail=f"上游{what}请求超时: {exc}")
    return HTTPException(status_code=502, detail=f"上游{what}连接失败: {exc}")


def _error_status(status_code: int) -> int:
    return status_code if 400 <= status_code < 600 else 502


class ProxyMediaMixin:
    if TYPE_CHECKING:
        def _get_pooled_client(
            self, target_url: str, *, proxy_url: str | None = None
        ) -> httpx.AsyncClient: ...
        async def _resolve_session_proxy(
            self, session: StreamSession, target_url: str | None = None
        ) -> str | None: ...
        async def _send_with_redirects(
            self,
            client: httpx.AsyncClient,
            method: str,
            url: str,
            headers: dict[str, str],
            *,
            stream: bool = False,
            max_redirects: int = 10,
        ) -> httpx.Response: ...
        async def _send_with_route_failover(
            self, session: StreamSession, target_url: str, headers: dict[str, str]
        ) -> httpx.Response: ...
        def rewrite_m3u8(
            self,
            session: StreamSession,
            playlist_text: str,
            base_url: str,
            proxy_base_url: str | None = None,
        ) -> str: ...
        def _should_prefetch_url(self, url: str) -> bool: ...
        def trigger_playlist_lead_prefetch(self, session: StreamSession, playlist_url: str) -> None: ...
        def trigger_ahead_prefetch(self, session: StreamSession, current_sub_id: str) -> None: ...
        def build_cached_segment_response(
            self,
            request: Request,
            entry: CachedSegment,
            *,
            target_url: str,
            fallback_mime: str | None,
        ) -> Response: ...

    async def _serve_from_prefetch(
        self,
        request: Request,
        session: StreamSession,
        sub_id: str,
        target_url: str,
        fallback_mime: str | None,
    ) -> Response | None:
        if request.method == "GET":
            self.trigger_ahead_prefetch(session, sub_id)
        entry = session.get_cached_segment(sub_id, ttl=CACHED_SEGMENT_TTL_SEC)
        if entry is None:
            inflight = session.inflight_prefetches.get(sub_id)
            if inflight is not None and not inflight.done():
                entry = await asyncio.shield(inflight)
        if entry is None:
            return None
        return self.build_cached_segment_response(
            request, entry, target_url=target_url, fallback_mime=fallback_mime
        )

    async def proxy_media_request(
        self,
        request: Request,
        session: StreamSession,
        target_url: str,
        *,
        allow_dynamic_playlist: bool = False,
        fallback_mime: str | None = None,
        sub_id: str | None = None,
    ) -> Response:
        """Stream an upstream media/segment resource with full Range & DLNA header passthrough."""
        resolved_fallback = fallback_mime or session.mime_type
        if sub_id is not None:
            cached = await self._serve_from_prefetch(request, session, sub_id, target_url, resolved_fallback)
            if cached is not None:
                return cached

        upstream_headers = {**session.headers, "Accept-Encoding": "identity"}
        for client_name, upstream_name in (("range", "Range"), ("if-range", "If-Range")):
            value = request.headers.get(client_name)
            if value:
                upstream_headers[upstream_name] = value
        range_header = request.headers.get("range")

        if request.method == "HEAD":
            route_proxy = await self._resolve_session_proxy(session, target_url)
            return await self._handle_head_passthrough(
                client=self._get_pooled_client(target_url, proxy_url=route_proxy),
                target_url=target_url,
                upstream_headers=upstream_headers,
                fallback_mime=resolved_fallback,
            )

        try:
            upstream_resp = await self._send_with_route_failover(session, target_url, upstream_headers)
        except httpx.HTTPError as exc:
            raise _upstream_http_error(exc, "媒体") from exc

        upstream_ct = upstream_resp.headers.get("content-type", "")

        # Dynamic playlist detection for extensionless sub-playlist URLs
        if allow_dynamic_playlist and _is_playlist_content_type(upstream_ct):
            try:
                body_bytes = await upstream_resp.aread()
                final_url = str(upstream_resp.url)
                status = upstream_resp.status_code
            finally:
                await upstream_resp.aclose()
            if status >= 400:
                raise HTTPException(status_code=status, detail=f"上游子列表返回 HTTP {status}")
            rewritten = self.rewrite_m3u8(session, body_bytes.decode("utf-8", errors="replace"), base_url=final_url)
            self.trigger_playlist_lead_prefetch(session, final_url)
            return playlist_response("GET", rewritten)

        status_code = upstream_resp.status_code
        if status_code >= 400 and status_code != 416:
            await upstream_resp.aclose()
            raise HTTPException(status_code=_error_status(status_code), detail=f"上游媒体返回错误 HTTP {status_code}")

        resp_headers: dict[str, str] = {
            "Accept-Ranges": upstream_resp.headers.get("accept-ranges", "bytes"),
            **_STREAM_HEADERS,
        }
        for passthrough_name in ("Content-Range", "Content-Length", "ETag", "Last-Modified"):
            val = upstream_resp.headers.get(passthrough_name)
            if val is not None:
                resp_headers[passthrough_name] = val

        if status_code == 416:
            await upstream_resp.aclose()
            return Response(status_code=416, headers=resp_headers)

        can_tee_cache = (
            sub_id is not None
            and not range_header
            and status_code == 200
            and self._should_prefetch_url(target_url)
        )
        tee_meta = {h: upstream_resp.headers[h] for h in ("ETag", "Last-Modified") if h in upstream_resp.headers}

        async def _stream_chunks() -> AsyncIterator[bytes]:
            tee_buf: list[bytes] = []
            tee_bytes = 0
            tee_valid = can_tee_cache
            try:
                async for chunk in upstream_resp.aiter_bytes(chunk_size=65536):
                    if not chunk:
                        continue
                    if tee_valid:
                        tee_bytes += len(chunk)
                        if tee_bytes <= MAX_CACHED_SEGMENT_SINGLE_BYTES:
                            tee_buf.append(chunk)
                        else:
                            tee_valid = False
                            tee_buf.clear()
                    yield chunk
                if tee_valid and tee_bytes > 0 and sub_id is not None:
                    session.put_cached_segment(
                        sub_id,
                        CachedSegment(data=b"".join(tee_buf), content_type=upstream_ct, extra_headers=tee_meta),
                    )
            except (httpx.HTTPError, asyncio.CancelledError):
                return
            finally:
                await upstream_resp.aclose()

        return StreamingResponse(
            _stream_chunks(),
            status_code=status_code,
            media_type=pick_media_type(upstream_ct, target_url, resolved_fallback),
            headers=resp_headers,
        )

    async def _handle_head_passthrough(
        self,
        *,
        client: httpx.AsyncClient,
        target_url: str,
        upstream_headers: dict[str, str],
        fallback_mime: str | None,
    ) -> Response:
        try:
            resp = await self._send_with_redirects(client, "HEAD", target_url, upstream_headers, stream=False)
        except httpx.HTTPError as exc:
            raise _upstream_http_error(exc, " HEAD ") from exc

        total_length: str | None = resp.headers.get("content-length")
        upstream_ct = resp.headers.get("content-type", "")
        accept_ranges = resp.headers.get("accept-ranges", "bytes")
        content_range = resp.headers.get("content-range")
        status_code = resp.status_code

        # Fallback for CDNs that disallow HEAD (405/501): probe 1 byte via Range GET
        if status_code in (405, 501):
            probe_headers = {**upstream_headers, "Range": "bytes=0-0"}
            probe_resp = await self._send_with_redirects(client, "GET", target_url, probe_headers, stream=True)
            try:
                status_code = 200 if probe_resp.status_code in (200, 206) else probe_resp.status_code
                upstream_ct = probe_resp.headers.get("content-type", upstream_ct)
                accept_ranges = probe_resp.headers.get("accept-ranges", "bytes")
                cr = probe_resp.headers.get("content-range")
                if cr:
                    m = CONTENT_RANGE_TOTAL_RE.search(cr)
                    if m and m.group(1) != "*":
                        total_length = m.group(1)
                elif probe_resp.status_code == 200:
                    total_length = probe_resp.headers.get("content-length")
            finally:
                await probe_resp.aclose()

        if status_code >= 400:
            raise HTTPException(status_code=_error_status(status_code), detail=f"上游 HEAD 返回错误 HTTP {status_code}")

        out_headers: dict[str, str] = {"Accept-Ranges": accept_ranges, **_STREAM_HEADERS}
        if total_length is not None:
            out_headers["Content-Length"] = total_length
        if content_range is not None:
            out_headers["Content-Range"] = content_range
        return Response(
            status_code=status_code,
            headers=out_headers,
            media_type=pick_media_type(upstream_ct, target_url, fallback_mime),
        )
