"""FastAPI routes for anti-leech proxy casting, HLS inspection, and stream serving."""

from __future__ import annotations

import sys
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from backend.dlna_controller import guess_mime_type
from backend.proxy_models import (
    CastProxyRequest,
    HLS_MIME_TYPE,
    InspectHlsRequest,
    _is_hls_url,
    normalize_upstream_headers,
)

router = APIRouter()


def _mod() -> Any:
    return sys.modules["backend.proxy_hls"]



@router.post("/api/cast/proxy")
async def cast_proxy(req: CastProxyRequest) -> dict[str, Any]:
    url = req.url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="代理投屏仅支持 http:// 或 https:// 媒体地址")

    title = req.title.strip() or url.split("/")[-1].split("?")[0] or "SniffCast Proxy Video"
    upstream_headers = req.headers.to_http_headers()

    session, proxy_url = _mod().proxy_manager.register_stream_session(
        url=url,
        headers=upstream_headers,
        format=req.format,
        mime_type=req.mime_type,
        title=title,
        cached_manifest=req.manifest_text,
    )

    probed_duration: float | None = None
    if session.is_hls:
        probed_duration = await _mod().proxy_manager.probe_hls_duration(session)

    cast_mime = HLS_MIME_TYPE if session.is_hls else (req.mime_type or session.mime_type)
    try:
        cast_kwargs: dict[str, Any] = {
            "url": proxy_url,
            "title": title,
            "mime_type": cast_mime,
            "subtitle_url": req.subtitle_url,
            "source_type": "proxy",
            "start_position": req.start_position,
            "virtual_duration": probed_duration,
            "extra": {
                "stream_id": session.stream_id,
                "upstream_url": url,
                "format": session.format,
            },
        }
        if req.device_target:
            cast_kwargs["device_target"] = req.device_target
        return await _mod().dlna_controller.cast_url(**cast_kwargs)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"代理投屏失败: {exc}") from exc


async def _run_inspect_hls(
    *,
    url: str | None,
    stream_id: str | None,
    referer: str | None,
    origin: str | None,
    cookie: str | None,
    user_agent: str | None,
) -> dict[str, Any]:
    if stream_id:
        session = _mod().proxy_manager.get_session(stream_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Proxy stream session not found")
        target_url = session.upstream_url
        headers = session.headers
    elif url:
        clean = url.strip()
        if not (clean.startswith("http://") or clean.startswith("https://")):
            raise HTTPException(status_code=400, detail="Invalid HLS URL")
        target_url = clean
        headers = normalize_upstream_headers(
            {
                "Referer": referer,
                "Origin": origin,
                "Cookie": cookie,
                "User-Agent": user_agent,
            }
        )
    else:
        raise HTTPException(status_code=400, detail="Either url or stream_id is required")

    try:
        return await _mod().proxy_manager.inspect_hls(target_url, headers)
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail=f"HLS 探测超时: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"上游 HLS 返回 HTTP {exc.response.status_code}",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"HLS 探测失败: {exc}") from exc


@router.get("/api/proxy/inspect-hls")
async def inspect_hls_endpoint(
    url: str | None = Query(default=None),
    stream_id: str | None = Query(default=None),
    referer: str | None = Query(default=None),
    origin: str | None = Query(default=None),
    cookie: str | None = Query(default=None),
    user_agent: str | None = Query(default=None),
) -> dict[str, Any]:
    return await _run_inspect_hls(
        url=url,
        stream_id=stream_id,
        referer=referer,
        origin=origin,
        cookie=cookie,
        user_agent=user_agent,
    )


@router.post("/api/proxy/inspect-hls")
async def inspect_hls_post_endpoint(req: InspectHlsRequest) -> dict[str, Any]:
    return await _run_inspect_hls(
        url=req.url,
        stream_id=req.stream_id,
        referer=req.referer,
        origin=req.origin,
        cookie=req.cookie,
        user_agent=req.user_agent,
    )


@router.api_route("/proxy/{stream_id}/index.m3u8", methods=["GET", "HEAD"])
async def serve_proxy_m3u8(stream_id: str, request: Request) -> Response:
    session = _mod().proxy_manager.get_session(stream_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Proxy stream not found or expired")

    rewritten, _ = await _mod().proxy_manager.fetch_and_rewrite_m3u8(session, session.upstream_url)
    encoded = rewritten.encode("utf-8")
    headers = {
        "Content-Length": str(len(encoded)),
        "Cache-Control": "no-cache",
        "Access-Control-Allow-Origin": "*",
        "transferMode.dlna.org": "Streaming",
    }
    if request.method == "HEAD":
        return Response(status_code=200, headers=headers, media_type=HLS_MIME_TYPE)
    return Response(content=encoded, status_code=200, headers=headers, media_type=HLS_MIME_TYPE)


@router.api_route("/proxy/{stream_id}/media.{ext}", methods=["GET", "HEAD"])
async def serve_proxy_media(stream_id: str, ext: str, request: Request) -> Response:
    session = _mod().proxy_manager.get_session(stream_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Proxy stream not found or expired")

    fallback_mime = session.mime_type or guess_mime_type(f"media.{ext}")
    return await _mod().proxy_manager.proxy_media_request(
        request=request,
        session=session,
        target_url=session.upstream_url,
        allow_dynamic_playlist=False,
        fallback_mime=fallback_mime,
    )


@router.api_route("/proxy/{stream_id}/sub/{sub_id}", methods=["GET", "HEAD"])
async def serve_proxy_sub(stream_id: str, sub_id: str, request: Request) -> Response:
    session = _mod().proxy_manager.get_session(stream_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Proxy stream not found or expired")

    sub = session.get_sub(sub_id)
    if sub is None:
        raise HTTPException(status_code=404, detail="Proxy sub-resource not found")

    if sub.is_playlist or _is_hls_url(sub.url):
        rewritten, _ = await _mod().proxy_manager.fetch_and_rewrite_m3u8(session, sub.url)
        encoded = rewritten.encode("utf-8")
        headers = {
            "Content-Length": str(len(encoded)),
            "Cache-Control": "no-cache",
            "Access-Control-Allow-Origin": "*",
            "transferMode.dlna.org": "Streaming",
        }
        if request.method == "HEAD":
            return Response(status_code=200, headers=headers, media_type=HLS_MIME_TYPE)
        return Response(content=encoded, status_code=200, headers=headers, media_type=HLS_MIME_TYPE)

    sub_path = urlparse(sub.url).path.lower()
    sub_fallback_mime: str | None = None
    if sub_path.endswith(".ts"):
        sub_fallback_mime = "video/MP2T"
    elif sub_path.endswith((".m4s", ".mp4", ".m4v")):
        sub_fallback_mime = "video/mp4"
    elif sub_path.endswith(".aac"):
        sub_fallback_mime = "audio/aac"
    elif sub_path.endswith(".vtt"):
        sub_fallback_mime = "text/vtt"

    return await _mod().proxy_manager.proxy_media_request(
        request=request,
        session=session,
        target_url=sub.url,
        allow_dynamic_playlist=True,
        fallback_mime=sub_fallback_mime,
    )
