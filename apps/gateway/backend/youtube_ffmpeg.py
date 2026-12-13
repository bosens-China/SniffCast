"""SponsorBlock segment parsing/matching and FFmpeg mux/HLS command builders."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from backend.youtube_models import (
    HLS_SEGMENT_DURATION,
    SponsorSegment,
)

def parse_sponsorblock_segments(raw_data: Any) -> list[SponsorSegment]:
    """Parse SponsorBlock API JSON payload into sorted SponsorSegment items."""
    if not isinstance(raw_data, list):
        return []

    segments: list[SponsorSegment] = []
    for item in raw_data:
        if not isinstance(item, dict):
            continue
        action_type = str(item.get("actionType") or "skip").lower()
        if action_type != "skip":
            continue
        seg = item.get("segment")
        if not isinstance(seg, (list, tuple)) or len(seg) < 2:
            continue
        try:
            start = float(seg[0])
            end = float(seg[1])
        except (TypeError, ValueError):
            continue
        if start < 0.0 or end <= start:
            continue
        segments.append(
            SponsorSegment(
                start=start,
                end=end,
                category=str(item.get("category") or "sponsor"),
                uuid=str(item.get("UUID") or item.get("uuid") or ""),
                action_type=action_type,
            )
        )

    segments.sort(key=lambda s: (s.start, s.end))
    return segments


def find_matching_sponsor_segment(
    position: float,
    segments: list[SponsorSegment],
    skipped_keys: set[str] | None = None,
    margin: float = 0.25,
) -> SponsorSegment | None:
    """Return the active SponsorBlock segment containing `position`, if not already skipped."""
    skipped = skipped_keys or set()
    for seg in segments:
        if seg.key in skipped:
            continue
        effective_end = max(seg.start, seg.end - margin)
        if seg.start <= position < effective_end:
            return seg
    return None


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

    cmd: list[str] = [
        binary,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
    ]

    def _append_input(input_url: str) -> None:
        if input_url.startswith(("http://", "https://")):
            cmd.extend(
                [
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
                ]
            )
        cmd.extend(["-thread_queue_size", "1024"])
        if clean_proxy:
            cmd.extend(["-http_proxy", clean_proxy])
        if seek_sec > 0.0:
            cmd.extend(["-ss", f"{seek_sec:.3f}"])
        cmd.extend(["-i", input_url])

    # Video input (optionally combined video+audio)
    _append_input(video_url)

    # Optional separate adaptive audio input
    if audio_url:
        _append_input(audio_url)
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
    else:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0?"])

    # Zero-transcode stream copy into Matroska (default) or fragmented MP4
    cmd.extend(["-c", "copy"])
    if container == "mp4":
        cmd.extend(
            [
                "-f",
                "mp4",
                "-movflags",
                "frag_keyframe+empty_moov+default_base_moof",
            ]
        )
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

    cmd: list[str] = [
        binary,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
    ]

    def _append_input(input_url: str) -> None:
        if input_url.startswith(("http://", "https://")):
            cmd.extend(
                [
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
                ]
            )
        cmd.extend(["-thread_queue_size", "1024"])
        if clean_proxy:
            cmd.extend(["-http_proxy", clean_proxy])
        if start_sec > 0.0:
            cmd.extend(["-ss", f"{start_sec:.3f}"])
        cmd.extend(["-i", input_url])

    _append_input(video_url)
    if audio_url:
        _append_input(audio_url)
    streams = ["-map", "0:v:0", "-map", "1:a:0" if audio_url else "0:a:0?", "-c", "copy"]
    cmd.extend(streams)
    # Keep output_ts_offset intact across a refill. Resetting timestamps at
    # either the HLS or MPEG-TS layer would rewind the next segment on the TV.
    cmd.extend(
        [
            "-avoid_negative_ts", "disabled",
            "-hls_segment_options", "avoid_negative_ts=disabled",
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
            *streams, "-f", "framecrc", "-flush_packets", "1", "pipe:1",
        ]
    )
    return cmd
