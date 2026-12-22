"""FastAPI routes for YouTube casting, inspection, Virtual VOD HLS, and MKV streaming."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse

from backend.core.http import bytes_response, dlna_headers, playlist_response
from backend.sniff.providers.auth import load_saved_cookies_txt
from backend.youtube.engine import YouTubeEngine, get_youtube_engine
from backend.youtube.extract import extractor as yt_extractor
from backend.youtube.extract.formats import extract_youtube_video_id
from backend.youtube.models import (
    _HLS_SEG_NAME_RE,
    CastYouTubeRequest,
    YouTubeInspectRequest,
    _format_youtube_error,
)
from backend.youtube.mux.ffmpeg import build_hls_vod_manifest

logger = logging.getLogger("sniffcast.youtube")
router = APIRouter()


def _live_stream_headers() -> dict[str, str]:
    return {"Accept-Ranges": "none", "Cache-Control": "no-store", **dlna_headers(seekable=False)}


@router.post("/api/cast/youtube")
async def cast_youtube_endpoint(
    req: CastYouTubeRequest,
    engine: YouTubeEngine = Depends(get_youtube_engine),
) -> dict[str, Any]:
    url = req.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="请提供有效的 YouTube 链接 (http:// 或 https://)")
    try:
        return await engine.cast_youtube(
            url=url,
            title=req.title or "",
            poster_url=req.poster_url,
            quality=req.quality,
            sponsorblock=req.sponsorblock,
            cookies_txt=req.cookies_txt,
            resume_session_id=req.resume_session_id,
            start_position=req.start_position,
            client_elapsed_ms=req.client_elapsed_ms,
            device_target=req.device_target,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=_format_youtube_error(exc)) from exc
    except Exception as exc:
        logger.exception("YouTube cast failed for %s", url)
        raise HTTPException(status_code=500, detail=_format_youtube_error(exc)) from exc


@router.post("/api/youtube/inspect")
async def inspect_youtube_endpoint(req: YouTubeInspectRequest) -> dict[str, Any]:
    url = req.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="请提供有效的 YouTube 链接 (http:// 或 https://)")
    try:
        effective_cookies = (
            req.cookies_txt if (req.cookies_txt and req.cookies_txt.strip()) else load_saved_cookies_txt()
        )
        pre_vid = extract_youtube_video_id(url)
        if req.sponsorblock and pre_vid:
            info, segments = await asyncio.gather(
                yt_extractor.extract_video_info(url, quality=req.quality, cookies_txt=effective_cookies),
                yt_extractor.fetch_sponsorblock_segments(pre_vid),
            )
        else:
            info = await yt_extractor.extract_video_info(url, quality=req.quality, cookies_txt=effective_cookies)
            segments = (
                await yt_extractor.fetch_sponsorblock_segments(info.video_id)
                if (req.sponsorblock and info.video_id)
                else []
            )
        result = info.to_dict()
        result["sponsorblock_segments"] = [s.to_dict() for s in segments]
        return result
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=_format_youtube_error(exc)) from exc
    except Exception as exc:
        logger.exception("YouTube inspect failed for %s", url)
        raise HTTPException(status_code=500, detail=_format_youtube_error(exc)) from exc


@router.api_route("/api/youtube/hls/{session_id}/index.m3u8", methods=["GET", "HEAD"])
async def youtube_hls_playlist_endpoint(
    session_id: str,
    request: Request,
    engine: YouTubeEngine = Depends(get_youtube_engine),
) -> Response:
    session = engine.get_session(session_id)
    if session is None or session.mode != "hls" or session.duration <= 0:
        raise HTTPException(status_code=404, detail="YouTube HLS 会话不存在或已过期")
    if request.method == "GET":
        session.startup.mark(session_id, "tv_playlist_request")
    return playlist_response(request.method, build_hls_vod_manifest(session.duration), cache_control="no-store")


@router.api_route("/api/youtube/hls/{session_id}/{segment_name}", methods=["GET", "HEAD"])
async def youtube_hls_segment_endpoint(
    session_id: str,
    segment_name: str,
    request: Request,
    engine: YouTubeEngine = Depends(get_youtube_engine),
) -> Response:
    match = _HLS_SEG_NAME_RE.match(segment_name)
    if not match:
        raise HTTPException(status_code=404, detail="无效的 HLS 分片名称")

    seg_index = int(match.group(1))
    session = engine.get_session(session_id)
    if session and request.method == "GET":
        session.startup.mark(session_id, "tv_segment_request")
    try:
        seg_path = await engine.ensure_hls_segment(session_id, seg_index)
    except (KeyError, IndexError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except asyncio.CancelledError as exc:
        raise HTTPException(status_code=409, detail="分片请求已被新的跳转操作取代") from exc

    seg_headers = {
        "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "*",
        "transferMode.dlna.org": "Streaming",
    }

    if request.method == "HEAD":
        try:
            total_size = seg_path.stat().st_size
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="HLS 分片已被清理") from exc
        return Response(
            status_code=200,
            media_type="video/mp2t",
            headers={"Accept-Ranges": "bytes", **seg_headers, "Content-Length": str(total_size)},
        )

    try:
        data = await asyncio.to_thread(seg_path.read_bytes)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="HLS 分片已被清理") from exc

    if session:
        session.startup.mark(session_id, "first_response_bytes")
    return bytes_response(request, data, "video/mp2t", seg_headers)


@router.api_route("/api/youtube/stream/{session_id}", methods=["GET", "HEAD"])
async def stream_youtube_endpoint(
    session_id: str,
    request: Request,
    start: float | None = Query(default=None, ge=0.0),
    engine: YouTubeEngine = Depends(get_youtube_engine),
) -> Response:
    clean_id = session_id.split(".", 1)[0]
    session = engine.get_session(clean_id)
    if session is None:
        raise HTTPException(status_code=404, detail="YouTube 流会话不存在或已过期")

    if session.mode != "mkv" or (session.revision and request.query_params.get("rev") != str(session.revision)):
        raise HTTPException(status_code=409, detail="播放位置已改变，请使用新的投屏地址")
    headers = _live_stream_headers()
    if request.method == "HEAD":
        return Response(status_code=200, media_type=session.mime_type, headers=headers)

    return StreamingResponse(
        engine.stream_session(clean_id, start=start),
        status_code=200,
        media_type=session.mime_type,
        headers=headers,
    )
