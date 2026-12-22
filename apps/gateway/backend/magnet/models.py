"""Pydantic schemas and internal session dataclasses for MagnetEngine."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.core.process import AnyProcess

SubtitleMode = Literal["auto", "embedded", "external_soft", "burn_in", "off"]


class InspectMagnetRequest(BaseModel):
    magnet_uri: str = Field(..., min_length=10)


class CastMagnetRequest(BaseModel):
    magnet_uri: str = Field(..., min_length=10)
    title: str = Field(default="")
    file_index: int | None = Field(default=None, ge=0)
    subtitle_mode: SubtitleMode = Field(default="auto")
    subtitle_track_id: str | None = Field(default=None)
    poster_url: str | None = Field(default=None)
    start_position: float = Field(default=0.0, ge=0.0)
    device_target: str | None = Field(default=None)


@dataclass
class MuxSession:
    session_id: str
    mode: Literal["external_soft", "burn_in"]
    info_hash: str
    file_index: int
    video_local_url: str
    subtitle_local_url: str | None = None
    subtitle_local_file: Path | None = None
    subtitle_ext: str = "srt"
    subtitle_lang: str | None = None
    subtitle_title: str = "SniffCast Subtitle"
    embedded_stream_index: int | None = None
    encoder: str = "hevc_amf"
    active_proc: AnyProcess | None = None
    created_at: float = field(default_factory=time.time)


@dataclass
class CachedTorrentMeta:
    info_hash: str
    title: str
    files: list[dict[str, Any]]
    raw_files: dict[int, dict[str, Any]]
    updated_at: float = field(default_factory=time.time)
