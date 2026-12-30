"""LAN-only media controls. Only the gateway's own browser may change shares."""

from __future__ import annotations

import asyncio
import re
import secrets
import time
from contextlib import suppress
from ipaddress import ip_address
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from backend.core.config import config_manager
from backend.core.http import (
    CHROME_EXTENSION_ORIGIN_PATTERN,
    HLS_MIME_TYPE,
    bytes_response,
    dlna_headers,
    serve_file,
)
from backend.dlna.controller import dlna_controller
from backend.local import transfers
from backend.local.progressive import serve_upload
from backend.local.video.remainder import remaining_start, verify_tail
from backend.local.video import screen as video
from backend.local.library import MEDIA_TYPES, Browse, browse, resolve_entry, update_share

router = APIRouter()
_CHROME_EXTENSION_ORIGIN_RE = re.compile(CHROME_EXTENSION_ORIGIN_PATTERN)


def _check_lan_origin(request: Request, *, allow_extension: bool = False) -> bool:
    host = request.headers.get("host", "")
    origin = request.headers.get("origin") or ""
    same_origin = origin == f"{request.url.scheme}://{host}"
    ext_origin = allow_extension and bool(_CHROME_EXTENSION_ORIGIN_RE.fullmatch(origin))
    if (not same_origin and not ext_origin) or not request.client:
        raise HTTPException(403, "请通过网关的网页遥控台操作")
    try:
        client = ip_address(request.client.host)
        hostname = request.url.hostname or ""
        if hostname != "localhost" and not ip_address(hostname).is_private:
            raise ValueError
        if client.is_private:
            return client.is_loopback and request.url.hostname in ("localhost", "127.0.0.1", "::1")
    except ValueError:
        pass
    raise HTTPException(403, "仅限局域网访问")


def check_origin(request: Request) -> bool:
    return _check_lan_origin(request, allow_extension=False)


def check_cast_origin(request: Request) -> bool:
    return _check_lan_origin(request, allow_extension=True)


class Change(BaseModel):
    action: Literal["add", "remove"]
    value: str = Field(min_length=1, max_length=4096)


class Cast(BaseModel):
    fit_portrait: bool = True
    library_id: str = Field(default="", max_length=4096)
    upload_id: str = Field(default="", max_length=100)
    device_target: str | None = None
    start_position: float = Field(default=0, ge=0, allow_inf_nan=False)


@router.post("/api/local/browse")
def list_media(req: Browse, admin: bool = Depends(check_origin)) -> dict[str, Any]:
    return browse(req, admin)


@router.post("/api/local/share")
def change_share(req: Change, admin: bool = Depends(check_origin)) -> dict[str, bool]:
    if not admin:
        raise HTTPException(403, "请在网关电脑上通过 127.0.0.1 管理共享目录")
    update_share(req.action, req.value)
    return {"ok": True}


@router.post("/api/local/upload", dependencies=[Depends(check_origin)])
async def upload(request: Request) -> dict[str, str]:
    return {"upload_id": await transfers.receive(request)}


class StartUpload(BaseModel):
    title: str
    size: int


@router.post("/api/local/start", dependencies=[Depends(check_origin)])
async def start_upload(req: StartUpload) -> dict[str, Any]:
    async with transfers.upload_lock:
        token, handle = await transfers.begin(req.title, req.size, chunked=True)
    return {"upload_id": token, "writer": handle.writer, "block": handle.block, "next": 0}


def authorize_writer(token: str, request: Request) -> transfers.Handle:
    handle = transfers.lookup(token)
    key = request.headers.get("x-upload-key", "")
    if not handle.writer or not key.isascii() or not secrets.compare_digest(handle.writer, key):
        raise HTTPException(403, "上传已结束或凭证无效")
    return handle


@router.post("/api/local/goal/{token}/{mode}", dependencies=[Depends(check_origin)])
async def set_goal(token: str, mode: Literal["remaining", "all"], request: Request) -> dict[str, int]:
    handle = authorize_writer(token, request)
    first = 0
    if mode == "remaining":
        status = dlna_controller.get_status(handle.target)
        if not current_media(status, token):
            raise HTTPException(409, "请先在电视上播放这个文件")
        first = await remaining_start(handle, float(status.get("position") or 0))
        authorize_writer(token, request)
    handle.goal = handle.cursor = first
    handle.tail_verified = False
    handle.notify()
    return {"first": first}


def current_media(status: dict[str, Any], token: str) -> bool:
    url = (status.get("media") or {}).get("url") or ""
    return url.partition("/media/local/")[2].split("/", 1)[0] == token


@router.post("/api/local/next/{token}", dependencies=[Depends(check_origin)])
async def next_upload(token: str, request: Request) -> dict[str, Any]:
    handle = authorize_writer(token, request)
    handle.touched = time.monotonic()
    status = dlna_controller.get_status(handle.target)
    state = status.get("transport_state")
    if current_media(status, token) and state in ("PLAYING", "PAUSED_PLAYBACK", "PAUSED"):
        handle.played = True
        handle.paused = state != "PLAYING"
    elif (
        handle.played
        and (not current_media(status, token) or state == "STOPPED")
        and (handle.goal is None or handle.tail_verified)
    ):
        return {"stopped": True}
    if handle.next_part() == -1:
        first = handle.goal
        if first and not handle.tail_verified:
            if not await asyncio.to_thread(verify_tail, handle, first):
                raise HTTPException(410, "部分缓存已被清理，请重新选择文件")
            if handle.goal == first and current_media(dlna_controller.get_status(handle.target), token):
                handle.tail_verified = True
            elif handle.goal == first:
                return {"stopped": True}
        else:
            with suppress(TimeoutError):
                await asyncio.wait_for(handle.changed.wait(), 3)
    handle.check()
    return {"next": handle.next_part(), "playable": True, "tail_ready": handle.tail_verified}


@router.post("/api/local/part/{token}/{index}", dependencies=[Depends(check_origin)])
async def upload_part(token: str, index: int, request: Request) -> dict[str, Any]:
    async with transfers.upload_lock:
        handle = authorize_writer(token, request)
    await transfers.write_part(handle, index, request)
    async with transfers.upload_lock:
        handle.check()
        return {"next": handle.next_part(), "playable": not handle.writer or {0, handle.count - 1} <= handle.ready}


@router.post("/api/local/cancel/{token}", dependencies=[Depends(check_origin)])
async def cancel_upload(token: str, request: Request) -> dict[str, bool]:
    async with transfers.upload_lock:
        handle = authorize_writer(token, request)
        transfers.discard(token)
        if handle.upload:
            await asyncio.to_thread(transfers.remove_upload, handle.upload)
    return {"ok": True}


@router.post("/api/cast/local", dependencies=[Depends(check_cast_origin)])
async def cast(req: Cast) -> dict[str, Any]:
    if bool(req.library_id) == bool(req.upload_id):
        raise HTTPException(400, "请选择一个媒体文件")
    if req.library_id:
        path = await asyncio.to_thread(resolve_entry, req.library_id)
        token = secrets.token_urlsafe(24) + path.suffix.lower()
        handle = transfers.Handle(path.name, library_id=req.library_id)
        transfers.handles[token] = handle
        extra = {"library_id": req.library_id}
    else:
        token = req.upload_id
        handle = transfers.lookup(token)
        if not handle.upload:
            raise HTTPException(400, "上传记录无效")
        handle.path()
        handle.target = req.device_target
        extra = {"upload_id": token}
    mime = MEDIA_TYPES[Path(token).suffix]
    url = f"{config_manager.config.base_url()}/media/local/{token}"
    duration = 0.0
    if req.fit_portrait and mime.startswith("video/") and handle.path().stat().st_size > 256:
        plan = handle.presentation or await video.inspect(token)
        if plan:
            handle.presentation = plan
            duration = plan.duration
            mime = HLS_MIME_TYPE
            url += "/screen.m3u8"
    try:
        handle.check()
        return await dlna_controller.cast_url(
            url=url,
            title=handle.title,
            mime_type=mime,
            virtual_duration=duration or None,
            source_type="library" if req.library_id else "upload",
            start_position=req.start_position,
            extra=extra,
            device_target=req.device_target,
        )
    except HTTPException:
        if req.library_id:
            transfers.handles.pop(token, None)
        raise
    except Exception as exc:
        if req.library_id:
            transfers.handles.pop(token, None)
        raise HTTPException(502, "投屏失败，请检查设备连接和媒体格式") from exc


def media_access(token: str, request: Request) -> transfers.Handle:
    if not request.client or not ip_address(request.client.host).is_private:
        raise HTTPException(403, "仅限局域网访问")
    if request.headers.get("origin"):
        check_origin(request)
    return transfers.lookup(token)


@router.api_route("/media/local/{token}/screen.m3u8", methods=["GET", "HEAD"])
async def screen(token: str, request: Request) -> Response:
    handle = media_access(token, request)
    handle.path()
    if not handle.presentation:
        raise HTTPException(404, "没有可用的转换视频")
    return video.playlist(handle.presentation.duration)


@router.api_route("/media/local/{token}/{index}.ts", methods=["GET", "HEAD"])
async def screen_segment(token: str, index: int, request: Request) -> Response:
    handle = media_access(token, request)
    handle.path()
    data = await video.segment(token, index, handle.presentation)
    return bytes_response(request, data, "video/mp2t", dlna_headers())


@router.api_route("/media/local/{token}", methods=["GET", "HEAD"])
async def stream(token: str, request: Request) -> Response:
    handle = media_access(token, request)
    path = await asyncio.to_thread(handle.path)
    if handle.upload and handle.count > 1:
        response = await serve_upload(handle, request, MEDIA_TYPES[handle.upload.suffix])
    else:
        response = serve_file(path, MEDIA_TYPES[(handle.upload or path).suffix.lower()])
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


async def cleanup_loop() -> None:
    while True:
        await transfers.cleanup(dlna_controller.active_local_tokens())
        await asyncio.sleep(60)


async def shutdown(task: asyncio.Task[None]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    await transfers.cleanup(set(), shutdown=True)
