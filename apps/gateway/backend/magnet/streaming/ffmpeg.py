"""FFmpeg hardware encoder probing and subtitle mux/burn-in command builders."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess

from backend.core.process import CREATE_NO_WINDOW
from backend.magnet.metadata.subtitles import _LANG_TO_ISO3

logger = logging.getLogger("sniffcast.magnet")

def escape_ffmpeg_filter_path(path: str) -> str:
    """Escape a filesystem path for FFmpeg libass/subtitles filter argument on Windows & POSIX."""
    normalized = path.replace("\\", "/")
    normalized = normalized.replace(":", "\\:")
    normalized = normalized.replace("'", "\\'")
    normalized = normalized.replace("[", "\\[").replace("]", "\\]")
    return normalized


def select_burn_in_encoder(available_encoders: set[str] | None = None) -> str:
    """Choose best available hardware/software encoder: hevc_amf -> h264_amf -> libx264."""
    if available_encoders is None:
        available_encoders = detect_ffmpeg_encoders()
    for candidate in ("hevc_amf", "h264_amf", "libx264"):
        if candidate in available_encoders:
            return candidate
    return "libx264"


_CACHED_ENCODERS: set[str] | None = None


def detect_ffmpeg_encoders(ffmpeg_bin: str | None = None) -> set[str]:
    """Probe installed FFmpeg encoders once and cache the result."""
    global _CACHED_ENCODERS
    if _CACHED_ENCODERS is not None and ffmpeg_bin is None:
        return _CACHED_ENCODERS

    exe = ffmpeg_bin or shutil.which("ffmpeg") or "ffmpeg"
    found: set[str] = set()
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode == 0:
            for name in ("hevc_amf", "h264_amf", "av1_amf", "libx264", "libx265"):
                if re.search(rf"\b{name}\b", proc.stdout):
                    found.add(name)
    except Exception as exc:
        logger.warning("Failed to probe FFmpeg encoders: %s", exc)

    if ffmpeg_bin is None:
        _CACHED_ENCODERS = found
    return found


def build_ffmpeg_soft_mux_cmd(
    video_url: str,
    subtitle_input: str,
    *,
    subtitle_ext: str = "srt",
    subtitle_lang: str | None = None,
    subtitle_title: str = "SniffCast Subtitle",
    start_sec: float = 0.0,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build FFmpeg `-c copy` command muxing video + external subtitle into MKV soft-subtitle stream."""
    ext = subtitle_ext.lower().lstrip(".")
    sub_codec = "ass" if ext in ("ass", "ssa") else "subrip"
    iso_lang = _LANG_TO_ISO3.get(subtitle_lang or "", "chi")

    cmd: list[str] = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "warning",
    ]
    if start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    cmd.extend(["-i", video_url])
    if start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    cmd.extend(
        [
            "-i",
            subtitle_input,
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-map",
            "1:0",
            "-c:v",
            "copy",
            "-c:a",
            "copy",
            "-c:s",
            sub_codec,
            "-metadata:s:s:0",
            f"language={iso_lang}",
            "-metadata:s:s:0",
            f"title={subtitle_title}",
            "-disposition:s:0",
            "default",
            "-f",
            "matroska",
            "pipe:1",
        ]
    )
    return cmd


def build_ffmpeg_burn_in_cmd(
    video_url: str,
    subtitle_path: str | None = None,
    *,
    subtitle_ext: str = "srt",
    embedded_stream_index: int | None = None,
    encoder: str | None = None,
    start_sec: float = 0.0,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build FFmpeg burn-in transcode command using AMD AMF hardware (fallback libx264) -> fragmented MP4."""
    chosen_encoder = encoder or select_burn_in_encoder()
    ext = subtitle_ext.lower().lstrip(".")

    if subtitle_path:
        escaped = escape_ffmpeg_filter_path(subtitle_path)
        if ext in ("ass", "ssa"):
            vf_arg = f"ass='{escaped}'"
        else:
            vf_arg = f"subtitles='{escaped}'"
    else:
        escaped_vid = escape_ffmpeg_filter_path(video_url)
        si = embedded_stream_index if embedded_stream_index is not None else 0
        vf_arg = f"subtitles='{escaped_vid}':si={si}"

    cmd: list[str] = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "warning",
    ]
    if start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    cmd.extend(
        [
            "-i",
            video_url,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            vf_arg,
        ]
    )

    if chosen_encoder == "hevc_amf":
        cmd.extend(
            [
                "-c:v",
                "hevc_amf",
                "-quality",
                "balanced",
                "-rc",
                "vbr_latency",
                "-b:v",
                "12M",
                "-maxrate",
                "18M",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    elif chosen_encoder == "h264_amf":
        cmd.extend(
            [
                "-c:v",
                "h264_amf",
                "-quality",
                "balanced",
                "-rc",
                "vbr_latency",
                "-b:v",
                "10M",
                "-maxrate",
                "16M",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    else:
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
            ]
        )

    cmd.extend(
        [
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ac",
            "2",
            "-movflags",
            "frag_keyframe+empty_moov+default_base_moof",
            "-f",
            "mp4",
            "pipe:1",
        ]
    )
    return cmd
