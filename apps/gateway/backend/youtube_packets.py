"""Count compressed audio/video payload bytes before HLS segments are closed."""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, IO


async def read_packet_sizes(
    stream: asyncio.StreamReader | IO[bytes],
    *,
    threaded: bool,
) -> AsyncIterator[int]:
    """Read FFmpeg framecrc output in batches, preserving split lines across reads."""
    pending = b""
    raw_stream: Any = stream
    while True:
        if threaded:
            # Popen stdout on Windows: read available data without waiting for a full block.
            chunk: bytes = await asyncio.to_thread(raw_stream.read1, 16384)
        else:
            chunk = await raw_stream.read(16384)
        if not chunk:
            return
        *lines, pending = (pending + chunk).split(b"\n")
        total = 0
        for line in lines:
            if line.startswith(b"#"):
                continue
            fields = line.split(b",", 5)
            if len(fields) == 6 and fields[4].strip().isdigit():
                total += int(fields[4])
        if total:
            yield total
