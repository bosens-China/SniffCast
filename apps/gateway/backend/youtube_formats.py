"""YouTube video ID parsing, codec/quality selection, HLS manifest, and process helpers."""

from __future__ import annotations

import asyncio
import math
import os
import subprocess
from typing import Any, TypeGuard
from urllib.parse import parse_qs, urlparse

from backend.youtube_models import (
    HLS_SEGMENT_DURATION,
    HLS_TARGET_DURATION_PAD,
    QUALITY_HEIGHT_LIMITS,
    SelectedStreams,
    _POPEN_TYPE,
    _PROXY_ENV_KEYS,
    _YOUTUBE_ID_RE,
)

def extract_youtube_video_id(url: str) -> str | None:
    """Extract an 11-character YouTube video ID from common YouTube URL formats."""
    raw = (url or "").strip()
    if not raw:
        return None
    if _YOUTUBE_ID_RE.match(raw):
        return raw

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    candidate: str | None = None
    if host == "youtu.be":
        candidate = parsed.path.lstrip("/").split("/")[0]
    elif host in ("youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"):
        if parsed.path == "/watch":
            candidate = parse_qs(parsed.query).get("v", [None])[0]
        else:
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v"):
                candidate = parts[1]

    if candidate and _YOUTUBE_ID_RE.match(candidate):
        return candidate
    return None


def _is_direct_http_format(fmt: dict[str, Any]) -> bool:
    proto = str(fmt.get("protocol") or "").lower()
    url = str(fmt.get("url") or "").lower()
    if "m3u8" in proto or "dash" in proto or ".m3u8" in url:
        return False
    return proto in ("", "http", "https") or url.startswith(("http://", "https://"))


def _video_codec_rank(vcodec: str) -> int:
    vc = (vcodec or "").lower()
    if vc.startswith(("avc1", "avc", "h264", "h.264")):
        return 4
    if vc.startswith(("hvc1", "hev1", "hevc", "h265", "h.265")):
        return 3
    if vc.startswith(("vp9", "vp09")):
        return 2
    if vc.startswith(("av01", "av1")):
        return 1
    return 0


def _audio_codec_rank(acodec: str) -> int:
    ac = (acodec or "").lower()
    if ac.startswith(("mp4a", "aac")):
        return 3
    if ac.startswith("opus"):
        return 2
    if ac.startswith(("ec-3", "ac-3", "mp3", "vorbis")):
        return 1
    return 0


def _is_h264(vcodec: str) -> bool:
    vc = (vcodec or "").lower()
    return vc.startswith(("avc1", "avc", "h264", "h.264"))


def _is_hevc(vcodec: str) -> bool:
    vc = (vcodec or "").lower()
    return vc.startswith(("hvc1", "hev1", "hevc", "h265", "h.265"))


def _is_aac(acodec: str) -> bool:
    ac = (acodec or "").lower()
    return ac.startswith(("mp4a", "aac"))


def is_hls_mpegts_compatible(
    video_codec: str,
    audio_codec: str,
    duration: float,
    *,
    is_live: bool = False,
) -> bool:
    """Return True when stream codecs & VOD duration support zero-transcode MPEG-TS HLS."""
    if is_live or float(duration or 0.0) <= 0.0:
        return False
    return (_is_h264(video_codec) or _is_hevc(video_codec)) and _is_aac(audio_codec)


def compute_hls_segment_durations(
    duration: float,
    seg_duration: int = HLS_SEGMENT_DURATION,
) -> list[float]:
    """Split a VOD duration into fixed `seg_duration` segments with exact remainder on the last."""
    total = max(0.0, float(duration or 0.0))
    if total <= 0.0 or seg_duration <= 0:
        return []
    full = int(total // seg_duration)
    remainder = round(total - full * seg_duration, 3)
    durations = [float(seg_duration)] * full
    if remainder > 0.001 or not durations:
        durations.append(remainder if remainder > 0.001 else round(total, 3))
    return durations


def build_hls_vod_manifest(
    duration: float,
    seg_duration: int = HLS_SEGMENT_DURATION,
) -> str:
    """Build a complete static #EXT-X-PLAYLIST-TYPE:VOD manifest so TVs show full duration & native seeking."""
    durations = compute_hls_segment_durations(duration, seg_duration=seg_duration)
    target_duration = max(
        int(seg_duration) + HLS_TARGET_DURATION_PAD,
        math.ceil(max(durations, default=float(seg_duration))),
    )
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{target_duration}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]
    for idx, seg_dur in enumerate(durations):
        lines.append(f"#EXTINF:{seg_dur:.3f},")
        lines.append(f"seg_{idx}.ts")
    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def _ffmpeg_subprocess_env(proxy_url: str | None) -> dict[str, str] | None:
    """Strip proxy env vars when running direct so FFmpeg obeys route decisions strictly."""
    if (proxy_url or "").strip():
        return None
    env = dict(os.environ)
    for key in _PROXY_ENV_KEYS:
        env.pop(key, None)
    return env


def _is_popen(proc: Any) -> TypeGuard[subprocess.Popen[bytes]]:
    return isinstance(proc, _POPEN_TYPE)


def _is_proc_running(proc: asyncio.subprocess.Process | subprocess.Popen[bytes] | None) -> bool:
    if proc is None:
        return False
    if _is_popen(proc):
        return proc.poll() is None
    return proc.returncode is None


def _proc_returncode(proc: asyncio.subprocess.Process | subprocess.Popen[bytes] | None) -> int | None:
    if proc is None:
        return None
    if _is_popen(proc):
        return proc.poll()
    return proc.returncode


def _has_video(fmt: dict[str, Any]) -> bool:
    vc = fmt.get("vcodec")
    return bool(vc) and str(vc).lower() != "none"


def _has_audio(fmt: dict[str, Any]) -> bool:
    ac = fmt.get("acodec")
    return bool(ac) and str(ac).lower() != "none"


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _normalized_tier_height(width: int | None, height: int | None) -> int:
    """Normalize video dimensions to standard 16:9 tier height (handles 9:16 Shorts & 21:9 ultrawide)."""
    w = width or 0
    h = height or 0
    if w > 0 and h > 0:
        if h > w:
            return w
        return max(h, round(w * 9 / 16))
    return h


def _video_sort_key(fmt: dict[str, Any]) -> tuple[int, int, int, float, float]:
    tier_height = _normalized_tier_height(_safe_int(fmt.get("width")), _safe_int(fmt.get("height")))
    direct = 1 if _is_direct_http_format(fmt) else 0
    codec_rank = _video_codec_rank(str(fmt.get("vcodec") or ""))
    fps = _safe_float(fmt.get("fps"), 0.0)
    bitrate = _safe_float(fmt.get("tbr") or fmt.get("vbr"), 0.0)
    return (tier_height, direct, codec_rank, fps, bitrate)


def _audio_sort_key(fmt: dict[str, Any]) -> tuple[int, int, int, float, float]:
    direct = 1 if _is_direct_http_format(fmt) else 0
    codec_rank = _audio_codec_rank(str(fmt.get("acodec") or ""))
    fmt_id = str(fmt.get("format_id") or "").lower()
    non_drc = 0 if "-drc" in fmt_id else 1
    bitrate = _safe_float(fmt.get("abr") or fmt.get("tbr"), 0.0)
    asr = _safe_float(fmt.get("asr"), 0.0)
    return (direct, codec_rank, non_drc, bitrate, asr)


def _filter_by_height_limit(
    formats: list[dict[str, Any]],
    max_height: int | None,
) -> list[dict[str, Any]]:
    if not formats or max_height is None:
        return formats
    within = [
        f
        for f in formats
        if _normalized_tier_height(_safe_int(f.get("width")), _safe_int(f.get("height"))) <= max_height
    ]
    if within:
        return within
    # If every available stream exceeds max_height, choose from the smallest normalized tier
    min_h = min(
        _normalized_tier_height(_safe_int(f.get("width")), _safe_int(f.get("height")))
        for f in formats
    )
    return [
        f
        for f in formats
        if _normalized_tier_height(_safe_int(f.get("width")), _safe_int(f.get("height"))) == min_h
    ]


def select_best_streams(
    info: dict[str, Any],
    quality: str = "4k",
    *,
    prefer_fmp4: bool = False,
) -> SelectedStreams:
    """Select the optimal TV-compatible video (+ audio) stream(s) from yt-dlp info dict."""
    norm_quality = (quality or "4k").lower()
    if norm_quality not in QUALITY_HEIGHT_LIMITS:
        raise ValueError(f"Unsupported quality preset: {quality!r}")
    max_height = QUALITY_HEIGHT_LIMITS[norm_quality]

    raw_formats = info.get("formats") or []
    usable = [
        f
        for f in raw_formats
        if isinstance(f, dict)
        and isinstance(f.get("url"), str)
        and f["url"].startswith(("http://", "https://"))
    ]

    # Apply the ceiling across both sources. A 4K adaptive-only track must not
    # displace an available combined 1080p track when the user selected 1080p.
    audio_only = [f for f in usable if _has_audio(f) and not _has_video(f)]
    videos = _filter_by_height_limit(
        [f for f in usable if _has_video(f) and (audio_only or _has_audio(f))], max_height
    )
    video_only = [f for f in videos if not _has_audio(f)]
    combined = [f for f in videos if _has_audio(f)]

    best_combined = (
        max(_filter_by_height_limit(combined, max_height), key=_video_sort_key)
        if combined
        else None
    )
    best_video_only = (
        max(_filter_by_height_limit(video_only, max_height), key=_video_sort_key)
        if video_only
        else None
    )
    best_audio_only = max(audio_only, key=_audio_sort_key) if audio_only else None

    use_adaptive = False
    if best_video_only is not None and best_audio_only is not None:
        if best_combined is None:
            use_adaptive = True
        else:
            # Prefer adaptive whenever it yields higher resolution, or matches resolution with a direct/better track
            v_h = _video_sort_key(best_video_only)[0]
            c_h = _video_sort_key(best_combined)[0]
            if v_h > c_h or (v_h == c_h and _video_sort_key(best_video_only) >= _video_sort_key(best_combined)):
                use_adaptive = True

    if use_adaptive and best_video_only is not None and best_audio_only is not None:
        vcodec = str(best_video_only.get("vcodec") or "unknown")
        acodec = str(best_audio_only.get("acodec") or "unknown")
        container = "mp4" if (prefer_fmp4 and _is_h264(vcodec) and _is_aac(acodec)) else "matroska"
        mime_type = "video/mp4" if container == "mp4" else "video/x-matroska"
        return SelectedStreams(
            video_url=str(best_video_only["url"]),
            audio_url=str(best_audio_only["url"]),
            is_adaptive=True,
            video_format_id=str(best_video_only.get("format_id") or ""),
            audio_format_id=str(best_audio_only.get("format_id") or ""),
            video_codec=vcodec,
            audio_codec=acodec,
            width=_safe_int(best_video_only.get("width")),
            height=_safe_int(best_video_only.get("height")),
            fps=_safe_float(best_video_only.get("fps"), 0.0) or None,
            tbr=_safe_float(best_video_only.get("tbr") or best_video_only.get("vbr"), 0.0) or None,
            protocol=str(best_video_only.get("protocol") or "https"),
            audio_kbps=_safe_float(best_audio_only.get("abr") or best_audio_only.get("tbr")) or None,
            container=container,
            mime_type=mime_type,
        )

    if best_combined is not None:
        vcodec = str(best_combined.get("vcodec") or "unknown")
        acodec = str(best_combined.get("acodec") or "unknown")
        container = "mp4" if (prefer_fmp4 and _is_h264(vcodec) and _is_aac(acodec)) else "matroska"
        mime_type = "video/mp4" if container == "mp4" else "video/x-matroska"
        return SelectedStreams(
            video_url=str(best_combined["url"]),
            audio_url=None,
            is_adaptive=False,
            video_format_id=str(best_combined.get("format_id") or ""),
            audio_format_id=None,
            video_codec=vcodec,
            audio_codec=acodec,
            width=_safe_int(best_combined.get("width")),
            height=_safe_int(best_combined.get("height")),
            fps=_safe_float(best_combined.get("fps"), 0.0) or None,
            tbr=_safe_float(best_combined.get("tbr"), 0.0) or None,
            protocol=str(best_combined.get("protocol") or "https"),
            container=container,
            mime_type=mime_type,
        )

    # Last-resort fallback: single top-level URL from yt-dlp info
    direct_url = info.get("url")
    if isinstance(direct_url, str) and direct_url.startswith(("http://", "https://")):
        vcodec = str(info.get("vcodec") or "unknown")
        acodec = str(info.get("acodec") or "unknown")
        container = "mp4" if (prefer_fmp4 and _is_h264(vcodec) and _is_aac(acodec)) else "matroska"
        mime_type = "video/mp4" if container == "mp4" else "video/x-matroska"
        return SelectedStreams(
            video_url=direct_url,
            audio_url=None,
            is_adaptive=False,
            video_format_id=str(info.get("format_id") or ""),
            audio_format_id=None,
            video_codec=vcodec,
            audio_codec=acodec,
            width=_safe_int(info.get("width")),
            height=_safe_int(info.get("height")),
            fps=_safe_float(info.get("fps"), 0.0) or None,
            tbr=_safe_float(info.get("tbr"), 0.0) or None,
            protocol=str(info.get("protocol") or "https"),
            container=container,
            mime_type=mime_type,
        )

    raise ValueError("未能从该 YouTube 视频提取到可用的音视频流地址")
