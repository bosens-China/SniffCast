"""FastAPI routes for magnet inspection, casting, and FFmpeg subtitle mux streaming."""

from __future__ import annotations

import sys
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from backend.magnet_models import CastMagnetRequest, InspectMagnetRequest

router = APIRouter()


def _mod() -> Any:
    return sys.modules["backend.magnet_engine"]


def _dlna_stream_headers() -> dict[str, str]:
    return {
        "transferMode.dlna.org": "Streaming",
        "contentFeatures.dlna.org": "DLNA.ORG_OP=00;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000",
        "Cache-Control": "no-store",
    }


@router.post("/api/magnet/inspect")
async def api_inspect_magnet(req: InspectMagnetRequest) -> dict[str, Any]:
    try:
        return await _mod().magnet_engine.inspect_magnet(req.magnet_uri)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"解析磁力链接失败: {exc}") from exc


@router.post("/api/cast/magnet")
async def api_cast_magnet(req: CastMagnetRequest) -> dict[str, Any]:
    try:
        return await _mod().magnet_engine.cast_magnet(
            magnet_uri=req.magnet_uri,
            title=req.title,
            file_index=req.file_index,
            subtitle_mode=req.subtitle_mode,
            subtitle_track_id=req.subtitle_track_id,
            device_target=req.device_target,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"磁力投屏失败: {exc}") from exc


@router.api_route("/api/magnet/mux/{session_id}.mkv", methods=["GET", "HEAD"])
async def api_magnet_mux_mkv(session_id: str, request: Request) -> Response:
    engine = _mod().magnet_engine
    session = engine.get_session(session_id)
    if session is None or session.mode != "external_soft":
        raise HTTPException(status_code=404, detail="Magnet soft-subtitle mux session not found")

    headers = _dlna_stream_headers()
    if request.method == "HEAD":
        return Response(status_code=200, media_type="video/x-matroska", headers=headers)

    return StreamingResponse(
        engine.stream_mux_session(session),
        status_code=200,
        media_type="video/x-matroska",
        headers=headers,
    )


@router.api_route("/api/magnet/mux/{session_id}.mp4", methods=["GET", "HEAD"])
async def api_magnet_mux_mp4(session_id: str, request: Request) -> Response:
    engine = _mod().magnet_engine
    session = engine.get_session(session_id)
    if session is None or session.mode != "burn_in":
        raise HTTPException(status_code=404, detail="Magnet burn-in mux session not found")

    headers = _dlna_stream_headers()
    if request.method == "HEAD":
        return Response(status_code=200, media_type="video/mp4", headers=headers)

    return StreamingResponse(
        engine.stream_mux_session(session),
        status_code=200,
        media_type="video/mp4",
        headers=headers,
    )
