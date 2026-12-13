"""Device management, config, health, logs, and history routes for SniffCast Gateway."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from backend.api_schemas import ConfigPatchRequest, DeviceSelectRequest
from backend.config import config_manager, list_ipv4_candidates
from backend.dlna_controller import DLNAController
from backend.storage import state_store


def create_gateway_router(
    *,
    get_dlna: Callable[[], DLNAController],
    enrich_status: Callable[[dict[str, Any]], dict[str, Any]],
    log_file: Path,
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/health")
    async def health() -> dict[str, Any]:
        cfg = config_manager.config
        return {
            "ok": True,
            "version": "0.1.0",
            "lan_ip": cfg.resolved_lan_ip(),
            "base_url": cfg.base_url(),
            "log_file": str(log_file),
        }

    @router.get("/api/config")
    async def get_config() -> dict[str, Any]:
        cfg = config_manager.config
        return {
            "config": cfg.model_dump(),
            "resolved_lan_ip": cfg.resolved_lan_ip(),
            "base_url": cfg.base_url(),
            "network_candidates": list_ipv4_candidates(),
        }

    @router.post("/api/config")
    async def update_config(req: ConfigPatchRequest) -> dict[str, Any]:
        updated = config_manager.update(req.model_dump(exclude_none=True))
        return {
            "config": updated.model_dump(),
            "resolved_lan_ip": updated.resolved_lan_ip(),
            "base_url": updated.base_url(),
        }

    @router.get("/api/devices")
    async def list_devices() -> dict[str, Any]:
        ctrl = get_dlna()
        devices = ctrl.list_devices()
        status = ctrl.get_status()
        return {
            "devices": devices,
            "selected": status["device"],
            "connected": status["connected"],
            "locked_single_device": len(devices) == 1,
        }

    @router.post("/api/devices/scan")
    async def scan_devices(timeout: int | None = None) -> dict[str, Any]:
        ctrl = get_dlna()
        devices = await ctrl.discover(timeout=timeout, auto_select=True)
        status = ctrl.get_status()
        return {
            "devices": devices,
            "selected": status["device"],
            "connected": status["connected"],
            "locked_single_device": len(devices) == 1,
        }

    @router.post("/api/devices/select")
    async def select_device(req: DeviceSelectRequest) -> dict[str, Any]:
        ctrl = get_dlna()
        try:
            selected = await ctrl.select_device(req.target.strip())
            return {"selected": selected, "status": enrich_status(ctrl.get_status())}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/devices/add")
    async def add_device(req: DeviceSelectRequest) -> dict[str, Any]:
        ctrl = get_dlna()
        try:
            device = await ctrl.add_device(req.target.strip())
            devices = ctrl.list_devices()
            status = ctrl.get_status()
            return {
                "device": device,
                "devices": devices,
                "selected": status["device"],
                "connected": status["connected"],
                "locked_single_device": len(devices) == 1,
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/devices/remove")
    async def remove_device(req: DeviceSelectRequest) -> dict[str, Any]:
        ctrl = get_dlna()
        try:
            removed = await ctrl.remove_device(req.target.strip())
            if not removed:
                raise HTTPException(status_code=404, detail="未找到要移除的设备")
            devices = ctrl.list_devices()
            status = ctrl.get_status()
            return {
                "ok": True,
                "devices": devices,
                "selected": status["device"],
                "connected": status["connected"],
                "locked_single_device": len(devices) == 1,
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/devices/capabilities")
    async def device_capabilities(refresh: bool = False) -> dict[str, Any]:
        try:
            return await get_dlna().get_protocol_info(force_refresh=refresh)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/history")
    async def get_history() -> dict[str, Any]:
        return {"items": state_store.list_history()}

    @router.delete("/api/history/{item_id}")
    async def delete_history(item_id: str) -> JSONResponse:
        if not state_store.delete_history(item_id):
            raise HTTPException(status_code=404, detail="History item not found")
        return JSONResponse({"ok": True})

    return router
