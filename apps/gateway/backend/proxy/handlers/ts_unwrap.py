"""Detect and unwrap image-disguised MPEG-TS HLS segments (e.g. PNG/GIF/JPEG header prepended)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

TS_PACKET_SIZE = 188
TS_SYNC_BYTE = 0x47
TS_MIME_TYPE = "video/MP2T"
MAX_DISGUISED_TS_SCAN_BYTES = 4096

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_GIF87_MAGIC = b"GIF87a"
_GIF89_MAGIC = b"GIF89a"
_JPEG_MAGIC = b"\xff\xd8\xff"

_RANGE_SPEC_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)
_CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+|\*)$", re.IGNORECASE)
_CONTENT_RANGE_UNSAT_RE = re.compile(r"^bytes\s+\*/(\d+)$", re.IGNORECASE)


def is_image_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    base = content_type.split(";", 1)[0].strip().lower()
    return base.startswith("image/")


def has_image_magic_prefix(data: bytes) -> bool:
    if not data:
        return False
    if data.startswith((_PNG_MAGIC, _GIF87_MAGIC, _GIF89_MAGIC, _JPEG_MAGIC)):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    return False


def should_inspect_for_disguised_ts(head: bytes, upstream_ct: str = "") -> bool:
    """Return True when a segment header looks like an image wrapper rather than raw MPEG-TS."""
    if not head:
        return False
    if has_image_magic_prefix(head):
        return True
    if head[0] == TS_SYNC_BYTE:
        return False
    return is_image_content_type(upstream_ct)


def find_disguised_ts_offset(head: bytes, upstream_ct: str = "") -> int:
    """Return the byte offset of the first valid MPEG-TS sync triple after an image header, else 0."""
    if not should_inspect_for_disguised_ts(head, upstream_ct):
        return 0
    max_offset = min(len(head) - 2 * TS_PACKET_SIZE - 1, MAX_DISGUISED_TS_SCAN_BYTES)
    if max_offset < 1:
        return 0
    for offset in range(1, max_offset + 1):
        if (
            head[offset] == TS_SYNC_BYTE
            and head[offset + TS_PACKET_SIZE] == TS_SYNC_BYTE
            and head[offset + 2 * TS_PACKET_SIZE] == TS_SYNC_BYTE
        ):
            return offset
    return 0


def unwrap_disguised_ts_bytes(data: bytes, upstream_ct: str = "") -> tuple[bytes, str, int]:
    """Strip a fake image prefix from an in-memory HLS segment when followed by MPEG-TS packets."""
    offset = find_disguised_ts_offset(data, upstream_ct)
    if offset > 0:
        return data[offset:], TS_MIME_TYPE, offset
    return data, upstream_ct, 0


def shift_range_header(range_header: str, prefix_len: int) -> str | None:
    """Translate a single client `Range` header from clean-TS offsets to upstream offsets."""
    if prefix_len <= 0:
        return range_header
    match = _RANGE_SPEC_RE.match(range_header.strip())
    if not match:
        return None
    start_s, end_s = match.group(1), match.group(2)
    if not start_s and not end_s:
        return None
    if not start_s:
        # Suffix range (`bytes=-N`) refers to the tail, unchanged after stripping a prefix.
        return f"bytes=-{end_s}"
    start = int(start_s) + prefix_len
    if not end_s:
        return f"bytes={start}-"
    end = int(end_s) + prefix_len
    if end < start:
        return None
    return f"bytes={start}-{end}"


def rewrite_content_range(content_range: str | None, prefix_len: int) -> tuple[str | None, int | None]:
    """Shift an upstream `Content-Range` header back to clean-TS offsets."""
    if not content_range or prefix_len <= 0:
        return content_range, None
    raw = content_range.strip()
    unsat = _CONTENT_RANGE_UNSAT_RE.match(raw)
    if unsat:
        return f"bytes */{max(0, int(unsat.group(1)) - prefix_len)}", None
    match = _CONTENT_RANGE_RE.match(raw)
    if not match:
        return content_range, None
    start = int(match.group(1)) - prefix_len
    end = int(match.group(2)) - prefix_len
    total_s = match.group(3)
    if start < 0 or end < start:
        return None, None
    new_total_s = "*" if total_s == "*" else str(max(end + 1, int(total_s) - prefix_len))
    return f"bytes {start}-{end}/{new_total_s}", (end - start + 1)


def range_covers_scan_window(content_range: str) -> bool:
    """Return True when a 206 `Content-Range` starts at 0 and covers the scan window."""
    match = _CONTENT_RANGE_RE.match(content_range.strip())
    if not match:
        return False
    start, end = int(match.group(1)), int(match.group(2))
    return start == 0 and (end - start + 1) >= MAX_DISGUISED_TS_SCAN_BYTES


def rewrite_inline_zero_range(content_range: str | None, prefix_len: int) -> tuple[str | None, int | None]:
    """Rewrite an unshifted `bytes 0-E/T` `Content-Range` after stripping `prefix_len` bytes inline."""
    if not content_range or prefix_len <= 0:
        return content_range, None
    match = _CONTENT_RANGE_RE.match(content_range.strip())
    if not match or int(match.group(1)) != 0:
        return content_range, None
    new_end = int(match.group(2)) - prefix_len
    if new_end < 0:
        return None, None
    total_s = match.group(3)
    new_total_s = "*" if total_s == "*" else str(max(new_end + 1, int(total_s) - prefix_len))
    return f"bytes 0-{new_end}/{new_total_s}", (new_end + 1)


def adjust_content_length(value: str | None, prefix_len: int) -> str | None:
    if value is None or prefix_len <= 0:
        return value
    stripped = value.strip()
    if not stripped.isdigit():
        return value
    return str(max(0, int(stripped) - prefix_len))


async def read_prefix_len_from_response(resp: httpx.Response) -> int:
    """Read up to `MAX_DISGUISED_TS_SCAN_BYTES` from a probe response and detect any fake image prefix."""
    if resp.status_code not in (200, 206):
        return 0
    ct = resp.headers.get("content-type", "")
    buf = bytearray()
    async for chunk in resp.aiter_bytes(chunk_size=MAX_DISGUISED_TS_SCAN_BYTES):
        if not chunk:
            continue
        buf.extend(chunk)
        if len(buf) >= MAX_DISGUISED_TS_SCAN_BYTES:
            break
    return find_disguised_ts_offset(bytes(buf[:MAX_DISGUISED_TS_SCAN_BYTES]), ct)


async def peek_and_unwrap_head(
    chunk_iter: AsyncIterator[bytes],
    session: Any,
    sub: Any,
    upstream_ct: str,
) -> tuple[bytes, str, int]:
    """Peek leading bytes of an uncached segment stream and strip a fake image prefix if present."""
    try:
        first = await chunk_iter.__anext__()
    except StopAsyncIteration:
        return b"", upstream_ct, 0
    if not should_inspect_for_disguised_ts(first, upstream_ct):
        if sub.ts_prefix_len is None:
            sub.ts_prefix_len = 0
        return first, upstream_ct, 0
    buf = bytearray(first)
    while len(buf) < MAX_DISGUISED_TS_SCAN_BYTES:
        try:
            nxt = await chunk_iter.__anext__()
        except StopAsyncIteration:
            break
        if nxt:
            buf.extend(nxt)
    head = bytes(buf)
    prefix_len = find_disguised_ts_offset(head, upstream_ct)
    sub.ts_prefix_len = prefix_len
    if prefix_len > 0:
        session.has_disguised_image_ts = True
        return head[prefix_len:], TS_MIME_TYPE, prefix_len
    return head, upstream_ct, 0
