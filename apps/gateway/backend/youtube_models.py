"""Constants, schemas, and session dataclasses for YouTube casting engine."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.config import DATA_DIR
from backend.youtube_playback import HlsTimeline, Startup

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text or "").strip()


def _format_youtube_error(exc: Exception) -> str:
    cleaned = _strip_ansi(str(exc))
    lower = cleaned.lower()
    if "sign in to confirm" in lower and "not a bot" in lower:
        return "YouTube 触发登录风控校验：请确认 Chrome 已登录 YouTube 并刷新插件权限，或切换干净代理节点"
    if "private video" in lower:
        return "该 YouTube 视频为私享视频，无法解析播放"
    if "members-only" in lower or "join this channel" in lower:
        return "该视频仅限频道会员观看，需要对应会员账号 Cookie"
    if "video unavailable" in lower:
        return "该 YouTube 视频不可用或存在地区限制"
    return cleaned or "YouTube 解析失败"

YouTubeQuality = Literal["4k", "1440p", "1080p", "720p", "best"]

QUALITY_HEIGHT_LIMITS: dict[str, int | None] = {
    "4k": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "best": None,
}

YOUTUBE_ROUTE_PROBE_URL = "https://www.youtube.com/generate_204"
SPONSORBLOCK_API_URL = "https://sponsor.ajay.app/api/skipSegments"
DEFAULT_SPONSORBLOCK_CATEGORIES: tuple[str, ...] = (
    "sponsor",
    "selfpromo",
    "interaction",
    "intro",
)

STREAM_CHUNK_SIZE = 262144  # 256 KiB per read/yield chunk
SESSION_URL_REFRESH_SEC = 4 * 3600
MAX_CACHED_SESSIONS = 8

# Virtual VOD HLS settings
HLS_SEGMENT_DURATION = 4
HLS_TARGET_DURATION_PAD = 6
HLS_WAIT_TIMEOUT_SEC = 45.0
HLS_POLL_INTERVAL_SEC = 0.1
HLS_WATCHDOG_INTERVAL_SEC = 1.0
HLS_PREFETCH_WINDOW_AHEAD = 4
HLS_KEEP_BEHIND_SEGMENTS = 3
HLS_MAX_AHEAD_SEGMENTS = 180 // HLS_SEGMENT_DURATION
HLS_MAX_CACHED_SEGMENTS = HLS_MAX_AHEAD_SEGMENTS + HLS_KEEP_BEHIND_SEGMENTS + 1
HLS_TEMP_ROOT = DATA_DIR / "yt_hls"
MPEGTS_NULL_PACKET = b"\x47\x1f\xff\x10" + b"\xff" * 184

# yt-dlp extraction timeout & cache settings
YOUTUBE_EXTRACT_TIMEOUT_SEC = 25.0
YOUTUBE_INFO_CACHE_TTL_SEC = 300.0
YOUTUBE_INFO_CACHE_MAX_SIZE = 32

_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HLS_SEG_NAME_RE = re.compile(r"^seg_(\d+)\.ts$")
_PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_POPEN_TYPE = subprocess.Popen


# ---------- Data Models ----------


@dataclass(frozen=True)
class SponsorSegment:
    start: float
    end: float
    category: str
    uuid: str = ""
    action_type: str = "skip"

    @property
    def key(self) -> str:
        return self.uuid or f"{self.category}:{self.start:.2f}-{self.end:.2f}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "category": self.category,
            "uuid": self.uuid,
            "action_type": self.action_type,
        }


@dataclass(frozen=True)
class SelectedStreams:
    video_url: str
    audio_url: str | None
    is_adaptive: bool
    video_format_id: str
    audio_format_id: str | None
    video_codec: str
    audio_codec: str
    width: int | None
    height: int | None
    fps: float | None
    tbr: float | None
    protocol: str
    audio_kbps: float | None = None
    container: str = "matroska"
    mime_type: str = "video/x-matroska"

    @property
    def resolution(self) -> str:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        if self.height:
            return f"{self.height}p"
        return "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_url": self.video_url,
            "audio_url": self.audio_url,
            "is_adaptive": self.is_adaptive,
            "video_format_id": self.video_format_id,
            "audio_format_id": self.audio_format_id,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "width": self.width,
            "height": self.height,
            "resolution": self.resolution,
            "fps": self.fps,
            "tbr": self.tbr,
            "protocol": self.protocol,
            "container": self.container,
            "mime_type": self.mime_type,
        }


@dataclass
class YouTubeVideoInfo:
    video_id: str
    url: str
    title: str
    uploader: str
    duration: float
    thumbnail: str
    requested_quality: str
    streams: SelectedStreams
    available_heights: list[int] = field(default_factory=list)
    is_live: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_id": self.video_id,
            "url": self.url,
            "title": self.title,
            "uploader": self.uploader,
            "duration": self.duration,
            "thumbnail": self.thumbnail,
            "requested_quality": self.requested_quality,
            "resolution": self.streams.resolution,
            "height": self.streams.height,
            "width": self.streams.width,
            "fps": self.streams.fps,
            "is_adaptive": self.streams.is_adaptive,
            "video_codec": self.streams.video_codec,
            "audio_codec": self.streams.audio_codec,
            "video_format_id": self.streams.video_format_id,
            "audio_format_id": self.streams.audio_format_id,
            "protocol": self.streams.protocol,
            "container": self.streams.container,
            "mime_type": self.streams.mime_type,
            "video_url": self.streams.video_url,
            "audio_url": self.streams.audio_url,
            "available_heights": self.available_heights,
            "is_live": self.is_live,
        }


@dataclass
class YouTubeStreamSession:
    session_id: str
    source_url: str
    video_id: str
    title: str
    quality: YouTubeQuality
    duration: float
    video_url: str
    audio_url: str | None
    is_adaptive: bool
    video_codec: str
    audio_codec: str
    resolution: str
    container: str = "matroska"
    mime_type: str = "video/x-matroska"
    mode: Literal["hls", "mkv"] = "mkv"
    route: Literal["direct", "proxy"] = "direct"
    proxy_url: str | None = None
    height: int | None = None
    tbr_kbps: float | None = None
    audio_kbps: float | None = None
    available_heights: list[int] = field(default_factory=list)
    startup: Startup = field(default_factory=Startup)
    hls_segment_count: int = 0
    start_sec: float = 0.0
    revision: int = 0
    sponsorblock_enabled: bool = True
    sponsor_segments: list[SponsorSegment] = field(default_factory=list)
    skipped_segments: set[str] = field(default_factory=set)
    device_target: str | None = None
    created_at: float = field(default_factory=time.time)


@dataclass
class _HlsSegmenterState:
    session_id: str
    work_dir: Path
    start_index: int = -1
    last_served_index: int = -1
    proc: asyncio.subprocess.Process | subprocess.Popen[bytes] | None = None
    stderr_task: asyncio.Task[None] | None = None
    watchdog_task: asyncio.Task[None] | None = None
    packet_task: asyncio.Task[None] | None = None
    generation: int = 0
    started_at: float = 0.0
    eof_max_index: int | None = None
    paused_ahead: bool = False
    timeline: HlsTimeline = field(default_factory=HlsTimeline)


@dataclass
class _CachedVideoInfo:
    info: dict[str, Any]
    expires_at: float


class CastYouTubeRequest(BaseModel):
    url: str = Field(..., min_length=4)
    title: str | None = Field(default="")
    quality: YouTubeQuality = Field(default="4k")
    sponsorblock: bool = Field(default=True)
    cookies_txt: str | None = Field(default=None)
    resume_session_id: str | None = Field(default=None, min_length=1, max_length=64)
    client_elapsed_ms: int = Field(default=0, ge=0, le=120_000)
    device_target: str | None = Field(default=None)


class YouTubeInspectRequest(BaseModel):
    url: str = Field(..., min_length=4)
    quality: YouTubeQuality = Field(default="4k")
    sponsorblock: bool = Field(default=True)
    cookies_txt: str | None = Field(default=None)


def _stream_dlna_headers() -> dict[str, str]:
    return {
        "Accept-Ranges": "none",
        "Cache-Control": "no-store",
        "transferMode.dlna.org": "Streaming",
        "contentFeatures.dlna.org": "DLNA.ORG_OP=00;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000",
    }


def _parse_single_byte_range(range_header: str | None, total_size: int) -> tuple[int, int] | None:
    if not range_header or not range_header.startswith("bytes=") or total_size <= 0:
        return None
    spec = range_header[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    try:
        if start_s == "":
            suffix = int(end_s)
            if suffix <= 0:
                return None
            start = max(0, total_size - suffix)
            end = total_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else total_size - 1
    except ValueError:
        return None
    if start < 0 or start >= total_size or end < start:
        return None
    return start, min(end, total_size - 1)
