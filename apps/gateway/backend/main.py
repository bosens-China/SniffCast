"""SniffCast FastAPI gateway server."""

from __future__ import annotations

import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.api_schemas import (
    CastTestRequest,
    CastUrlRequest,
    DeviceControlRequest,
    MuteRequest,
    SeekRelativeRequest,
    SeekRequest,
    VolumeRequest,
)
from backend.config import config_manager
from backend.dlna_controller import dlna_controller
from backend.gateway_routes import create_gateway_router
from backend.http_utils import (
    ConnectionManager,
    configure_gateway_logging,
    parse_range_header as _parse_range_header,
    serve_range_file as _serve_range_file,
)
from backend.magnet_engine import magnet_engine, router as magnet_router
from backend.proxy_hls import proxy_manager, router as proxy_router
from backend.test_media import TEST_MEDIA_DIR, ensure_test_media
from backend.youtube_engine import (
    handle_virtual_seek,
    handle_virtual_seek_relative,
    router as youtube_router,
    youtube_engine,
)

__all__ = ["_parse_range_header", "_serve_range_file", "app"]

LOG_FILE = configure_gateway_logging()
logger = logging.getLogger("sniffcast.main")
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _enrich_status(status: dict[str, Any]) -> dict[str, Any]:
    enriched = dict(status)
    media = status.get("media")
    source_type = media.get("source_type") if isinstance(media, dict) else None
    dev = status.get("device")
    dev_loc = dev.get("location") if isinstance(dev, dict) else None
    enriched["magnet_stats"] = (
        magnet_engine.get_runtime_stats() if source_type == "magnet" else None
    )
    if source_type == "youtube":
        youtube_engine.note_tv_status(status)
    health_fn = getattr(youtube_engine, "get_stream_health", None)
    enriched["stream_health"] = (
        health_fn() if (source_type == "youtube" and callable(health_fn)) else None
    )
    health = enriched["stream_health"]
    resume_failed = (
        dlna_controller.is_resume_failed(dev_loc)
        if hasattr(dlna_controller, "is_resume_failed")
        else dlna_controller.resume_failed
    )
    if health and resume_failed and not health.get("hint"):
        health["hint"] = "未能恢复播放进度，请手动拖动进度条。"
    return enriched


ws_manager = ConnectionManager(lambda: dlna_controller.get_status(), _enrich_status)


async def _cleanup_other_engines(
    next_source_type: str,
    device_location: str | None = None,
) -> None:
    """When switching source type on a device, stop background engines unused by other devices."""
    if next_source_type != "youtube" and not dlna_controller.has_other_device_with_source_type(
        "youtube",
        exclude_location=device_location,
    ):
        try:
            await youtube_engine.stop_current_stream()
        except Exception as exc:
            logger.debug("YouTube pre-cast cleanup warning: %s", exc)
    if next_source_type != "magnet" and not dlna_controller.has_other_device_with_source_type(
        "magnet",
        exclude_location=device_location,
    ):
        try:
            await magnet_engine.cleanup_active_stream(drop_torrent=False)
        except Exception as exc:
            logger.debug("Magnet pre-cast cleanup warning: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    dlna_controller.add_listener(ws_manager.broadcast_status)
    dlna_controller.set_status_enricher(_enrich_status)
    dlna_controller.set_before_cast_hook(_cleanup_other_engines)
    await dlna_controller.start()
    try:
        await magnet_engine.start()
    except Exception as exc:
        logger.warning("Magnet engine startup skipped/failed: %r", exc)
    await youtube_engine.start()
    cfg = config_manager.config
    logger.info("SniffCast ready | Remote UI: %s", cfg.base_url())
    try:
        yield
    finally:
        dlna_controller.set_before_cast_hook(None)
        dlna_controller.set_status_enricher(None)
        dlna_controller.remove_listener(ws_manager.broadcast_status)
        for name, stopper in (
            ("youtube_engine", youtube_engine.stop),
            ("magnet_engine", magnet_engine.stop),
            ("proxy_manager", proxy_manager.aclose),
            ("dlna_controller", dlna_controller.stop),
        ):
            try:
                await stopper()
            except Exception as exc:
                logger.warning("Shutdown cleanup error for %s: %s", name, exc)


app = FastAPI(title="SniffCast Gateway", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(
    create_gateway_router(
        get_dlna=lambda: dlna_controller,
        enrich_status=_enrich_status,
        log_file=LOG_FILE,
    )
)
app.include_router(proxy_router)
app.include_router(magnet_router)
app.include_router(youtube_router)


@app.get("/api/logs")
async def get_logs(
    request: Request,
    lines: int = Query(default=120, ge=10, le=1000),
) -> dict[str, Any]:
    client_host = request.client.host if request.client else ""
    if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="仅允许本机访问日志接口")
    if not LOG_FILE.exists():
        return {"log_file": str(LOG_FILE), "lines": []}
    content = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    return {
        "log_file": str(LOG_FILE),
        "total_lines": len(content),
        "lines": content[-lines:],
    }


@app.get("/api/status")
async def get_status(device: str | None = Query(default=None)) -> dict[str, Any]:
    raw = (
        dlna_controller.get_status(device_target=device)
        if device
        else dlna_controller.get_status()
    )
    return _enrich_status(raw)


@app.post("/api/cast/url")
async def cast_url(req: CastUrlRequest) -> dict[str, Any]:
    url = req.url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(
            status_code=400,
            detail="目前仅支持 http:// 或 https:// 直链视频",
        )
    title = req.title.strip() or url.split("/")[-1].split("?")[0] or "SniffCast Video"
    try:
        kwargs: dict[str, Any] = {
            "url": url,
            "title": title,
            "mime_type": req.mime_type,
            "subtitle_url": req.subtitle_url,
            "source_type": req.source_type,
            "start_position": req.start_position,
        }
        if req.device_target:
            kwargs["device_target"] = req.device_target
        return await dlna_controller.cast_url(**kwargs)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"投屏失败: {exc}") from exc


@app.post("/api/cast/test")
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

    try:
        kwargs: dict[str, Any] = {
            "url": media_url,
            "title": title,
            "mime_type": mime,
            "subtitle_url": sub_url,
            "source_type": "test",
        }
        if req.device_target:
            kwargs["device_target"] = req.device_target
        return await dlna_controller.cast_url(**kwargs)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"测试投屏失败: {exc}") from exc


@app.api_route("/media/test/{filename}", methods=["GET", "HEAD"])
async def serve_test_media(filename: str, request: Request) -> Response:
    safe_name = Path(filename).name
    target = TEST_MEDIA_DIR / safe_name
    if safe_name.endswith(".mkv"):
        mime = "video/x-matroska"
    elif safe_name.endswith(".srt"):
        mime = "text/srt; charset=utf-8"
    else:
        mime = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    return _serve_range_file(request, target, mime)


@app.post("/api/control/play")
async def control_play(req: DeviceControlRequest | None = None) -> dict[str, Any]:
    try:
        target = req.device_target if req else None
        return await (dlna_controller.play(device_target=target) if target else dlna_controller.play())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/pause")
async def control_pause(req: DeviceControlRequest | None = None) -> dict[str, Any]:
    try:
        target = req.device_target if req else None
        return await (dlna_controller.pause(device_target=target) if target else dlna_controller.pause())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/stop")
async def control_stop(req: DeviceControlRequest | None = None) -> dict[str, Any]:
    target = req.device_target if req else None
    current = (
        dlna_controller.get_status(device_target=target) if target else dlna_controller.get_status()
    )
    dev_loc = (current.get("device") or {}).get("location") if isinstance(current, dict) else None
    source_type = (current.get("media") or {}).get("source_type") if isinstance(current, dict) else None

    if source_type == "youtube" or not dlna_controller.has_other_device_with_source_type(
        "youtube", exclude_location=dev_loc
    ):
        try:
            await youtube_engine.stop_current_stream()
        except Exception as exc:
            logger.warning("Stop cleanup warning for youtube_engine: %s", exc)
    if source_type == "magnet" or not dlna_controller.has_other_device_with_source_type(
        "magnet", exclude_location=dev_loc
    ):
        try:
            await magnet_engine.cleanup_active_stream()
        except Exception as exc:
            logger.warning("Stop cleanup warning for magnet_engine: %s", exc)
    try:
        res = await (
            dlna_controller.stop_playback(device_target=target)
            if target
            else dlna_controller.stop_playback()
        )
        return _enrich_status(res)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/seek")
async def control_seek(req: SeekRequest) -> dict[str, Any]:
    try:
        virtual_res = await handle_virtual_seek(req.seconds, device_target=req.device_target)
        if virtual_res is not None:
            return _enrich_status(virtual_res)
        res = await (
            dlna_controller.seek(req.seconds, device_target=req.device_target)
            if req.device_target
            else dlna_controller.seek(req.seconds)
        )
        return _enrich_status(res)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/seek_relative")
async def control_seek_relative(req: SeekRelativeRequest) -> dict[str, Any]:
    try:
        virtual_res = await handle_virtual_seek_relative(req.delta, device_target=req.device_target)
        if virtual_res is not None:
            return _enrich_status(virtual_res)
        res = await (
            dlna_controller.seek_relative(req.delta, device_target=req.device_target)
            if req.device_target
            else dlna_controller.seek_relative(req.delta)
        )
        return _enrich_status(res)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/volume")
async def control_volume(req: VolumeRequest) -> dict[str, Any]:
    try:
        return await (
            dlna_controller.set_volume(req.volume, device_target=req.device_target)
            if req.device_target
            else dlna_controller.set_volume(req.volume)
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/mute")
async def control_mute(req: MuteRequest) -> dict[str, Any]:
    try:
        return await (
            dlna_controller.set_mute(req.muted, device_target=req.device_target)
            if req.device_target
            else dlna_controller.set_mute(req.muted)
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws_manager.connect(ws)
    try:
        while True:
            if await ws.receive_text() == "ping":
                await ws.send_json({"type": "pong"})
    except (WebSocketDisconnect, Exception):
        ws_manager.disconnect(ws)


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/manifest.json")
async def pwa_manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")
