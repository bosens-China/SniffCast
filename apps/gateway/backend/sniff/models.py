"""Pydantic schemas, job state records, SSRF guard, and URL classification for webpage sniffing."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from backend.youtube.extract.formats import extract_youtube_video_id

SniffInputKind = Literal["youtube", "magnet", "direct_media", "webpage"]
SniffJobState = Literal["queued", "running", "auth_required", "completed", "failed", "cancelled"]

SSRF_ERROR_MESSAGE = "出于安全限制，不支持解析本机或局域网内部地址"
AUTH_WINDOW_CONFLICT_MESSAGE = "电脑端登录窗口正在使用浏览器存档，请先完成登录并关闭窗口"
YOUTUBE_AUTH_HINT = "该视频可能需要登录账号，可在电脑打开登录窗口完成后重试"
PAGE_AUTH_HINT = "该网页可能需要登录后才能查看完整视频，可在电脑打开登录窗口完成后重试"

_DIRECT_MEDIA_EXTENSIONS = (".m3u8", ".m3u", ".mp4", ".m4v", ".mkv", ".flv", ".webm", ".mov")
_YOUTUBE_AUTH_ERROR_MARKERS = (
    "sign in to confirm",
    "not a bot",
    "confirm your age",
    "age-restricted",
    "login required",
    "requires login",
    "members-only",
    "join this channel",
    "private video",
    "authentication",
    "cookies",
)


class SsrfBlockedError(ValueError):
    """Raised when a target URL resolves to loopback, link-local, or private LAN space."""


class AuthWindowConflictError(RuntimeError):
    """Raised when headless sniffing cannot start because the interactive login Chrome window is open."""


_FAKE_IP_TUN_NET = ipaddress.ip_network("198.18.0.0/15")


def is_private_or_local_ip(ip_str: str, *, allow_fake_ip_tun: bool = False) -> bool:
    """Return True if `ip_str` is loopback, link-local, private, reserved, or unspecified."""
    try:
        addr = ipaddress.ip_address(ip_str.strip("[]").split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if allow_fake_ip_tun and isinstance(addr, ipaddress.IPv4Address) and addr in _FAKE_IP_TUN_NET:
        return False
    return bool(
        addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_unspecified
        or addr.is_reserved
        or addr.is_multicast
    )


def _is_blocked_hostname(host: str) -> bool:
    lower = host.strip().lower().rstrip(".")
    if not lower:
        return True
    if lower == "localhost" or lower.endswith(".localhost") or lower.endswith(".local"):
        return True
    cleaned_ip = lower.strip("[]").split("%", 1)[0]
    try:
        ipaddress.ip_address(cleaned_ip)
    except ValueError:
        return False
    return is_private_or_local_ip(cleaned_ip, allow_fake_ip_tun=False)


def validate_public_http_url(url: str, *, allow_local_urls: bool = False) -> str:
    """Validate an http(s) URL against SSRF rules (both literal host and DNS resolution)."""
    clean = (url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("请提供有效的网页地址 (http:// 或 https://)")

    host = (parsed.hostname or "").strip()
    if not host:
        raise ValueError("请提供有效的网页地址 (http:// 或 https://)")

    if allow_local_urls:
        return clean

    if _is_blocked_hostname(host):
        raise SsrfBlockedError(SSRF_ERROR_MESSAGE)

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme.lower() == "https" else 80))
    except socket.gaierror:
        return clean
    except OSError:
        return clean

    for info in infos:
        sockaddr = info[4]
        if sockaddr and is_private_or_local_ip(str(sockaddr[0]), allow_fake_ip_tun=True):
            raise SsrfBlockedError(SSRF_ERROR_MESSAGE)

    return clean


async def validate_public_http_url_async(url: str, *, allow_local_urls: bool = False) -> str:
    """Async wrapper for `validate_public_http_url` so DNS lookup never blocks the event loop."""
    return await asyncio.to_thread(validate_public_http_url, url, allow_local_urls=allow_local_urls)


def is_direct_media_url(url: str) -> bool:
    """Return True when the URL path points directly to a known playable media/HLS file."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    path = parsed.path.lower()
    return any(path.endswith(ext) for ext in _DIRECT_MEDIA_EXTENSIONS)


def classify_input_url(url: str, *, force_browser: bool = False) -> SniffInputKind:
    """Classify an input URL into magnet, youtube, direct_media, or webpage."""
    clean = (url or "").strip()
    if clean.lower().startswith("magnet:?"):
        return "magnet"
    if not force_browser:
        if extract_youtube_video_id(clean):
            return "youtube"
        if is_direct_media_url(clean):
            return "direct_media"
    return "webpage"


def is_youtube_auth_error(exc: Exception | str) -> bool:
    """Return True when a yt-dlp error suggests account login / age / bot verification."""
    text = str(exc or "").lower()
    return any(marker in text for marker in _YOUTUBE_AUTH_ERROR_MARKERS)


def default_video_summary() -> dict[str, Any]:
    return {
        "hasVideoTag": False,
        "hasBlobVideo": False,
        "videoCount": 0,
        "durationSec": None,
        "resolution": None,
        "posterUrl": None,
        "isDrmSuspected": False,
    }


@dataclass
class PrivateMediaRecord:
    """Server-side full media capture metadata (never exposed publicly with cookies)."""

    media_id: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    manifest_text: str | None = None


@dataclass
class SniffJobRecord:
    """Mutable internal state for a webpage/link sniffing job."""

    job_id: str
    url: str
    input_kind: SniffInputKind
    page_title: str = ""
    status: SniffJobState = "queued"
    stage: str = "正在准备解析..."
    error: str | None = None
    auth_suspected: bool = False
    auth_hint: str | None = None
    youtube: dict[str, Any] | None = None
    media: list[dict[str, Any]] = field(default_factory=list)
    magnets: list[dict[str, Any]] = field(default_factory=list)
    video_summary: dict[str, Any] = field(default_factory=default_video_summary)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    private_media: dict[str, PrivateMediaRecord] = field(default_factory=dict)
    task: asyncio.Task[None] | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "url": self.url,
            "page_title": self.page_title,
            "input_kind": self.input_kind,
            "status": self.status,
            "stage": self.stage,
            "error": self.error,
            "auth_suspected": self.auth_suspected,
            "auth_hint": self.auth_hint,
            "youtube": self.youtube,
            "media": list(self.media),
            "magnets": list(self.magnets),
            "video_summary": dict(self.video_summary),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class CreateSniffJobRequest(BaseModel):
    url: str = Field(..., min_length=4)
    force_browser: bool = Field(default=False)


class CastSniffMediaRequest(BaseModel):
    job_id: str = Field(..., min_length=1)
    media_id: str = Field(..., min_length=1)
    variant_url: str | None = Field(default=None)
    title: str = Field(default="")
    poster_url: str | None = Field(default=None)
    start_position: float = Field(default=0.0, ge=0.0)
    device_target: str | None = Field(default=None)


class OpenBrowserAuthRequest(BaseModel):
    url: str = Field(default="https://www.youtube.com")
