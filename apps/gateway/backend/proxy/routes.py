"""FastAPI routes for anti-leech proxy casting, HLS inspection, and stream serving."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from backend.core.http import HLS_MIME_TYPE, guess_mime_type, playlist_response
from backend.dlna.controller import DLNAController, get_dlna_controller
from backend.proxy.manager import ProxyManager, get_proxy_manager
from backend.proxy.models import (
    CastProxyRequest,
    InspectHlsRequest,
    _is_hls_url,
    normalize_upstream_headers,
)
from backend.sniff.models import SsrfBlockedError, validate_public_http_url_async

router = APIRouter()


@router.post("/api/cast/proxy")
async def cast_proxy(
    req: CastProxyRequest,
    mgr: ProxyManager = Depends(get_proxy_manager),
    dlna: DLNAController = Depends(get_dlna_controller),
) -> dict[str, Any]:
    try:
        url = await validate_public_http_url_async(req.url, allow_local_urls=mgr.allow_local_urls)
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    title = req.title.strip() or url.split("/")[-1].split("?")[0] or "SniffCast Proxy Video"
    session, proxy_url = mgr.register_stream_session(
        url=url,
        headers=req.headers.to_http_headers(),
        format=req.format,
        mime_type=req.mime_type,
        title=title,
        cached_manifest=req.manifest_text,
    )

    probed_duration = await mgr.probe_hls_duration(session) if session.is_hls else None
    cast_mime = HLS_MIME_TYPE if session.is_hls else (req.mime_type or session.mime_type)
    try:
        cast_kwargs: dict[str, Any] = {
            "url": proxy_url,
            "title": title,
            "mime_type": cast_mime,
            "subtitle_url": req.subtitle_url,
            "poster_url": req.poster_url,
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
        return await dlna.cast_url(**cast_kwargs)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"代理投屏失败: {exc}") from exc


async def _run_inspect_hls(
    mgr: ProxyManager,
    *,
    url: str | None,
    stream_id: str | None,
    referer: str | None,
    origin: str | None,
    cookie: str | None,
    user_agent: str | None,
) -> dict[str, Any]:
    if stream_id:
        session = mgr.get_session(stream_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Proxy stream session not found")
        target_url, headers = session.upstream_url, session.headers
    elif url:
        try:
            target_url = await validate_public_http_url_async(url, allow_local_urls=mgr.allow_local_urls)
        except (SsrfBlockedError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        headers = normalize_upstream_headers(
            {"Referer": referer, "Origin": origin, "Cookie": cookie, "User-Agent": user_agent}
        )
    else:
        raise HTTPException(status_code=400, detail="Either url or stream_id is required")

    try:
        return await mgr.inspect_hls(target_url, headers)
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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
    mgr: ProxyManager = Depends(get_proxy_manager),
) -> dict[str, Any]:
    return await _run_inspect_hls(
        mgr,
        url=url,
        stream_id=stream_id,
        referer=referer,
        origin=origin,
        cookie=cookie,
        user_agent=user_agent,
    )


@router.post("/api/proxy/inspect-hls")
async def inspect_hls_post_endpoint(
    req: InspectHlsRequest,
    mgr: ProxyManager = Depends(get_proxy_manager),
) -> dict[str, Any]:
    return await _run_inspect_hls(
        mgr,
        url=req.url,
        stream_id=req.stream_id,
        referer=req.referer,
        origin=req.origin,
        cookie=req.cookie,
        user_agent=req.user_agent,
    )


@router.api_route("/proxy/{stream_id}/index.m3u8", methods=["GET", "HEAD"])
async def serve_proxy_m3u8(
    stream_id: str,
    request: Request,
    mgr: ProxyManager = Depends(get_proxy_manager),
) -> Response:
    session = mgr.get_session(stream_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Proxy stream not found or expired")
    try:
        rewritten, final_url = await mgr.fetch_and_rewrite_m3u8(session, session.upstream_url)
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if request.method == "GET":
        mgr.trigger_playlist_lead_prefetch(session, final_url)
    return playlist_response(request.method, rewritten, cache_control="no-cache")


@router.api_route("/proxy/{stream_id}/media.{ext}", methods=["GET", "HEAD"])
async def serve_proxy_media(
    stream_id: str,
    ext: str,
    request: Request,
    mgr: ProxyManager = Depends(get_proxy_manager),
) -> Response:
    session = mgr.get_session(stream_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Proxy stream not found or expired")
    fallback_mime = session.mime_type or guess_mime_type(f"media.{ext}")
    try:
        return await mgr.proxy_media_request(
            request=request,
            session=session,
            target_url=session.upstream_url,
            allow_dynamic_playlist=False,
            fallback_mime=fallback_mime,
        )
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.api_route("/proxy/{stream_id}/sub/{sub_id}", methods=["GET", "HEAD"])
async def serve_proxy_sub(
    stream_id: str,
    sub_id: str,
    request: Request,
    mgr: ProxyManager = Depends(get_proxy_manager),
) -> Response:
    session = mgr.get_session(stream_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Proxy stream not found or expired")
    sub = session.get_sub(sub_id)
    if sub is None:
        raise HTTPException(status_code=404, detail="Proxy sub-resource not found")

    if sub.is_playlist or _is_hls_url(sub.url):
        try:
            rewritten, final_url = await mgr.fetch_and_rewrite_m3u8(session, sub.url)
        except (SsrfBlockedError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if request.method == "GET":
            mgr.trigger_playlist_lead_prefetch(session, final_url)
        return playlist_response(request.method, rewritten, cache_control="no-cache")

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

    try:
        return await mgr.proxy_media_request(
            request=request,
            session=session,
            target_url=sub.url,
            allow_dynamic_playlist=True,
            fallback_mime=sub_fallback_mime,
            sub_id=sub_id,
        )
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
