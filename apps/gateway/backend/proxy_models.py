"""Constants, helpers, request schemas, and session models for HLS/media proxying."""

from __future__ import annotations

import ipaddress
import re
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DLNA_CONTENT_FEATURES = (
    "DLNA.ORG_OP=01;DLNA.ORG_CI=0;"
    "DLNA.ORG_FLAGS=01700000000000000000000000000000"
)

HLS_MIME_TYPE = "application/vnd.apple.mpegurl"

KNOWN_MEDIA_EXTENSIONS = {
    "mp4",
    "m4v",
    "mkv",
    "flv",
    "webm",
    "ts",
    "m2ts",
    "mov",
    "avi",
    "mp3",
    "flac",
    "aac",
    "m4a",
}

MIME_TO_EXT = {
    "video/mp4": "mp4",
    "video/x-matroska": "mkv",
    "video/x-flv": "flv",
    "video/webm": "webm",
    "video/mp2t": "ts",
    "video/quicktime": "mov",
    "video/x-msvideo": "avi",
    "audio/mpeg": "mp3",
    "audio/flac": "flac",
    "audio/aac": "aac",
    "audio/mp4": "m4a",
}

HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
    "accept-encoding",
    "range",
}

_EXTINF_RE = re.compile(r"^#EXTINF:\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
_TARGET_DURATION_RE = re.compile(r"^#EXT-X-TARGETDURATION:\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
_TAG_URI_RE = re.compile(r'((?:^|[,:\s])URI=)(["\'])([^"\']+)\2')
_BANDWIDTH_RE = re.compile(r"BANDWIDTH=(\d+)")
_RESOLUTION_RE = re.compile(r"RESOLUTION=(\d+x\d+)")
_CONTENT_RANGE_TOTAL_RE = re.compile(r"bytes\s+\d+-\d+/(\d+|\*)", re.IGNORECASE)

_PLAYLIST_URI_TAGS = (
    "#EXT-X-MEDIA:",
    "#EXT-X-I-FRAME-STREAM-INF:",
    "#EXT-X-RENDITION-REPORT:",
)


def calculate_m3u8_duration(playlist_text: str) -> float:
    """Sum all #EXTINF segment durations in an HLS media playlist (in seconds)."""
    if not playlist_text:
        return 0.0
    total = 0.0
    for raw_line in playlist_text.lstrip("\ufeff").splitlines():
        line = raw_line.strip()
        if not line.startswith("#EXTINF"):
            continue
        match = _EXTINF_RE.match(line)
        if not match:
            continue
        try:
            val = float(match.group(1))
            if val > 0:
                total += val
        except ValueError:
            continue
    return round(total, 3)


def normalize_upstream_headers(
    headers: Mapping[str, str | None] | MediaHeadersModel | None,
    *,
    include_default_ua: bool = True,
) -> dict[str, str]:
    """Normalize captured browser headers into clean HTTP headers for upstream requests."""
    if headers is None:
        raw: dict[str, Any] = {}
    elif isinstance(headers, MediaHeadersModel):
        raw = headers.to_raw_dict()
    else:
        raw = dict(headers)

    canonical_map = {
        "referer": "Referer",
        "origin": "Origin",
        "cookie": "Cookie",
        "useragent": "User-Agent",
        "user_agent": "User-Agent",
        "user-agent": "User-Agent",
    }

    normalized: dict[str, str] = {}
    for key, val in raw.items():
        if val is None:
            continue
        val_str = str(val).strip()
        if not val_str:
            continue
        lower = key.strip().lower()
        if lower in HOP_BY_HOP_HEADERS:
            continue
        header_name = canonical_map.get(lower, key.strip())
        normalized[header_name] = val_str

    if include_default_ua and "User-Agent" not in normalized:
        normalized["User-Agent"] = DEFAULT_USER_AGENT

    return normalized


def _is_hls_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(".m3u8") or path.endswith(".m3u")


def _detect_is_hls(url: str, fmt: str | None = None, mime_type: str | None = None) -> bool:
    if fmt and fmt.strip().lower() in ("hls", "m3u8"):
        return True
    if mime_type:
        lower_mime = mime_type.lower()
        if "mpegurl" in lower_mime or "m3u8" in lower_mime:
            return True
    return _is_hls_url(url)


def _infer_media_ext(url: str, fmt: str | None = None, mime_type: str | None = None) -> str:
    if fmt:
        cleaned = fmt.strip().lower().lstrip(".")
        if cleaned in KNOWN_MEDIA_EXTENSIONS:
            return cleaned

    path = urlparse(url).path.lower()
    if "." in path.rsplit("/", 1)[-1]:
        candidate = path.rsplit(".", 1)[-1]
        if candidate in KNOWN_MEDIA_EXTENSIONS:
            return candidate

    if mime_type:
        base_mime = mime_type.split(";", 1)[0].strip().lower()
        if base_mime in MIME_TO_EXT:
            return MIME_TO_EXT[base_mime]

    return "mp4"


def _is_local_or_lan_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").strip().lower()
    if not host:
        return False
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _is_playlist_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    lower = content_type.lower()
    return "mpegurl" in lower or "m3u8" in lower


# ---------- Pydantic Request Models ----------


class MediaHeadersModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")

    referer: str | None = Field(
        default=None,
        validation_alias=AliasChoices("referer", "Referer"),
    )
    origin: str | None = Field(
        default=None,
        validation_alias=AliasChoices("origin", "Origin"),
    )
    cookie: str | None = Field(
        default=None,
        validation_alias=AliasChoices("cookie", "Cookie"),
    )
    user_agent: str | None = Field(
        default=None,
        validation_alias=AliasChoices("userAgent", "user_agent", "User-Agent", "user-agent"),
    )

    def to_raw_dict(self) -> dict[str, str]:
        data: dict[str, str] = {}
        if self.referer:
            data["Referer"] = self.referer
        if self.origin:
            data["Origin"] = self.origin
        if self.cookie:
            data["Cookie"] = self.cookie
        if self.user_agent:
            data["User-Agent"] = self.user_agent
        if self.model_extra:
            for k, v in self.model_extra.items():
                if v is not None and str(v).strip():
                    data[str(k)] = str(v)
        return data

    def to_http_headers(self, *, include_default_ua: bool = True) -> dict[str, str]:
        return normalize_upstream_headers(self.to_raw_dict(), include_default_ua=include_default_ua)


class CastProxyRequest(BaseModel):
    url: str = Field(..., min_length=4)
    title: str = Field(default="")
    mime_type: str | None = Field(default=None)
    headers: MediaHeadersModel = Field(default_factory=MediaHeadersModel)
    format: str = Field(default="other")
    subtitle_url: str | None = Field(default=None)
    start_position: float = Field(default=0.0, ge=0.0)
    manifest_text: str | None = Field(default=None)
    device_target: str | None = Field(default=None)

@dataclass
class SubResource:
    sub_id: str
    url: str
    is_playlist: bool = False
    created_at: float = field(default_factory=time.time)


@dataclass
class StreamSession:
    stream_id: str
    upstream_url: str
    headers: dict[str, str]
    format: str
    mime_type: str | None = None
    title: str = ""
    ext: str = "mp4"
    is_hls: bool = False
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    duration: float | None = None
    cached_manifest: str | None = None
    cached_manifest_url: str = ""
    cached_manifest_at: float = 0.0
    proxy_url: str | None = None
    sub_resources: dict[str, SubResource] = field(default_factory=dict)
    url_to_sub_id: dict[str, str] = field(default_factory=dict)

    MAX_SUB_RESOURCES: int = 10000

    def register_sub_url(self, resolved_url: str, *, is_playlist: bool = False) -> str:
        existing_id = self.url_to_sub_id.get(resolved_url)
        if existing_id is not None:
            resource = self.sub_resources.get(existing_id)
            if resource is not None:
                if is_playlist and not resource.is_playlist:
                    resource.is_playlist = True
                return existing_id

        # Evict oldest sub-resources if a long live stream accumulates too many entries
        while len(self.sub_resources) >= self.MAX_SUB_RESOURCES:
            oldest_key = next(iter(self.sub_resources))
            oldest = self.sub_resources.pop(oldest_key)
            self.url_to_sub_id.pop(oldest.url, None)

        sub_id = secrets.token_hex(4)
        while sub_id in self.sub_resources:
            sub_id = secrets.token_hex(4)

        self.sub_resources[sub_id] = SubResource(
            sub_id=sub_id,
            url=resolved_url,
            is_playlist=is_playlist,
        )
        self.url_to_sub_id[resolved_url] = sub_id
        return sub_id

    def get_sub(self, sub_id: str) -> SubResource | None:
        return self.sub_resources.get(sub_id)

class InspectHlsRequest(BaseModel):
    url: str | None = None
    stream_id: str | None = None
    referer: str | None = None
    origin: str | None = None
    cookie: str | None = None
    user_agent: str | None = None
