"""Zero-transcode FFmpeg MKV/MP4 muxing, Virtual VOD HLS command builders, and VOD m3u8 generator."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

from backend.youtube.models import HLS_SEGMENT_DURATION, HLS_TARGET_DURATION_PAD

_HTTP_RECONNECT_ARGS = (
    "-reconnect",
    "1",
    "-reconnect_streamed",
    "1",
    "-reconnect_on_network_error",
    "1",
    "-reconnect_delay_max",
    "5",
    "-rw_timeout",
    "15000000",
    "-multiple_requests",
    "1",
)


def _append_input(
    cmd: list[str],
    input_url: str,
    *,
    clean_proxy: str,
    seek_sec: float,
) -> None:
    if input_url.startswith(("http://", "https://")):
        cmd.extend(_HTTP_RECONNECT_ARGS)
    cmd.extend(["-thread_queue_size", "1024"])
    if clean_proxy:
        cmd.extend(["-http_proxy", clean_proxy])
    if seek_sec > 0.0:
        cmd.extend(["-ss", f"{seek_sec:.3f}"])
    cmd.extend(["-i", input_url])


def build_ffmpeg_command(
    video_url: str,
    *,
    audio_url: str | None = None,
    start_sec: float = 0.0,
    proxy_url: str | None = None,
    container: str = "matroska",
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build zero-transcode FFmpeg real-time muxing command for LAN TV streaming."""
    binary = ffmpeg_bin or shutil.which("ffmpeg") or "ffmpeg"
    clean_proxy = (proxy_url or "").strip()
    seek_sec = max(0.0, float(start_sec or 0.0))

    cmd = [binary, "-hide_banner", "-loglevel", "warning", "-nostdin"]
    _append_input(cmd, video_url, clean_proxy=clean_proxy, seek_sec=seek_sec)
    if audio_url:
        _append_input(cmd, audio_url, clean_proxy=clean_proxy, seek_sec=seek_sec)
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
    else:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0?"])

    cmd.extend(["-c", "copy"])
    if container == "mp4":
        cmd.extend(["-f", "mp4", "-movflags", "frag_keyframe+empty_moov+default_base_moof"])
    else:
        cmd.extend(["-f", "matroska"])
    cmd.append("pipe:1")
    return cmd


def build_ffmpeg_hls_command(
    video_url: str,
    output_dir: Path | str,
    *,
    audio_url: str | None = None,
    start_index: int = 0,
    start_offset: float | None = None,
    seg_duration: int = HLS_SEGMENT_DURATION,
    proxy_url: str | None = None,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Build zero-transcode FFmpeg MPEG-TS HLS segmenter command for Virtual VOD HLS."""
    binary = ffmpeg_bin or shutil.which("ffmpeg") or "ffmpeg"
    clean_proxy = (proxy_url or "").strip()
    start_idx = max(0, int(start_index))
    start_sec = float(start_idx * seg_duration) if start_offset is None else start_offset
    out_path = Path(output_dir)

    cmd = [binary, "-hide_banner", "-loglevel", "warning", "-nostdin"]
    _append_input(cmd, video_url, clean_proxy=clean_proxy, seek_sec=start_sec)
    if audio_url:
        _append_input(cmd, audio_url, clean_proxy=clean_proxy, seek_sec=start_sec)

    streams = ["-map", "0:v:0", "-map", "1:a:0" if audio_url else "0:a:0?", "-c", "copy"]
    cmd.extend(streams)
    # Keep output_ts_offset intact across a refill. Resetting timestamps at
    # either the HLS or MPEG-TS layer would rewind the next segment on the TV.
    cmd.extend(
        [
            "-avoid_negative_ts",
            "disabled",
            "-hls_segment_options",
            "avoid_negative_ts=disabled",
            "-f",
            "hls",
            "-hls_time",
            str(seg_duration),
            "-hls_list_size",
            "0",
            "-hls_segment_type",
            "mpegts",
            "-hls_flags",
            "independent_segments+temp_file",
            "-start_number",
            str(start_idx),
            "-output_ts_offset",
            f"{start_sec:.3f}",
            "-hls_segment_filename",
            str(out_path / "seg_%d.ts"),
            str(out_path / "live.m3u8"),
            # Packet metadata only. Same inputs, no second download or transcode.
            *streams,
            "-f",
            "framecrc",
            "-flush_packets",
            "1",
            "pipe:1",
        ]
    )
    return cmd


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
