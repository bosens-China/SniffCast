"""Device management, config, health, logs, and history routes for SniffCast Gateway."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from backend import __version__
from backend.api.schemas import ConfigPatchRequest, DeviceSelectRequest
from backend.catalog.models import DEFAULT_4KVM_URL, DEFAULT_CILIXIONG_URL, parse_site_origin
from backend.core.config import config_manager, list_ipv4_candidates
from backend.core.http import check_request_origin
from backend.core.storage import state_store
from backend.dlna.controller import DLNAController
from backend.dlna.scan import build_devices_payload
from backend.sniff.models import SsrfBlockedError, validate_public_http_url_async

_LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def _devices_payload(ctrl: DLNAController, devices: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return build_devices_payload(ctrl, devices)


def read_local_logs(request: Request, log_file: Path, *, lines: int = 120) -> dict[str, Any]:
    client_host = request.client.host if request.client else ""
    if client_host not in _LOCAL_HOSTS:
        raise HTTPException(status_code=403, detail="仅允许本机访问日志接口")
    if not log_file.exists():
        return {"log_file": str(log_file), "lines": []}
    content = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    return {
        "log_file": str(log_file),
        "total_lines": len(content),
        "lines": content[-lines:],
    }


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
            "version": __version__,
            "lan_ip": cfg.resolved_lan_ip(),
            "base_url": cfg.base_url(),
            "log_file": str(log_file),
        }

    @router.get("/api/logs", dependencies=[Depends(check_request_origin)])
    async def get_logs(
        request: Request,
        lines: int = Query(default=120, ge=10, le=1000),
    ) -> dict[str, Any]:
        return read_local_logs(request, log_file, lines=lines)

    @router.get("/api/config", dependencies=[Depends(check_request_origin)])
    async def get_config() -> dict[str, Any]:
        cfg = config_manager.config
        return {
            "config": cfg.model_dump(),
            "resolved_lan_ip": cfg.resolved_lan_ip(),
            "base_url": cfg.base_url(),
            "network_candidates": list_ipv4_candidates(),
        }

    @router.post("/api/config", dependencies=[Depends(check_request_origin)])
    async def update_config(req: ConfigPatchRequest) -> dict[str, Any]:
        patch = req.model_dump(exclude_none=True)
        for field_name, default_url, label in (
            ("catalog_4kvm_url", DEFAULT_4KVM_URL, "4k影视"),
            ("catalog_cilixiong_url", DEFAULT_CILIXIONG_URL, "磁力熊"),
        ):
            if field_name not in patch:
                continue
            raw_val = str(patch[field_name]).strip()
            if not raw_val:
                patch[field_name] = default_url
                continue
            origin = parse_site_origin(raw_val)
            if not origin:
                raise HTTPException(status_code=400, detail=f"{label}站点地址无效，请输入合法的 http(s) 网址")
            try:
                await validate_public_http_url_async(origin)
            except (SsrfBlockedError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"{label}站点地址不可用：{exc}") from exc
            patch[field_name] = origin

        updated = config_manager.update(patch)
        return {
            "config": updated.model_dump(),
            "resolved_lan_ip": updated.resolved_lan_ip(),
            "base_url": updated.base_url(),
            "network_candidates": list_ipv4_candidates(),
        }

    @router.get("/api/devices")
    async def list_devices() -> dict[str, Any]:
        return _devices_payload(get_dlna())

    @router.post("/api/devices/scan")
    async def scan_devices(timeout: int | None = None, auto: bool = False) -> dict[str, Any]:
        ctrl = get_dlna()
        devices = await ctrl.discover(timeout=timeout, auto_select=True, auto=auto)
        return _devices_payload(ctrl, devices)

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
            return {"device": device, **_devices_payload(ctrl)}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/devices/remove")
    async def remove_device(req: DeviceSelectRequest) -> dict[str, Any]:
        ctrl = get_dlna()
        try:
            removed = await ctrl.remove_device(req.target.strip())
            if not removed:
                raise HTTPException(status_code=404, detail="未找到要移除的设备")
            return {"ok": True, **_devices_payload(ctrl)}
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

    @router.delete("/api/history")
    async def clear_history() -> JSONResponse:
        state_store.clear_history()
        return JSONResponse({"ok": True, "items": []})

    @router.delete("/api/history/{item_id}")
    async def delete_history(item_id: str) -> JSONResponse:
        if not state_store.delete_history(item_id):
            raise HTTPException(status_code=404, detail="History item not found")
        return JSONResponse({"ok": True})

    return router
