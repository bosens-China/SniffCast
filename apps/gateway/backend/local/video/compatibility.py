"""Choose direct playback or a TV-compatible presentation from stream metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Presentation:
    duration: float
    hdr: str = ""


def display_shape(stream: dict[str, Any]) -> tuple[bool, bool]:
    rotation = float(stream.get("tags", {}).get("rotate", 0))
    for side in stream.get("side_data_list", []):
        if "rotation" in side:
            rotation = float(side["rotation"])
    width = float(stream["width"])
    height = float(stream["height"])
    sar = stream.get("sample_aspect_ratio", "")
    if ":" in sar:
        num, den = map(int, sar.split(":"))
        if num > 0 and den > 0:
            width *= num / den
    if round(rotation) % 180 == 90:
        width, height = height, width
    return 0 < width < height, bool(round(rotation) % 360)


def presentation(token: str, info: dict[str, Any]) -> Presentation | None:
    streams = info["streams"]
    video = next(
        (s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")),
        None,
    )
    if not video:
        return None
    duration = float(info["format"]["duration"])
    if not 0 < duration <= 86400:
        return None
    portrait, rotated = display_shape(video)
    transfer = video.get("color_transfer")
    hdr = transfer if transfer in ("arib-std-b67", "smpte2084") else ""
    if portrait:
        return Presentation(duration, hdr)
    if not token.lower().endswith((".mp4", ".mov", ".m4v", ".3gp")):
        return None
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if (
        rotated
        or hdr
        or token.lower().endswith((".mov", ".3gp"))
        or info["format"].get("tags", {}).get("major_brand", "").strip() == "qt"
        or video.get("codec_name") != "h264"
        or video.get("pix_fmt") not in ("yuv420p", "yuvj420p")
        or (audio and audio.get("codec_name") != "aac")
    ):
        return Presentation(duration, hdr)
    return None
