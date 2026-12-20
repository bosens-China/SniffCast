"""Locate a conservative byte boundary using ISO BMFF sample tables, never time/size ratios."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import Iterator

from fastapi import HTTPException

from backend.local.progressive import read_parts
from backend.local.transfers import Handle

MAX_INDEX = 24 * 1024**2


def boxes(data: memoryview) -> Iterator[tuple[bytes, memoryview]]:
    pos = 0
    count = 0
    while pos < len(data):
        count += 1
        if count > 4096:
            raise ValueError
        size, name = struct.unpack_from(">I4s", data, pos)
        header = 8
        if size == 1:
            size = struct.unpack_from(">Q", data, pos + 8)[0]
            header = 16
        if size < header or pos + size > len(data):
            raise ValueError
        yield name, data[pos + header : pos + size]
        pos += size


def uint(data: memoryview, at: int) -> int:
    return int(struct.unpack_from(">I", data, at)[0])


def table(data: memoryview, fmt: str) -> Iterator[tuple[int, ...]]:
    if len(data) != 8 + uint(data, 4) * struct.calcsize(fmt):
        raise ValueError
    yield from struct.iter_unpack(fmt, data[8:])


def track_boundary(track: memoryview, seconds: float) -> int:
    parts = dict(boxes(track))
    media = dict(boxes(parts[b"mdia"]))
    handler = bytes(media[b"hdlr"][8:12])
    if handler not in (b"vide", b"soun"):
        raise ValueError
    header = media[b"mdhd"]
    scale = uint(header, 20 if header[0] else 12)
    if not scale:
        raise ValueError
    # A leading empty edit can delay a track. Do not guess its timeline.
    if b"edts" in parts:
        edits = dict(boxes(parts[b"edts"]))[b"elst"]
        if uint(edits, 4) != 1 or edits[16 if edits[0] else 12] & 128:
            raise ValueError
    info = dict(boxes(media[b"minf"]))
    tables = dict(boxes(info[b"stbl"]))
    ticks = int(max(0, seconds - 6) * scale)
    sample = 1
    for count, delta in table(tables[b"stts"], ">II"):
        if not count or not delta:
            raise ValueError
        if ticks < count * delta:
            sample += ticks // delta
            break
        sample += count
        ticks -= count * delta
    else:
        raise ValueError

    if b"stss" in tables:
        key = 0
        for (number,) in table(tables[b"stss"], ">I"):
            if number > sample:
                break
            key = number
        if not key:
            raise ValueError
        sample = key

    # stsc describes runs of equally populated chunks. Sample and chunk numbers start at 1.
    large = b"co64" in tables
    offsets = tables[b"co64" if large else b"stco"]
    chunks = uint(offsets, 4)
    runs = table(tables[b"stsc"], ">III")
    first, per, _ = next(runs, (0, 0, 0))
    if first != 1:
        raise ValueError
    while True:
        after, following, _ = next(runs, (chunks + 1, 0, 0))
        if not per or not first < after <= chunks + 1:
            raise ValueError
        if sample <= (after - first) * per:
            chunk = first + (sample - 1) // per
            break
        sample -= (after - first) * per
        first, per = after, following
    # Include non-interleaved audio and any later chunks stored out of order.
    values = table(offsets, ">Q" if large else ">I")
    return min(offset for i, (offset,) in enumerate(values, 1) if i >= chunk)


def boundary(data: bytes, seconds: float) -> int:
    entries = list(boxes(memoryview(data)))
    tracks = [track for name, track in entries if name == b"trak"]
    if not 1 <= len(tracks) <= 8 or any(name == b"mvex" for name, _ in entries):
        raise ValueError
    return min(track_boundary(track, seconds) for track in tracks)


async def read(handle: Handle, at: int, length: int) -> bytes:
    if length <= 0 or at + length > handle.size:
        raise ValueError
    return b"".join([chunk async for chunk in read_parts(handle, at, at + length - 1, focus=False)])


async def remaining_start(handle: Handle, seconds: float) -> int:
    if seconds <= 0:
        raise HTTPException(409, "还没有有效的播放进度，可直接上传完整视频")
    try:
        async with asyncio.timeout(15):
            at = 0
            for _ in range(64):
                size, name = struct.unpack(">I4s", await read(handle, at, 8))
                header = 8
                if size == 1:
                    size = struct.unpack(">Q", await read(handle, at + 8, 8))[0]
                    header = 16
                if size < header or at + size > handle.size:
                    break
                if name == b"moov" and size <= MAX_INDEX:
                    data = await read(handle, at + header, size - header)
                    offset = await asyncio.to_thread(boundary, data, seconds)
                    if 0 < offset < handle.size:
                        return max(0, offset // handle.block - 1)
                    break
                at += size
    except (OSError, ValueError, IndexError, KeyError, struct.error, TimeoutError):
        pass
    raise HTTPException(422, "无法可靠定位这段视频的音画位置，请选择上传完整视频")


def verify_tail(handle: Handle, first: int) -> bool:
    if not handle.upload:
        return False
    try:
        for i in range(first, handle.count):
            path = handle.upload / str(i)
            if path.is_symlink() or path.stat().st_size != min(handle.block, handle.size - i * handle.block):
                return False
        return True
    except OSError:
        return False
