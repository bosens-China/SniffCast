"""Data models, DIDL-Lite helpers, and per-device playback session state for DLNA."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from html import escape as xml_escape
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from async_upnp_client.profiles.dlna import DmrDevice

SEARCH_TARGETS = (
    "urn:schemas-upnp-org:device:MediaRenderer:1",
    "urn:schemas-upnp-org:service:AVTransport:1",
    "ssdp:all",
)

COMMON_DLNA_ENDPOINTS = (
    "http://{ip}:49152/description.xml",
    "http://{ip}:16162",
    "http://{ip}:16034",
    "http://{ip}:8200/rootDesc.xml",
    "http://{ip}:9958/bilibili/description.xml",
)

IPV4_HOST_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?$")

MIME_MAP = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/MP2T",
    ".webm": "video/webm",
    ".flv": "video/x-flv",
    ".avi": "video/x-msvideo",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
}


def guess_mime_type(url: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    path = urlparse(url).path.lower()
    for ext, mime in MIME_MAP.items():
        if path.endswith(ext):
            return mime
    if "m3u8" in url.lower():
        return "application/vnd.apple.mpegurl"
    return "video/mp4"


def format_didl_duration(seconds: float) -> str:
    """Format duration in seconds as UPnP/DLNA DIDL-Lite H:MM:SS."""
    total = max(0, int(round(float(seconds))))
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    return f"{hours}:{minutes:02d}:{secs:02d}"


def inject_duration_into_didl(didl_xml: str, duration_seconds: float | None) -> str:
    """Inject or replace `duration="H:MM:SS"` on the primary media <res> tag."""
    if not didl_xml or duration_seconds is None or duration_seconds <= 0:
        return didl_xml

    dur_str = format_didl_duration(duration_seconds)

    def _replace_res(match: re.Match[str]) -> str:
        attrs = match.group(1)
        if re.search(r'\bduration\s*=\s*"[^"]*"', attrs):
            new_attrs = re.sub(
                r'\bduration\s*=\s*"[^"]*"',
                f'duration="{dur_str}"',
                attrs,
                count=1,
            )
        else:
            new_attrs = f' duration="{dur_str}"{attrs}'
        return f"<res{new_attrs}>"

    return re.sub(r"<res\b([^>]*)>", _replace_res, didl_xml, count=1)


def inject_subtitle_into_didl(didl_xml: str, subtitle_url: str) -> str:
    """Attach Samsung/TCL/DLNA-friendly external subtitle tags to DIDL-Lite XML."""
    if not subtitle_url or "</item>" not in didl_xml:
        return didl_xml

    escaped_url = xml_escape(subtitle_url)
    ext = "srt"
    lower = urlparse(subtitle_url).path.lower()
    if lower.endswith(".ass") or lower.endswith(".ssa"):
        ext = "ass"
    elif lower.endswith(".vtt"):
        ext = "vtt"

    mime = f"text/{ext}" if ext != "ass" else "text/x-ssa"

    if "xmlns:sec=" not in didl_xml:
        didl_xml = didl_xml.replace(
            "<DIDL-Lite ",
            '<DIDL-Lite xmlns:sec="http://www.sec.co.kr/" ',
            1,
        )

    sub_tags = (
        f'<sec:CaptionInfo sec:type="{ext}">{escaped_url}</sec:CaptionInfo>'
        f'<sec:CaptionInfoEx sec:type="{ext}">{escaped_url}</sec:CaptionInfoEx>'
        f'<res protocolInfo="http-get:*:{mime}:*">{escaped_url}</res>'
    )
    return didl_xml.replace("</item>", f"{sub_tags}</item>", 1)


@dataclass
class DiscoveredDevice:
    udn: str
    name: str
    model_name: str
    manufacturer: str
    location: str
    ip: str
    has_av_transport: bool = True
    has_rendering_control: bool = False
    preferred: bool = False
    manual: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "udn": self.udn,
            "name": self.name,
            "model_name": self.model_name,
            "manufacturer": self.manufacturer,
            "location": self.location,
            "ip": self.ip,
            "has_av_transport": self.has_av_transport,
            "has_rendering_control": self.has_rendering_control,
            "preferred": self.preferred,
            "manual": self.manual,
        }


@dataclass
class PlaybackMedia:
    url: str = ""
    title: str = ""
    source_type: str = "direct"
    mime_type: str = ""
    subtitle_url: str | None = None
    virtual_offset: float = 0.0
    virtual_duration: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class DevicePlaybackSession:
    """Isolated playback state & DMR connection for a single DLNA MediaRenderer."""

    info: DiscoveredDevice | None = None
    dmr: DmrDevice | None = None
    protocol_info: dict[str, Any] | None = None
    media: PlaybackMedia = field(default_factory=PlaybackMedia)
    resume_task: asyncio.Task[Any] | None = None
    resume_failed: bool = False
    connected: bool = False
    last_error: str | None = None
    last_poll_ok: float = 0.0
    last_history_save: float = 0.0
    play_anchor_monotonic: float | None = None
    play_anchor_pos: float = 0.0
    last_polled_state: str = "STOPPED"
    seek_guard_until: float = 0.0
    seek_guard_target: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def set_play_anchor(self, pos: float, *, running: bool) -> None:
        self.play_anchor_pos = max(0.0, float(pos))
        self.play_anchor_monotonic = time.monotonic() if running else None

    def normalized_transport_state(self) -> str:
        if self.dmr is None:
            return "DISCONNECTED"
        raw_state = str(self.dmr.transport_state or "STOPPED")
        if "." in raw_state:
            raw_state = raw_state.split(".")[-1]
        return raw_state.upper()

    def effective_duration(self) -> float:
        if self.media.virtual_duration is not None and self.media.virtual_duration > 0:
            return float(self.media.virtual_duration)
        raw = self.dmr.media_duration if self.dmr else None
        return float(raw) if raw is not None and raw > 0 else 0.0

    def effective_position(self) -> float:
        now_mono = time.monotonic()
        raw = self.dmr.media_position if self.dmr else None
        raw_pos = float(raw) if raw is not None else 0.0
        if raw_pos > 0.0:
            reported = max(0.0, raw_pos + self.media.virtual_offset)
            if now_mono < self.seek_guard_until and abs(reported - self.seek_guard_target) >= 5.0:
                est = self.play_anchor_pos
                if self.normalized_transport_state() == "PLAYING" and self.play_anchor_monotonic is not None:
                    est += max(0.0, now_mono - self.play_anchor_monotonic)
                eff_dur = self.effective_duration()
                return min(eff_dur, est) if eff_dur > 0 else max(0.0, est)
            return reported

        v_dur = self.media.virtual_duration
        if v_dur is not None and v_dur > 0.0:
            state = self.normalized_transport_state()
            if state == "PLAYING" and self.play_anchor_monotonic is not None:
                elapsed = max(0.0, now_mono - self.play_anchor_monotonic)
                if elapsed > 2.0:
                    return min(float(v_dur), max(0.0, self.play_anchor_pos + elapsed))
                return min(float(v_dur), max(0.0, self.play_anchor_pos))
            if state == "PAUSED_PLAYBACK" and self.play_anchor_pos > 0.0:
                return min(float(v_dur), self.play_anchor_pos)

        return max(0.0, self.media.virtual_offset)

    def cancel_resume(self) -> None:
        self.resume_failed = False
        task = self.resume_task
        if task is not None and task is not asyncio.current_task():
            self.resume_task = None
            if not task.done():
                task.cancel()


StatusListener = Callable[[dict[str, Any]], Awaitable[None]]
