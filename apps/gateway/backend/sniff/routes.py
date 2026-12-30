"""FastAPI routes for webpage/link sniffing jobs, casting captured media, and Chrome login auth."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from backend.api.control import enrich_status
from backend.core.http import check_request_origin
from backend.dlna.controller import DLNAController, get_dlna_controller
from backend.magnet.engine import magnet_engine
from backend.proxy.manager import ProxyManager, get_proxy_manager
from backend.sniff.manager import SniffManager, get_sniff_manager
from backend.sniff.models import (
    AuthWindowConflictError,
    CastSniffMediaRequest,
    CreateSniffJobRequest,
    OpenBrowserAuthRequest,
    SsrfBlockedError,
)
from backend.youtube.engine import youtube_engine

logger = logging.getLogger("sniffcast.sniff")
router = APIRouter()


@router.post("/api/sniff/jobs")
async def create_sniff_job(
    req: CreateSniffJobRequest,
    mgr: SniffManager = Depends(get_sniff_manager),
    proxy_mgr: ProxyManager = Depends(get_proxy_manager),
) -> dict[str, Any]:
    try:
        return await mgr.create_job(req.url, force_browser=req.force_browser, proxy_mgr=proxy_mgr)
    except SsrfBlockedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AuthWindowConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to create sniff job for %s", req.url)
        raise HTTPException(status_code=500, detail=f"创建解析任务失败: {exc}") from exc


@router.get("/api/sniff/jobs/{job_id}")
async def get_sniff_job(
    job_id: str,
    mgr: SniffManager = Depends(get_sniff_manager),
) -> dict[str, Any]:
    snapshot = mgr.get_job(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="解析任务不存在或已过期")
    return snapshot


@router.post("/api/sniff/jobs/{job_id}/cancel")
async def cancel_sniff_job(
    job_id: str,
    mgr: SniffManager = Depends(get_sniff_manager),
) -> dict[str, Any]:
    try:
        return await mgr.cancel_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0] if exc.args else "解析任务不存在")) from exc


@router.post("/api/sniff/cast")
async def cast_sniff_media(
    req: CastSniffMediaRequest,
    mgr: SniffManager = Depends(get_sniff_manager),
    proxy_mgr: ProxyManager = Depends(get_proxy_manager),
    dlna: DLNAController = Depends(get_dlna_controller),
) -> dict[str, Any]:
    try:
        status = await mgr.cast_media(
            job_id=req.job_id,
            media_id=req.media_id,
            variant_url=req.variant_url,
            title=req.title,
            poster_url=req.poster_url,
            start_position=req.start_position,
            device_target=req.device_target,
            proxy_mgr=proxy_mgr,
            dlna=dlna,
        )
        return enrich_status(status, dlna=dlna, magnet=magnet_engine, youtube=youtube_engine)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0] if exc.args else "媒体资源不存在")) from exc
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Sniff cast failed for job=%s media=%s", req.job_id, req.media_id)
        raise HTTPException(status_code=500, detail=f"投屏失败: {exc}") from exc


@router.get("/api/sniff/auth/status", dependencies=[Depends(check_request_origin)])
async def get_browser_auth_status(
    mgr: SniffManager = Depends(get_sniff_manager),
) -> dict[str, Any]:
    return mgr.get_auth_status()


@router.post("/api/sniff/auth/open", dependencies=[Depends(check_request_origin)])
async def open_browser_auth(
    req: OpenBrowserAuthRequest | None = None,
    mgr: SniffManager = Depends(get_sniff_manager),
) -> dict[str, Any]:
    target_url = (req.url if req else "https://www.youtube.com").strip() or "https://www.youtube.com"
    try:
        return await mgr.open_auth_window(target_url)
    except (SsrfBlockedError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to open Chrome login window")
        raise HTTPException(status_code=500, detail=f"打开登录窗口失败: {exc}") from exc


@router.post("/api/sniff/auth/complete", dependencies=[Depends(check_request_origin)])
async def complete_browser_auth(
    mgr: SniffManager = Depends(get_sniff_manager),
) -> dict[str, Any]:
    try:
        return await mgr.complete_auth()
    except Exception as exc:
        logger.exception("Failed to complete Chrome login")
        raise HTTPException(status_code=500, detail=f"保存登录状态失败: {exc}") from exc


@router.post("/api/sniff/auth/clear", dependencies=[Depends(check_request_origin)])
async def clear_browser_auth(
    mgr: SniffManager = Depends(get_sniff_manager),
) -> dict[str, Any]:
    try:
        return await mgr.clear_auth()
    except Exception as exc:
        logger.exception("Failed to clear Chrome login profile")
        raise HTTPException(status_code=500, detail=f"清除登录数据失败: {exc}") from exc
