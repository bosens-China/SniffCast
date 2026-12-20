"""Status, direct/test casting, test media serving, and transport control routes."""

from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from backend.api.schemas import (
    CastTestRequest,
    CastUrlRequest,
    DeviceControlRequest,
    MuteRequest,
    SeekRelativeRequest,
    SeekRequest,
    VolumeRequest,
)
from backend.api.test_media import TEST_MEDIA_DIR, ensure_test_media
from backend.catalog.autonext import auto_next_manager
from backend.core.config import config_manager
from backend.core.http import serve_file
from backend.dlna.controller import DLNAController
from backend.magnet.engine import MagnetEngine
from backend.youtube.engine import YouTubeEngine

logger = logging.getLogger("sniffcast.main")


def enrich_status(
    status: dict[str, Any],
    *,
    dlna: DLNAController,
    magnet: MagnetEngine,
    youtube: YouTubeEngine,
) -> dict[str, Any]:
    enriched = dict(status)
    media = status.get("media")
    source_type = media.get("source_type") if isinstance(media, dict) else None
    dev = status.get("device")
    dev_loc = dev.get("location") if isinstance(dev, dict) else None
    enriched["magnet_stats"] = magnet.get_runtime_stats() if source_type == "magnet" else None
    if source_type == "youtube":
        youtube.note_tv_status(status)
    health_fn = getattr(youtube, "get_stream_health", None)
    enriched["stream_health"] = health_fn() if (source_type == "youtube" and callable(health_fn)) else None
    health = enriched["stream_health"]
    resume_failed = (
        dlna.is_resume_failed(dev_loc) if hasattr(dlna, "is_resume_failed") else dlna.resume_failed
    )
    if health and resume_failed and not health.get("hint"):
        health["hint"] = "未能恢复播放进度，请手动拖动进度条。"
    enriched["catalog_context"] = auto_next_manager.get_context_for_status(enriched)
    return enriched


async def cleanup_other_engines(
    next_source_type: str,
    device_location: str | None = None,
    *,
    dlna: DLNAController,
    magnet: MagnetEngine,
    youtube: YouTubeEngine,
) -> None:
    """When switching source type on a device, stop background engines unused by other devices."""
    if next_source_type != "youtube" and not dlna.has_other_device_with_source_type(
        "youtube", exclude_location=device_location
    ):
        try:
            await youtube.stop_current_stream()
        except Exception as exc:
            logger.debug("YouTube pre-cast cleanup warning: %s", exc)
    if next_source_type != "magnet" and not dlna.has_other_device_with_source_type(
        "magnet", exclude_location=device_location
    ):
        try:
            await magnet.cleanup_active_stream(drop_torrent=False)
        except Exception as exc:
            logger.debug("Magnet pre-cast cleanup warning: %s", exc)


def _call_with_target(fn: Callable[..., Any], *args: Any, target: str | None = None) -> Any:
    return fn(*args, device_target=target) if target else fn(*args)


def create_control_router(
    *,
    get_dlna: Callable[[], DLNAController],
    get_magnet: Callable[[], MagnetEngine],
    get_youtube: Callable[[], YouTubeEngine],
    enrich_fn: Callable[[dict[str, Any]], dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/status")
    async def get_status(device: str | None = Query(default=None)) -> dict[str, Any]:
        ctrl = get_dlna()
        return enrich_fn(_call_with_target(ctrl.get_status, target=device))

    @router.post("/api/cast/url")
    async def cast_url(req: CastUrlRequest) -> dict[str, Any]:
        url = req.url.strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            raise HTTPException(status_code=400, detail="目前仅支持 http:// 或 https:// 直链视频")
        title = req.title.strip() or url.split("/")[-1].split("?")[0] or "SniffCast Video"
        kwargs: dict[str, Any] = {
            "url": url,
            "title": title,
            "mime_type": req.mime_type,
            "subtitle_url": req.subtitle_url,
            "poster_url": req.poster_url,
            "source_type": req.source_type,
            "start_position": req.start_position,
        }
        if req.device_target:
            kwargs["device_target"] = req.device_target
        try:
            return await get_dlna().cast_url(**kwargs)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"投屏失败: {exc}") from exc

    @router.post("/api/cast/test")
    async def cast_test_video(req: CastTestRequest) -> dict[str, Any]:
        try:
            files = await ensure_test_media(mode=req.mode)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        base = config_manager.config.base_url()
        if req.mode == "mkv_softsub":
            media_url, mime, sub_url = f"{base}/media/test/{files['mkv'].name}", "video/x-matroska", None
            title = "SniffCast 测试视频 (MKV 内嵌软字幕)"
        elif req.mode == "mp4_ext_srt":
            media_url, mime = f"{base}/media/test/{files['mp4'].name}", "video/mp4"
            sub_url = f"{base}/media/test/{files['srt'].name}"
            title = "SniffCast 测试视频 (MP4 + 外挂 SRT)"
        else:
            media_url, mime, sub_url = f"{base}/media/test/{files['mp4'].name}", "video/mp4", None
            title = "SniffCast 测试视频 (MP4 720p)"

        kwargs: dict[str, Any] = {
            "url": media_url,
            "title": title,
            "mime_type": mime,
            "subtitle_url": sub_url,
            "source_type": "test",
        }
        if req.device_target:
            kwargs["device_target"] = req.device_target
        try:
            return await get_dlna().cast_url(**kwargs)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"测试投屏失败: {exc}") from exc

    @router.api_route("/media/test/{filename}", methods=["GET", "HEAD"])
    async def serve_test_media(filename: str) -> Response:
        safe_name = Path(filename).name
        target = TEST_MEDIA_DIR / safe_name
        if safe_name.endswith(".mkv"):
            mime = "video/x-matroska"
        elif safe_name.endswith(".srt"):
            mime = "text/srt; charset=utf-8"
        else:
            mime = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        return serve_file(target, mime)

    @router.post("/api/control/play")
    async def control_play(req: DeviceControlRequest | None = None) -> dict[str, Any]:
        try:
            return await _call_with_target(get_dlna().play, target=req.device_target if req else None)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/control/pause")
    async def control_pause(req: DeviceControlRequest | None = None) -> dict[str, Any]:
        try:
            return await _call_with_target(get_dlna().pause, target=req.device_target if req else None)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/control/stop")
    async def control_stop(req: DeviceControlRequest | None = None) -> dict[str, Any]:
        ctrl, magnet, youtube = get_dlna(), get_magnet(), get_youtube()
        target = req.device_target if req else None
        current = _call_with_target(ctrl.get_status, target=target)
        dev_loc = (current.get("device") or {}).get("location") if isinstance(current, dict) else None
        source_type = (current.get("media") or {}).get("source_type") if isinstance(current, dict) else None
        auto_next_manager.clear_device(dev_loc)

        if source_type == "youtube" or not ctrl.has_other_device_with_source_type(
            "youtube", exclude_location=dev_loc
        ):
            try:
                await youtube.stop_current_stream()
            except Exception as exc:
                logger.warning("Stop cleanup warning for youtube_engine: %s", exc)
        if source_type == "magnet" or not ctrl.has_other_device_with_source_type(
            "magnet", exclude_location=dev_loc
        ):
            try:
                await magnet.cleanup_active_stream()
            except Exception as exc:
                logger.warning("Stop cleanup warning for magnet_engine: %s", exc)
        try:
            return enrich_fn(await _call_with_target(ctrl.stop_playback, target=target))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/control/seek")
    async def control_seek(req: SeekRequest) -> dict[str, Any]:
        try:
            virtual_res = await get_youtube().handle_virtual_seek(req.seconds, device_target=req.device_target)
            if virtual_res is not None:
                return enrich_fn(virtual_res)
            return enrich_fn(await _call_with_target(get_dlna().seek, req.seconds, target=req.device_target))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/control/seek_relative")
    async def control_seek_relative(req: SeekRelativeRequest) -> dict[str, Any]:
        try:
            virtual_res = await get_youtube().handle_virtual_seek_relative(
                req.delta, device_target=req.device_target
            )
            if virtual_res is not None:
                return enrich_fn(virtual_res)
            return enrich_fn(
                await _call_with_target(get_dlna().seek_relative, req.delta, target=req.device_target)
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/control/volume")
    async def control_volume(req: VolumeRequest) -> dict[str, Any]:
        try:
            return await _call_with_target(get_dlna().set_volume, req.volume, target=req.device_target)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/control/mute")
    async def control_mute(req: MuteRequest) -> dict[str, Any]:
        try:
            return await _call_with_target(get_dlna().set_mute, req.muted, target=req.device_target)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
