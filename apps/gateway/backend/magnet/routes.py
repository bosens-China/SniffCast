"""FastAPI routes for magnet inspection, casting, and FFmpeg subtitle mux streaming."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from backend.core.http import dlna_headers
from backend.magnet.engine import MagnetEngine, get_magnet_engine
from backend.magnet.installer import torrserver_installer
from backend.magnet.metadata.uri import extract_info_hash
from backend.magnet.models import CastMagnetRequest, InspectMagnetRequest

logger = logging.getLogger("sniffcast.magnet")
router = APIRouter()


def _mux_headers() -> dict[str, str]:
    return {**dlna_headers(seekable=False), "Cache-Control": "no-store"}


def _serve_mux_response(
    engine: MagnetEngine,
    session_id: str,
    request: Request,
    *,
    expected_mode: Literal["external_soft", "burn_in"],
    media_type: str,
    not_found_detail: str,
) -> Response:
    session = engine.get_session(session_id)
    if session is None or session.mode != expected_mode:
        raise HTTPException(status_code=404, detail=not_found_detail)
    headers = _mux_headers()
    if request.method == "HEAD":
        return Response(status_code=200, media_type=media_type, headers=headers)
    return StreamingResponse(
        engine.stream_mux_session(session),
        status_code=200,
        media_type=media_type,
        headers=headers,
    )


@router.get("/api/magnet/torrserver/status")
async def api_torrserver_status(
    engine: MagnetEngine = Depends(get_magnet_engine),
) -> dict[str, Any]:
    return await torrserver_installer.get_status(engine)


@router.post("/api/magnet/torrserver/install")
async def api_torrserver_install(
    engine: MagnetEngine = Depends(get_magnet_engine),
) -> dict[str, Any]:
    return await torrserver_installer.start_install(engine)


def _safe_magnet_hash(magnet_uri: str) -> str:
    try:
        return extract_info_hash(magnet_uri)[:12]
    except ValueError:
        return "invalid"


@router.post("/api/magnet/inspect")
async def api_inspect_magnet(
    req: InspectMagnetRequest,
    engine: MagnetEngine = Depends(get_magnet_engine),
) -> dict[str, Any]:
    try:
        return await engine.inspect_magnet(req.magnet_uri)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError as exc:
        logger.warning("Magnet inspect timeout | hash=%s | %s", _safe_magnet_hash(req.magnet_uri), exc)
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Magnet inspect failed | hash=%s | %s", _safe_magnet_hash(req.magnet_uri), exc)
        raise HTTPException(status_code=500, detail=f"解析磁力链接失败: {exc}") from exc


@router.post("/api/cast/magnet")
async def api_cast_magnet(
    req: CastMagnetRequest,
    engine: MagnetEngine = Depends(get_magnet_engine),
) -> dict[str, Any]:
    try:
        return await engine.cast_magnet(
            magnet_uri=req.magnet_uri,
            title=req.title,
            file_index=req.file_index,
            subtitle_mode=req.subtitle_mode,
            subtitle_track_id=req.subtitle_track_id,
            poster_url=req.poster_url,
            start_position=req.start_position,
            device_target=req.device_target,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError as exc:
        logger.warning(
            "Magnet cast timeout | hash=%s title=%r | %s",
            _safe_magnet_hash(req.magnet_uri),
            req.title,
            exc,
        )
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning(
            "Magnet cast failed | hash=%s title=%r | %s",
            _safe_magnet_hash(req.magnet_uri),
            req.title,
            exc,
        )
        raise HTTPException(status_code=500, detail=f"磁力投屏失败: {exc}") from exc


@router.api_route("/api/magnet/mux/{session_id}.mkv", methods=["GET", "HEAD"])
async def api_magnet_mux_mkv(
    session_id: str,
    request: Request,
    engine: MagnetEngine = Depends(get_magnet_engine),
) -> Response:
    return _serve_mux_response(
        engine,
        session_id,
        request,
        expected_mode="external_soft",
        media_type="video/x-matroska",
        not_found_detail="Magnet soft-subtitle mux session not found",
    )


@router.api_route("/api/magnet/mux/{session_id}.mp4", methods=["GET", "HEAD"])
async def api_magnet_mux_mp4(
    session_id: str,
    request: Request,
    engine: MagnetEngine = Depends(get_magnet_engine),
) -> Response:
    return _serve_mux_response(
        engine,
        session_id,
        request,
        expected_mode="burn_in",
        media_type="video/mp4",
        not_found_detail="Magnet burn-in mux session not found",
    )
