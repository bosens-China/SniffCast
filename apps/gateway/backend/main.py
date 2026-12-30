"""SniffCast FastAPI gateway server entrypoint (`uvicorn backend.main:app`)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

from backend import __version__
from backend.api.control import cleanup_other_engines, create_control_router, enrich_status
from backend.api.gateway import create_gateway_router
from backend.catalog.autonext import auto_next_manager
from backend.catalog.routes import router as catalog_router
from backend.catalog.service import catalog_service
from backend.core.config import config_manager, configure_gateway_logging
from backend.core.http import CHROME_EXTENSION_ORIGIN_PATTERN
from backend.dlna.controller import dlna_controller
from backend.local import routes as local_media
from backend.magnet.engine import magnet_engine
from backend.magnet.installer import torrserver_installer
from backend.magnet.routes import router as magnet_router
from backend.power.routes import router as power_router
from backend.power.service import host_power_service
from backend.proxy.manager import proxy_manager
from backend.proxy.routes import router as proxy_router
from backend.sniff.manager import sniff_manager
from backend.sniff.routes import router as sniff_router
from backend.youtube.engine import youtube_engine
from backend.youtube.routes import router as youtube_router

__all__ = ["app"]

LOG_FILE = configure_gateway_logging()
logger = logging.getLogger("sniffcast.main")
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _is_dev_mode() -> bool:
    return os.getenv("SNIFFCAST_DEV_MODE", "").strip().lower() in ("1", "true", "yes")


class ConnectionManager:
    def __init__(
        self,
        get_initial_status: Callable[[], dict[str, Any]],
        enrich_fn: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self._clients: set[WebSocket] = set()
        self._job_subscriptions: dict[WebSocket, set[str]] = {}
        self._get_initial_status = get_initial_status
        self._enrich_status = enrich_fn

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)
        self._job_subscriptions[ws] = set()
        await ws.send_json({"type": "status", "data": self._enrich_status(self._get_initial_status())})

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)
        self._job_subscriptions.pop(ws, None)

    def subscribe_sniff(self, ws: WebSocket, job_id: str) -> None:
        clean_id = job_id.strip()
        if clean_id and ws in self._clients:
            self._job_subscriptions.setdefault(ws, set()).add(clean_id)

    def unsubscribe_sniff(self, ws: WebSocket, job_id: str) -> None:
        clean_id = job_id.strip()
        if clean_id and ws in self._job_subscriptions:
            self._job_subscriptions[ws].discard(clean_id)

    async def broadcast_event(self, event_type: str, data: dict[str, Any]) -> None:
        if not self._clients:
            return
        if event_type == "sniff_job":
            job_id = str(data.get("job_id") or "")
            if not job_id:
                return
            targets = [ws for ws in list(self._clients) if job_id in self._job_subscriptions.get(ws, ())]
        else:
            targets = list(self._clients)
        if not targets:
            return
        payload = {"type": event_type, "data": data}
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    async def broadcast_status(self, status: dict[str, Any]) -> None:
        await self.broadcast_event("status", self._enrich_status(status))

    async def broadcast_devices(self, payload: dict[str, Any]) -> None:
        await self.broadcast_event("devices", payload)


def _enrich_status(status: dict[str, Any]) -> dict[str, Any]:
    return enrich_status(status, dlna=dlna_controller, magnet=magnet_engine, youtube=youtube_engine)


ws_manager = ConnectionManager(lambda: dlna_controller.get_status(), _enrich_status)


async def _cleanup_other_engines(next_source_type: str, device_location: str | None = None) -> None:
    await cleanup_other_engines(
        next_source_type,
        device_location,
        dlna=dlna_controller,
        magnet=magnet_engine,
        youtube=youtube_engine,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    dlna_controller.add_listener(ws_manager.broadcast_status)
    dlna_controller.add_listener(auto_next_manager.on_status_update)
    dlna_controller.add_device_listener(ws_manager.broadcast_devices)
    dlna_controller.set_status_enricher(_enrich_status)
    dlna_controller.set_before_cast_hook(_cleanup_other_engines)
    auto_next_manager.configure(
        sniff_mgr=sniff_manager,
        proxy_mgr=proxy_manager,
        dlna=dlna_controller,
        mark_watched_fn=catalog_service.mark_episode_watched,
        broadcast_fn=lambda: dlna_controller._broadcast_status(force=True),
    )
    sniff_manager.set_event_broadcaster(ws_manager.broadcast_event)
    torrserver_installer.set_event_broadcaster(ws_manager.broadcast_event)
    host_power_service.set_event_broadcaster(ws_manager.broadcast_event)
    await dlna_controller.start()
    try:
        await magnet_engine.start()
    except Exception as exc:
        logger.warning("Magnet engine startup skipped/failed: %r", exc)
    await youtube_engine.start()
    media_cleanup = asyncio.create_task(local_media.cleanup_loop())
    if _is_dev_mode():
        logger.info("SniffCast dev gateway ready | API: %s (open H5 via Vite terminal URL)", config_manager.config.base_url())
    else:
        logger.info("SniffCast ready | Gateway: %s", config_manager.config.base_url())
    try:
        yield
    finally:
        await local_media.shutdown(media_cleanup)
        host_power_service.set_event_broadcaster(None)
        torrserver_installer.set_event_broadcaster(None)
        sniff_manager.set_event_broadcaster(None)
        dlna_controller.set_before_cast_hook(None)
        dlna_controller.set_status_enricher(None)
        dlna_controller.remove_device_listener(ws_manager.broadcast_devices)
        dlna_controller.remove_listener(auto_next_manager.on_status_update)
        dlna_controller.remove_listener(ws_manager.broadcast_status)
        for name, stopper in (
            ("auto_next_manager", auto_next_manager.aclose),
            ("host_power_service", host_power_service.aclose),
            ("sniff_manager", sniff_manager.aclose),
            ("youtube_engine", youtube_engine.stop),
            ("magnet_engine", magnet_engine.stop),
            ("proxy_manager", proxy_manager.aclose),
            ("dlna_controller", dlna_controller.stop),
        ):
            try:
                await stopper()
            except Exception as exc:
                logger.warning("Shutdown cleanup error for %s: %s", name, exc)


app = FastAPI(title="SniffCast Gateway", version=__version__, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=CHROME_EXTENSION_ORIGIN_PATTERN,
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
app.include_router(
    create_control_router(
        get_dlna=lambda: dlna_controller,
        get_magnet=lambda: magnet_engine,
        get_youtube=lambda: youtube_engine,
        enrich_fn=_enrich_status,
    )
)
app.include_router(proxy_router)
app.include_router(magnet_router)
app.include_router(youtube_router)
app.include_router(sniff_router)
app.include_router(catalog_router)
app.include_router(power_router)
app.include_router(local_media.router)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws_manager.connect(ws)
    try:
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                await ws.send_json({"type": "pong"})
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if isinstance(msg, dict):
                msg_type = msg.get("type")
                job_id = msg.get("job_id")
                if msg_type == "subscribe_sniff" and isinstance(job_id, str):
                    ws_manager.subscribe_sniff(ws, job_id)
                elif msg_type == "unsubscribe_sniff" and isinstance(job_id, str):
                    ws_manager.unsubscribe_sniff(ws, job_id)
    except (WebSocketDisconnect, Exception):
        ws_manager.disconnect(ws)


def _require_static(filename: str) -> Path:
    target = STATIC_DIR / filename
    if not target.is_file():
        raise HTTPException(
            status_code=503,
            detail="局域网遥控台前端尚未构建，请先在仓库根目录运行 `pnpm run build`。",
        )
    return target


@app.get("/")
async def index() -> Response:
    if _is_dev_mode():
        return JSONResponse(
            {
                "mode": "dev",
                "service": "sniffcast-gateway",
                "message": "开发模式下后端仅提供 API 与流媒体服务，请使用 Vite 终端输出的实际地址访问前端页面。",
                "health": "/api/health",
            }
        )
    return FileResponse(_require_static("index.html"))


@app.get("/manifest.json")
async def pwa_manifest() -> FileResponse:
    return FileResponse(
        _require_static("manifest.json"),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/sw.js")
async def pwa_service_worker() -> FileResponse:
    return FileResponse(
        _require_static("sw.js"),
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache",
            "Service-Worker-Allowed": "/",
        },
    )


@app.get("/icon.svg")
async def pwa_icon() -> FileResponse:
    return FileResponse(_require_static("icon.svg"), media_type="image/svg+xml")


@app.get("/icons/{icon_name:path}")
async def pwa_icon_asset(icon_name: str) -> FileResponse:
    icons_root = (STATIC_DIR / "icons").resolve()
    target = (icons_root / icon_name).resolve()
    if not target.is_relative_to(icons_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="图标资源不存在")
    suffix = target.suffix.lower()
    media_type = "image/png" if suffix == ".png" else "image/svg+xml" if suffix == ".svg" else None
    return FileResponse(
        target,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=604800"},
    )


@app.get("/assets/{asset_path:path}")
async def static_asset(asset_path: str) -> FileResponse:
    assets_root = (STATIC_DIR / "assets").resolve()
    target = (assets_root / asset_path).resolve()
    if not target.is_relative_to(assets_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="静态资源不存在")
    return FileResponse(target)


_SPA_RESERVED_PREFIXES = frozenset({"api", "proxy", "media", "ws", "assets", "icons"})


@app.get("/{full_path:path}")
async def spa_fallback(full_path: str) -> Response:
    first_segment = full_path.split("/", 1)[0].lower()
    last_segment = full_path.rsplit("/", 1)[-1]
    if first_segment in _SPA_RESERVED_PREFIXES or "." in last_segment:
        raise HTTPException(status_code=404, detail="资源不存在")
    if _is_dev_mode():
        return JSONResponse(
            {
                "mode": "dev",
                "service": "sniffcast-gateway",
                "message": "开发模式下后端仅提供 API 与流媒体服务，请使用 Vite 终端输出的实际地址访问前端页面。",
                "health": "/api/health",
            }
        )
    return FileResponse(_require_static("index.html"))
