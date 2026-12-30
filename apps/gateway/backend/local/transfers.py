"""Scoped temporary uploads. A completed manifest survives gateway restarts."""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, Request
from starlette.requests import ClientDisconnect

from backend.core.storage import read_json, write_json_atomic
from backend.local.library import MEDIA_TYPES, resolve_entry
from backend.local.video.compatibility import Presentation

UPLOAD_DIR = Path(tempfile.gettempdir()) / ("SniffCast-uploads" + (f"-{os.getuid()}" if hasattr(os, "getuid") else ""))
MAX_BYTES = 20 * 1024**3
RESERVE = 1024**3
RETENTION = 7 * 86400
IDLE_SECONDS = 1800
PART_TIMEOUT = 120
PART_SIZE = 4 * 1024**2
TOKEN = re.compile(r"[A-Za-z0-9_-]{32}\.[a-z0-9]+")
upload_lock = asyncio.Lock()


def expired() -> HTTPException:
    return HTTPException(410, "临时文件已过期或被系统清理，请重新选择文件")


@dataclass
class Handle:
    title: str
    library_id: str = ""
    upload: Path | None = None
    touched: float = field(default_factory=time.monotonic)
    created: float = field(default_factory=time.time)
    size: int = 0
    block: int = 0
    writer: str = ""
    ready: set[int] = field(default_factory=set)
    waiting: dict[int, int] = field(default_factory=dict)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    cursor: int = 0
    focus: int = 0
    goal: int | None = None
    tail_verified: bool = False
    target: str | None = None
    presentation: Presentation | None = None
    played: bool = False
    paused: bool = False
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def count(self) -> int:
        return (self.size + self.block - 1) // self.block

    def check(self) -> None:
        if self.cancelled or (self.upload and time.time() >= self.created + RETENTION):
            raise expired()

    def path(self) -> Path:
        self.check()
        if self.upload:
            if self.writer and not {0, self.count - 1}.issubset(self.ready):
                raise HTTPException(409, "正在准备视频开头和结尾")
            first = self.upload / "0"
            if (
                self.upload.is_symlink()
                or not first.is_file()
                or first.is_symlink()
                or first.stat().st_size != min(self.block, self.size)
            ):
                raise expired()
            return first
        self.touched = time.monotonic()
        return resolve_entry(self.library_id)

    def notify(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    def next_part(self) -> int | None:
        if not self.writer:
            return None
        for index in (0, self.count - 1, *reversed(self.waiting)):
            if index not in self.ready:
                return index
        if self.goal is None:
            if self.paused:
                return -1
            for index in range(self.focus, min(self.count, self.focus + 3)):
                if index not in self.ready:
                    return index
            return -1
        while self.cursor in self.ready:
            self.cursor += 1
        return self.cursor if self.cursor < self.count else -1


handles: dict[str, Handle] = {}


def restore(directory: Path) -> Handle | None:
    if not TOKEN.fullmatch(directory.name) or directory.is_symlink() or directory.suffix not in MEDIA_TYPES:
        return None
    meta = read_json(directory / "complete.json", None)
    if not isinstance(meta, dict):
        return None
    try:
        handle = Handle(
            meta["title"],
            upload=directory,
            size=int(meta["size"]),
            block=int(meta["block"]),
            created=float(meta["created"]),
        )
        if (
            not isinstance(handle.title, str)
            or Path(handle.title).suffix.lower() != directory.suffix
            or not 0 < handle.size <= MAX_BYTES
            or handle.block not in (PART_SIZE, handle.size)
            or not 0 < handle.created <= time.time()
        ):
            return None
        return handle
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def lookup(token: str) -> Handle:
    handle = handles.get(token)
    if not handle and TOKEN.fullmatch(token):
        handle = restore(UPLOAD_DIR / token)
        if handle:
            handles[token] = handle
    if not handle:
        raise expired()
    handle.check()
    return handle


def remove_upload(directory: Path) -> None:
    if directory.parent != UPLOAD_DIR or not TOKEN.fullmatch(directory.name) or directory.is_symlink():
        return
    with suppress(OSError):
        for child in directory.iterdir():
            if child.name.isdecimal() or child.name in ("complete.json", "complete.json.tmp"):
                child.unlink(missing_ok=True)
        directory.rmdir()


def discard(token: str) -> None:
    handle = handles.pop(token, None)
    if handle:
        handle.cancelled = True
        handle.notify()


def sweep(active: set[str], *, shutdown: bool = False) -> list[Path]:
    pending = []
    for token, handle in list(handles.items()):
        if handle.upload:
            if handle.tail_verified and token in active:
                handle.touched = time.monotonic()
            if time.time() >= handle.created + RETENTION or (
                handle.writer and (shutdown or time.monotonic() - handle.touched > PART_TIMEOUT)
            ):
                pending.append(handle.upload)
                discard(token)
            elif shutdown:
                handles.pop(token)
        elif shutdown or (token not in active and time.monotonic() - handle.touched > IDLE_SECONDS):
            discard(token)
    return pending


def storage_usage(retained: set[Path]) -> int:
    """Reclaim expired complete files and abandoned partial transfers, including after a crash."""
    UPLOAD_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if UPLOAD_DIR.is_symlink() or (hasattr(os, "getuid") and UPLOAD_DIR.stat().st_uid != os.getuid()):
        raise OSError("Invalid temporary directory")
    used = 0
    now = time.time()
    for directory in UPLOAD_DIR.iterdir():
        if not TOKEN.fullmatch(directory.name) or directory.is_symlink() or not directory.is_dir():
            continue
        handle = restore(directory)
        if handle:
            if now >= handle.created + RETENTION:
                remove_upload(directory)
            else:
                used += handle.size
        elif directory not in retained and now - directory.stat().st_mtime > PART_TIMEOUT:
            remove_upload(directory)
    return used


async def cleanup(active: set[str], *, shutdown: bool = False) -> None:
    if upload_lock.locked() and not shutdown:
        return
    async with upload_lock:
        for directory in sweep(active, shutdown=shutdown):
            await asyncio.to_thread(remove_upload, directory)
        if not shutdown:
            retained = {h.upload for h in handles.values() if h.upload and h.writer}
            with suppress(OSError):
                await asyncio.to_thread(storage_usage, retained)


def validate(title: str, size: int) -> None:
    if (
        not title
        or len(title) > 255
        or any(c in "/\\" or ord(c) < 32 for c in title)
        or Path(title).suffix.lower() not in MEDIA_TYPES
    ):
        raise HTTPException(415, "请选择支持的视频或音频文件")
    if size <= 0 or size > MAX_BYTES:
        raise HTTPException(413, "文件为空或超过 20 GB，请将大文件放入电脑媒体库")


async def begin(title: str, size: int, *, chunked: bool) -> tuple[str, Handle]:
    validate(title, size)
    pending = [h for h in handles.values() if h.writer]
    if len(pending) >= 3:
        raise HTTPException(409, "上传任务过多，请结束其他传输后重试")
    try:
        used = await asyncio.to_thread(storage_usage, {h.upload for h in pending if h.upload})
        used += sum(h.size for h in pending)
        if used + size > MAX_BYTES or shutil.disk_usage(UPLOAD_DIR).free < size + RESERVE:
            raise HTTPException(507, "临时空间不足，请清理网关电脑的临时目录或使用电脑媒体库")
        token = secrets.token_urlsafe(24) + Path(title).suffix.lower()
        directory = UPLOAD_DIR / token
        directory.mkdir(mode=0o700)
        handle = Handle(
            title, upload=directory, size=size, block=PART_SIZE if chunked else size, writer=secrets.token_urlsafe(24)
        )
        handles[token] = handle
        return token, handle
    except OSError:
        raise HTTPException(507, "无法创建临时文件，请检查电脑磁盘空间")


def length(request: Request) -> int:
    try:
        return int(request.headers.get("content-length", "0"))
    except ValueError:
        return 0


async def write_part(handle: Handle, index: int, request: Request) -> None:
    directory = handle.upload
    expected = min(handle.block, handle.size - handle.block * index)
    if not directory or not 0 <= index < handle.count or length(request) != expected:
        raise HTTPException(400, "上传分块或长度不正确")
    async with handle.write_lock:
        handle.check()
        if index in handle.ready:
            return
        path = directory / str(index)
        try:
            if shutil.disk_usage(directory).free < expected + RESERVE:
                raise HTTPException(507, "电脑剩余空间不足，请清理后重新上传")
            received = 0
            handle.touched = time.monotonic()
            with path.open("xb") as output:
                stream = request.stream()
                while chunk := await asyncio.wait_for(anext(stream), timeout=60):
                    handle.check()
                    received += len(chunk)
                    if received > expected:
                        raise HTTPException(413, "上传大小超过声明的文件大小")
                    await asyncio.to_thread(output.write, chunk)
                    handle.touched = time.monotonic()
            if received != expected:
                raise HTTPException(400, "文件上传不完整，请重新选择")
            async with upload_lock:
                handle.check()
                handle.touched = time.monotonic()
                if len(handle.ready) + 1 == handle.count:
                    await asyncio.to_thread(
                        write_json_atomic,
                        directory / "complete.json",
                        {
                            "title": handle.title,
                            "size": handle.size,
                            "block": handle.block,
                            "created": handle.created,
                        },
                    )
                    handle.writer = ""
                    handle.ready.clear()
                else:
                    handle.ready.add(index)
                handle.notify()
        except (ClientDisconnect, TimeoutError):
            raise HTTPException(400, "上传已中断，请重新选择文件")
        except OSError:
            handle.check()
            raise HTTPException(507, "无法写入临时文件，请检查电脑磁盘空间")
        finally:
            if handle.cancelled:
                with suppress(OSError):
                    path.unlink(missing_ok=True)
                await asyncio.to_thread(remove_upload, directory)
            elif handle.writer and index not in handle.ready:
                with suppress(OSError):
                    path.unlink(missing_ok=True)


async def receive(request: Request) -> str:
    title = unquote(request.headers.get("x-media-name", ""))
    async with upload_lock:
        token, handle = await begin(title, length(request), chunked=False)
    try:
        await write_part(handle, 0, request)
        return token
    finally:
        if handle.writer and handle.upload:
            async with upload_lock:
                discard(token)
                await asyncio.to_thread(remove_upload, handle.upload)
