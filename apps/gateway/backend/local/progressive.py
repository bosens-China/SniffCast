"""Expose the final byte layout while the browser fills individual parts."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from backend.core.http import dlna_headers, parse_byte_range
from backend.local.transfers import Handle, expired


async def wait_for_part(handle: Handle, index: int) -> Path:
    handle.check()
    if not handle.upload:
        raise expired()
    if handle.writer and index not in handle.ready:
        if handle.goal and index < handle.goal:
            # Seeking behind a previously verified tail requires the phone again.
            handle.goal = handle.cursor = max(0, index - 1)
            handle.tail_verified = False
        handle.waiting[index] = handle.waiting.get(index, 0) + 1
        handle.notify()
        try:
            async with asyncio.timeout(45):
                while handle.writer and index not in handle.ready:
                    handle.check()
                    await handle.changed.wait()
        except TimeoutError:
            raise HTTPException(503, "等待手机上传超时，请保持上传页面打开")
        finally:
            handle.waiting[index] -= 1
            if not handle.waiting[index]:
                del handle.waiting[index]
    handle.check()
    path = handle.upload / str(index)
    expected = min(handle.block, handle.size - index * handle.block)
    if handle.upload.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size != expected:
        raise expired()
    return path


async def read_parts(handle: Handle, start: int, end: int, *, focus: bool = True) -> AsyncIterator[bytes]:
    while start <= end:
        index, offset = divmod(start, handle.block)
        if focus and index != handle.count - 1 and index != handle.focus:
            handle.focus = index
            handle.notify()
        path = await wait_for_part(handle, index)
        remaining = min(end - start + 1, handle.block - offset)
        with path.open("rb") as source:
            source.seek(offset)
            while remaining:
                handle.check()
                data = await asyncio.to_thread(source.read, min(remaining, 256 * 1024))
                if not data:
                    raise expired()
                yield data
                remaining -= len(data)
                start += len(data)


async def serve_upload(handle: Handle, request: Request, mime: str) -> Response:
    total = handle.size
    headers = {**dlna_headers(), "Accept-Ranges": "bytes", "Content-Length": str(total)}
    if request.method == "HEAD":
        return Response(media_type=mime, headers=headers)
    byte_range = request.headers.get("range")
    start, end = 0, total - 1
    if byte_range:
        parsed = parse_byte_range(byte_range, total)
        if not parsed:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
        start, end = parsed
        headers.update({"Content-Range": f"bytes {start}-{end}/{total}", "Content-Length": str(end - start + 1)})
    await wait_for_part(handle, start // handle.block)
    return StreamingResponse(
        read_parts(handle, start, end), status_code=206 if byte_range else 200, media_type=mime, headers=headers
    )
