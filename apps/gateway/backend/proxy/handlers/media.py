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
from backend.proxy.handlers.ts_unwrap import (
    MAX_DISGUISED_TS_SCAN_BYTES,
    TS_MIME_TYPE,
    adjust_content_length,
    is_image_content_type,
    peek_and_unwrap_head,
    range_covers_scan_window,
    read_prefix_len_from_response,
    rewrite_content_range,
    rewrite_inline_zero_range,
    shift_range_header,
)
from backend.proxy.models import (
    CACHED_SEGMENT_TTL_SEC,
    MAX_CACHED_SEGMENT_SINGLE_BYTES,
    CachedSegment,
    StreamSession,
    SubResource,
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


def _apply_shifted_range_headers(resp_headers: dict[str, str], prefix_len: int) -> None:
    new_cr, clean_len = rewrite_content_range(resp_headers.get("Content-Range"), prefix_len)
    if new_cr is not None:
        resp_headers["Content-Range"] = new_cr
    if clean_len is not None:
        resp_headers["Content-Length"] = str(clean_len)


def _apply_inline_strip_headers(resp_headers: dict[str, str], status_code: int, prefix_len: int) -> None:
    if status_code == 200:
        adj_len = adjust_content_length(resp_headers.get("Content-Length"), prefix_len)
        if adj_len is not None:
            resp_headers["Content-Length"] = adj_len
    elif status_code == 206:
        cr_new, cr_len = rewrite_inline_zero_range(resp_headers.get("Content-Range"), prefix_len)
        if cr_new is not None:
            resp_headers["Content-Range"] = cr_new
        if cr_len is not None:
            resp_headers["Content-Length"] = str(cr_len)


class ProxyMediaMixin:
    if TYPE_CHECKING:
        def _get_pooled_client(self, target_url: str, *, proxy_url: str | None = None) -> httpx.AsyncClient: ...
        async def _resolve_session_proxy(self, session: StreamSession, target_url: str | None = None) -> str | None: ...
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
            self, session: StreamSession, playlist_text: str, base_url: str, proxy_base_url: str | None = None
        ) -> str: ...
        def _should_prefetch_url(self, url: str) -> bool: ...
        def trigger_playlist_lead_prefetch(self, session: StreamSession, playlist_url: str) -> None: ...
        def trigger_ahead_prefetch(self, session: StreamSession, current_sub_id: str) -> None: ...
        def build_cached_segment_response(
            self, request: Request, entry: CachedSegment, *, target_url: str, fallback_mime: str | None
        ) -> Response: ...

    async def _serve_from_prefetch(
        self, request: Request, session: StreamSession, sub_id: str, target_url: str, fallback_mime: str | None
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

    async def _probe_ts_prefix_len(self, session: StreamSession, sub: SubResource, target_url: str) -> int:
        if sub.ts_prefix_len is not None:
            return sub.ts_prefix_len
        probe_headers = {
            **session.headers,
            "Accept-Encoding": "identity",
            "Range": f"bytes=0-{MAX_DISGUISED_TS_SCAN_BYTES - 1}",
        }
        try:
            resp = await self._send_with_route_failover(session, target_url, probe_headers)
        except httpx.HTTPError:
            return 0
        probe_status = resp.status_code
        try:
            if probe_status not in (200, 206):
                return 0
            prefix_len = await read_prefix_len_from_response(resp)
        except httpx.HTTPError:
            return 0
        finally:
            await resp.aclose()
        sub.ts_prefix_len = prefix_len
        if prefix_len > 0:
            session.has_disguised_image_ts = True
        return prefix_len

    async def _apply_known_ts_shift(
        self,
        session: StreamSession,
        sub: SubResource | None,
        target_url: str,
        range_header: str | None,
        upstream_headers: dict[str, str],
    ) -> int:
        if not range_header or sub is None:
            return 0
        if sub.ts_prefix_len is None and session.has_disguised_image_ts:
            await self._probe_ts_prefix_len(session, sub, target_url)
        if not sub.ts_prefix_len:
            return 0
        shifted = shift_range_header(range_header, sub.ts_prefix_len)
        if shifted:
            upstream_headers["Range"] = shifted
            return sub.ts_prefix_len
        upstream_headers.pop("Range", None)
        return 0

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
        """Stream an upstream media/segment resource with full Range, DLNA header, and TS-unwrap support."""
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
        sub = session.get_sub(sub_id) if sub_id is not None else None

        if request.method == "HEAD":
            route_proxy = await self._resolve_session_proxy(session, target_url)
            return await self._handle_head_passthrough(
                client=self._get_pooled_client(target_url, proxy_url=route_proxy),
                session=session,
                sub=sub,
                target_url=target_url,
                upstream_headers=upstream_headers,
                fallback_mime=resolved_fallback,
            )

        shifted_prefix = await self._apply_known_ts_shift(session, sub, target_url, range_header, upstream_headers)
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

        # First uncached Range hit on a disguised image-TS segment before session detection
        if (
            range_header
            and shifted_prefix == 0
            and sub is not None
            and sub.ts_prefix_len is None
            and upstream_resp.status_code == 206
            and is_image_content_type(upstream_ct)
            and not range_covers_scan_window(upstream_resp.headers.get("content-range", ""))
        ):
            await upstream_resp.aclose()
            probed = await self._probe_ts_prefix_len(session, sub, target_url)
            if probed > 0:
                shifted_prefix = await self._apply_known_ts_shift(session, sub, target_url, range_header, upstream_headers)
            try:
                upstream_resp = await self._send_with_route_failover(session, target_url, upstream_headers)
            except httpx.HTTPError as exc:
                raise _upstream_http_error(exc, "媒体") from exc
            upstream_ct = upstream_resp.headers.get("content-type", "")

        status_code = upstream_resp.status_code
        if status_code >= 400 and status_code != 416:
            await upstream_resp.aclose()
            raise HTTPException(status_code=_error_status(status_code), detail=f"上游媒体返回错误 HTTP {status_code}")

        resp_headers: dict[str, str] = {
            "Accept-Ranges": upstream_resp.headers.get("accept-ranges", "bytes"),
            **_STREAM_HEADERS,
        }
        for name in ("Content-Range", "Content-Length", "ETag", "Last-Modified"):
            if (val := upstream_resp.headers.get(name)) is not None:
                resp_headers[name] = val

        effective_ct = upstream_ct
        if shifted_prefix > 0 and status_code in (206, 416):
            effective_ct = TS_MIME_TYPE
            _apply_shifted_range_headers(resp_headers, shifted_prefix)

        if status_code == 416:
            await upstream_resp.aclose()
            return Response(status_code=416, headers=resp_headers)

        chunk_iter = upstream_resp.aiter_bytes(chunk_size=65536)
        leading_bytes = b""
        is_range_from_zero = upstream_resp.headers.get("content-range", "").strip().lower().startswith("bytes 0-")
        needs_inline_peek = sub is not None and sub.ts_prefix_len != 0 and (
            status_code == 200
            or (shifted_prefix == 0 and status_code == 206 and is_image_content_type(upstream_ct) and is_range_from_zero)
        )
        if needs_inline_peek and sub is not None:
            try:
                leading_bytes, effective_ct, inline_prefix = await peek_and_unwrap_head(
                    chunk_iter, session, sub, upstream_ct
                )
            except httpx.HTTPError as exc:
                await upstream_resp.aclose()
                raise _upstream_http_error(exc, "媒体") from exc
            except BaseException:
                await upstream_resp.aclose()
                raise
            if inline_prefix > 0:
                _apply_inline_strip_headers(resp_headers, status_code, inline_prefix)

        can_tee_cache = (
            sub_id is not None
            and not range_header
            and status_code == 200
            and self._should_prefetch_url(target_url)
        )
        tee_meta = {h: upstream_resp.headers[h] for h in ("ETag", "Last-Modified") if h in upstream_resp.headers}
        cache_ct = effective_ct

        async def _stream_chunks() -> AsyncIterator[bytes]:
            tee_buf: list[bytes] = []
            tee_bytes = 0
            tee_valid = can_tee_cache
            try:
                if leading_bytes:
                    if tee_valid:
                        tee_bytes += len(leading_bytes)
                        if tee_bytes <= MAX_CACHED_SEGMENT_SINGLE_BYTES:
                            tee_buf.append(leading_bytes)
                        else:
                            tee_valid = False
                    yield leading_bytes
                async for chunk in chunk_iter:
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
                        CachedSegment(data=b"".join(tee_buf), content_type=cache_ct, extra_headers=tee_meta),
                    )
            except (httpx.HTTPError, asyncio.CancelledError):
                return
            finally:
                await upstream_resp.aclose()

        return StreamingResponse(
            _stream_chunks(),
            status_code=status_code,
            media_type=pick_media_type(effective_ct, target_url, resolved_fallback),
            headers=resp_headers,
        )

    async def _handle_head_passthrough(
        self,
        *,
        client: httpx.AsyncClient,
        session: StreamSession,
        sub: SubResource | None,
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

        if sub is not None and (session.has_disguised_image_ts or is_image_content_type(upstream_ct)):
            prefix_len = await self._probe_ts_prefix_len(session, sub, target_url)
            if prefix_len > 0:
                total_length = adjust_content_length(total_length, prefix_len)
                upstream_ct = TS_MIME_TYPE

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
