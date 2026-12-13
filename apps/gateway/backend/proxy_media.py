"""Upstream media streaming and Range/HEAD passthrough mixin for ProxyManager."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, AsyncIterator

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from backend.dlna_controller import guess_mime_type
from backend.proxy_models import (
    _CONTENT_RANGE_TOTAL_RE,
    DLNA_CONTENT_FEATURES,
    HLS_MIME_TYPE,
    StreamSession,
    _is_playlist_content_type,
)

logger = logging.getLogger("sniffcast.proxy")


class ProxyMediaMixin:
    if TYPE_CHECKING:
        async def _resolve_session_proxy(
            self, session: StreamSession, target_url: str | None = None
        ) -> str | None: ...
        def _get_pooled_client(
            self, target_url: str, *, proxy_url: str | None = None
        ) -> httpx.AsyncClient: ...
        async def _send_with_redirects(
            self,
            client: httpx.AsyncClient,
            method: str,
            url: str,
            headers: dict[str, str],
            *,
            stream: bool = False,
            max_redirects: int = 8,
        ) -> httpx.Response: ...
        def rewrite_m3u8(
            self,
            session: StreamSession,
            playlist_text: str,
            base_url: str,
            proxy_base_url: str | None = None,
        ) -> str: ...

    async def proxy_media_request(
        self,
        request: Request,
        session: StreamSession,
        target_url: str,
        *,
        allow_dynamic_playlist: bool = False,
        fallback_mime: str | None = None,
    ) -> Response:
        """Stream an upstream media/segment resource with full Range & DLNA header passthrough."""
        upstream_headers = {**session.headers, "Accept-Encoding": "identity"}

        range_header = request.headers.get("range")
        if range_header:
            upstream_headers["Range"] = range_header
        if_range = request.headers.get("if-range")
        if if_range:
            upstream_headers["If-Range"] = if_range

        route_proxy = await self._resolve_session_proxy(session, target_url)
        client = self._get_pooled_client(target_url, proxy_url=route_proxy)

        if request.method == "HEAD":
            return await self._handle_head_passthrough(
                client=client,
                target_url=target_url,
                upstream_headers=upstream_headers,
                fallback_mime=fallback_mime or session.mime_type,
            )

        try:
            upstream_resp = await self._send_with_redirects(
                client,
                "GET",
                target_url,
                upstream_headers,
                stream=True,
            )
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=504, detail=f"上游媒体请求超时: {exc}") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"上游媒体连接失败: {exc}") from exc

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

            rewritten = self.rewrite_m3u8(
                session,
                body_bytes.decode("utf-8", errors="replace"),
                base_url=final_url,
            )
            encoded = rewritten.encode("utf-8")
            return Response(
                content=encoded,
                status_code=200,
                media_type=HLS_MIME_TYPE,
                headers={
                    "Content-Length": str(len(encoded)),
                    "Cache-Control": "no-cache",
                    "Access-Control-Allow-Origin": "*",
                    "transferMode.dlna.org": "Streaming",
                },
            )

        status_code = upstream_resp.status_code
        if status_code >= 400 and status_code != 416:
            await upstream_resp.aclose()
            raise HTTPException(
                status_code=status_code if 400 <= status_code < 600 else 502,
                detail=f"上游媒体返回错误 HTTP {status_code}",
            )

        resp_headers: dict[str, str] = {
            "Accept-Ranges": upstream_resp.headers.get("accept-ranges", "bytes"),
            "transferMode.dlna.org": "Streaming",
            "contentFeatures.dlna.org": DLNA_CONTENT_FEATURES,
            "Access-Control-Allow-Origin": "*",
        }

        for passthrough_name in ("Content-Range", "Content-Length", "ETag", "Last-Modified"):
            val = upstream_resp.headers.get(passthrough_name)
            if val is not None:
                resp_headers[passthrough_name] = val

        if status_code == 416:
            await upstream_resp.aclose()
            return Response(status_code=416, headers=resp_headers)

        resolved_media_type = self._pick_media_type(
            upstream_ct,
            target_url,
            fallback_mime or session.mime_type,
        )

        async def _stream_chunks() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream_resp.aiter_bytes(chunk_size=65536):
                    if chunk:
                        yield chunk
            except (httpx.HTTPError, asyncio.CancelledError):
                return
            finally:
                await upstream_resp.aclose()

        return StreamingResponse(
            _stream_chunks(),
            status_code=status_code,
            media_type=resolved_media_type,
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
            resp = await self._send_with_redirects(
                client,
                "HEAD",
                target_url,
                upstream_headers,
                stream=False,
            )
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=504, detail=f"上游 HEAD 请求超时: {exc}") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"上游 HEAD 连接失败: {exc}") from exc

        total_length: str | None = resp.headers.get("content-length")
        upstream_ct = resp.headers.get("content-type", "")
        accept_ranges = resp.headers.get("accept-ranges", "bytes")
        content_range = resp.headers.get("content-range")
        status_code = resp.status_code

        # Fallback for CDNs that disallow HEAD (405/501): probe 1 byte via Range GET
        if status_code in (405, 501):
            probe_headers = {**upstream_headers, "Range": "bytes=0-0"}
            probe_resp = await self._send_with_redirects(
                client,
                "GET",
                target_url,
                probe_headers,
                stream=True,
            )
            try:
                status_code = 200 if probe_resp.status_code in (200, 206) else probe_resp.status_code
                upstream_ct = probe_resp.headers.get("content-type", upstream_ct)
                accept_ranges = probe_resp.headers.get("accept-ranges", "bytes")
                cr = probe_resp.headers.get("content-range")
                if cr:
                    m = _CONTENT_RANGE_TOTAL_RE.search(cr)
                    if m and m.group(1) != "*":
                        total_length = m.group(1)
                elif probe_resp.status_code == 200:
                    total_length = probe_resp.headers.get("content-length")
            finally:
                await probe_resp.aclose()

        if status_code >= 400:
            raise HTTPException(
                status_code=status_code if 400 <= status_code < 600 else 502,
                detail=f"上游 HEAD 返回错误 HTTP {status_code}",
            )

        out_headers: dict[str, str] = {
            "Accept-Ranges": accept_ranges,
            "transferMode.dlna.org": "Streaming",
            "contentFeatures.dlna.org": DLNA_CONTENT_FEATURES,
            "Access-Control-Allow-Origin": "*",
        }
        if total_length is not None:
            out_headers["Content-Length"] = total_length
        if content_range is not None:
            out_headers["Content-Range"] = content_range

        media_type = self._pick_media_type(upstream_ct, target_url, fallback_mime)
        return Response(status_code=status_code, headers=out_headers, media_type=media_type)

    @staticmethod
    def _pick_media_type(
        upstream_ct: str | None,
        target_url: str,
        fallback_mime: str | None,
    ) -> str:
        if upstream_ct:
            base_ct = upstream_ct.split(";", 1)[0].strip().lower()
            if base_ct and (base_ct != "application/octet-stream" or not fallback_mime):
                return upstream_ct
        if fallback_mime:
            return fallback_mime
        return guess_mime_type(target_url)
