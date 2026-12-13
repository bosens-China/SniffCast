"""SniffCast FastAPI gateway server entrypoint (`uvicorn backend.main:app`)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.control import cleanup_other_engines, create_control_router, enrich_status
from backend.api.gateway import create_gateway_router
from backend.core.config import config_manager, configure_gateway_logging
from backend.dlna.controller import dlna_controller
from backend.magnet.engine import magnet_engine
from backend.magnet.routes import router as magnet_router
from backend.proxy.manager import proxy_manager
from backend.proxy.routes import router as proxy_router
from backend.youtube.engine import youtube_engine
from backend.youtube.routes import router as youtube_router

__all__ = ["app"]

LOG_FILE = configure_gateway_logging()
logger = logging.getLogger("sniffcast.main")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class ConnectionManager:
    def __init__(
        self,
        get_initial_status: Callable[[], dict[str, Any]],
        enrich_fn: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self._clients: set[WebSocket] = set()
        self._get_initial_status = get_initial_status
        self._enrich_status = enrich_fn

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)
        await ws.send_json({"type": "status", "data": self._enrich_status(self._get_initial_status())})

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast_status(self, status: dict[str, Any]) -> None:
        if not self._clients:
            return
        payload = {"type": "status", "data": self._enrich_status(status)}
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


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
    dlna_controller.set_status_enricher(_enrich_status)
    dlna_controller.set_before_cast_hook(_cleanup_other_engines)
    await dlna_controller.start()
    try:
        await magnet_engine.start()
    except Exception as exc:
        logger.warning("Magnet engine startup skipped/failed: %r", exc)
    await youtube_engine.start()
    logger.info("SniffCast ready | Remote UI: %s", config_manager.config.base_url())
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


def _require_static(filename: str) -> Path:
    target = STATIC_DIR / filename
    if not target.is_file():
        raise HTTPException(
            status_code=503,
            detail="局域网遥控台前端尚未构建，请先在仓库根目录运行 `pnpm run build`。",
        )
    return target


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(_require_static("index.html"))


@app.get("/manifest.json")
async def pwa_manifest() -> FileResponse:
    return FileResponse(_require_static("manifest.json"), media_type="application/manifest+json")
