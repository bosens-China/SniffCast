"""Per-stream buffer policy and measurements. All throughput values are bytes/s."""

from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Literal


MIB = 1024 * 1024
SPEED_WINDOW = 3.0
SUSTAINED_WINDOW = 8.0
LOGGER = logging.getLogger("sniffcast.youtube")


def quality_height(height: int) -> int:
    return next((h for h in (2160, 1440, 1080, 720) if height >= h), height)


def target_rate(video_kbps: float | None, height: int, adaptive: bool, audio_kbps: float | None) -> float:
    if video_kbps and math.isfinite(video_kbps) and video_kbps > 0:
        audio = audio_kbps if audio_kbps and math.isfinite(audio_kbps) and audio_kbps > 0 else 128
        return (video_kbps + (audio if adaptive else 0)) * 125
    return {2160: 2_500_000, 1440: 1_200_000, 1080: 650_000, 720: 350_000}.get(
        quality_height(height), 250_000
    )


def mux_capacity(height: int) -> int:
    return MIB * {2160: 256, 1440: 128, 1080: 64}.get(quality_height(height), 32)


@dataclass
class HlsTimeline:
    """Track the real keyframe boundaries across consecutive FFmpeg runs."""

    start: int = 0
    offset: float = 0
    durations: dict[int, float] = field(default_factory=dict)

    def update(self, directory: Path) -> None:
        try:
            lines = (directory / "live.m3u8").read_text("utf8").splitlines()
        except (OSError, UnicodeError):
            return
        for line, name in zip(lines, lines[1:], strict=False):
            if line.startswith("#EXTINF:") and name.startswith("seg_") and name.endswith(".ts"):
                try:
                    index = int(name[4:-3])
                    duration = float(line[8:].split(",")[0])
                except ValueError:
                    continue
                if index >= self.start and duration > 0 and math.isfinite(duration):
                    self.durations[index] = duration

    def seconds(self, start: int, end: int, fallback: float) -> float:
        return sum(self.durations.get(i, fallback) for i in range(start, end))

    def restart(self, index: int, fallback: float, continuous: bool) -> float:
        if continuous:
            self.offset += self.seconds(self.start, index, fallback)
            self.durations = {i: d for i, d in self.durations.items() if i >= self.start and i < index}
        else:
            self.offset = index * fallback
            self.durations.clear()
        self.start = index
        return self.offset


@dataclass
class Startup:
    started: float = field(default_factory=time.monotonic)
    events: set[str] = field(default_factory=set)

    def mark(self, session_id: str, stage: str) -> None:
        if stage in self.events:
            return
        self.events.add(stage)
        LOGGER.info("YouTube startup | session=%s stage=%s elapsed_ms=%d",
                    session_id[:8], stage, round((time.monotonic() - self.started) * 1000))


@dataclass
class StreamMetrics:
    session_id: str
    mode: Literal["hls", "mkv"]
    route: str
    target_bps: float
    height: int
    started_at: float = field(default_factory=time.monotonic)
    samples: deque[tuple[float, int]] = field(default_factory=deque)
    reconnects: int = 0
    last_reconnect_at: float = 0.0
    buffered_bytes: int = 0
    eof_reached: bool = False
    blocked: bool = False
    failed: bool = False
    waiting_for_tv: bool = False

    def reset(self) -> None:
        self.started_at = time.monotonic()
        self.samples.clear()
        self.last_reconnect_at = 0.0
        self.buffered_bytes = 0
        self.eof_reached = self.blocked = self.failed = self.waiting_for_tv = False

    def trim(self, now: float) -> None:
        while self.samples and self.samples[0][0] < now - SUSTAINED_WINDOW:
            self.samples.popleft()

    def add(self, size: int, now: float) -> None:
        if size <= 0:
            return
        self.trim(now)
        # Group high-frequency packet events without keeping a sample per frame.
        if self.samples and now - self.samples[-1][0] < 0.1:
            ts, count = self.samples.pop()
            self.samples.append((ts, count + size))
        else:
            self.samples.append((now, size))

    def report(self, now: float, pct: int, seconds: float, paused: bool, started: bool) -> dict:
        self.trim(now)
        elapsed = max(0.25, now - self.started_at)
        idle = paused or self.eof_reached or self.failed
        recent = sum(size for ts, size in self.samples if ts >= now - SPEED_WINDOW)
        speed = 0 if idle else recent / min(elapsed, SPEED_WINDOW)
        ratio = speed / self.target_bps if started and not idle and elapsed >= 1 else None
        sustained = sum(size for _, size in self.samples) / min(elapsed, SUSTAINED_WINDOW)
        if self.mode == "mkv":
            seconds = self.buffered_bytes / self.target_bps
            pct = min(100, round(100 * self.buffered_bytes / mux_capacity(self.height)))
        status, hint = "healthy", None
        if self.waiting_for_tv:
            status, hint = "buffering", "电视尚未请求视频，已释放预取缓存。可尝试重新投屏。"
        elif self.failed:
            status, hint = "interrupted", "视频读取中断，请重新投屏或切换画质。"
        elif not idle:
            if self.last_reconnect_at and now - self.last_reconnect_at <= 8:
                status, hint = "reconnecting", "网络波动，正在重新连接…"
            elif (ratio is not None and elapsed >= SUSTAINED_WINDOW and seconds < 15
                  and sustained < self.target_bps and ratio < 1):
                status = "slow"
                hint = "缓存速度偏慢，可能卡顿。可切换到较低画质。"
            elif seconds < (4 if self.mode == "hls" else 2) and (ratio is None or ratio < 1):
                status = "buffering"
        return dict(status=status, buffer_pct=pct, buffer_sec=round(seconds, 1),
                    prefetch_paused=paused, complete=self.eof_reached,
                    speed_bps=round(speed, 1), target_bps=round(self.target_bps, 1),
                    speed_ratio=round(ratio, 2) if ratio is not None else None,
                    height=self.height, reconnects=self.reconnects,
                    route=self.route, mode=self.mode, hint=hint)


class MuxBuffer:
    """Single reader and writer. Limit actual bytes even with short pipe reads."""

    def __init__(self, session_id: str, start: float, metrics: StreamMetrics) -> None:
        self.session_id = session_id
        self.start = start
        self.metrics = metrics
        self.limit = mux_capacity(metrics.height)
        self.chunks: deque[bytes] = deque()
        self.ready = asyncio.Event()
        self.space = asyncio.Event()
        self.claimed = False
        self.closed = False
        self.error: Exception | None = None
        self.task: asyncio.Task | None = None

    async def writable(self) -> int:
        if self.metrics.buffered_bytes >= self.limit:
            self.metrics.blocked = True
            self.space.clear()
            await self.space.wait()
            self.metrics.blocked = False
            # Backpressure is not network starvation. Restart the sampling interval.
            self.metrics.started_at = time.monotonic()
            self.metrics.samples.clear()
        return self.limit - self.metrics.buffered_bytes

    def push(self, chunk: bytes) -> None:
        self.metrics.add(len(chunk), time.monotonic())
        self.metrics.buffered_bytes += len(chunk)
        self.chunks.append(chunk)
        self.ready.set()

    async def read(self) -> bytes | None:
        while not self.chunks:
            if self.error:
                raise self.error
            if self.closed:
                return None
            self.ready.clear()
            await self.ready.wait()
        chunk = self.chunks.popleft()
        self.metrics.buffered_bytes -= len(chunk)
        if self.metrics.buffered_bytes <= self.limit * 0.8:
            self.space.set()
        return chunk

    def close(self, discard: bool = False) -> None:
        if discard:
            self.chunks.clear()
            self.metrics.buffered_bytes = 0
        self.closed = True
        self.ready.set()
