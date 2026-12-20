"""Models and pure transition predicates for seamless auto-next episode playback."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from backend.catalog.models import CatalogEpisodeItem, CatalogMediaKind

PREFETCH_LEAD_SECONDS = 65.0
END_NEAR_PLAYING_SECONDS = 1.5
END_STOPPED_MARGIN_SECONDS = 15.0
END_STOPPED_RATIO = 0.96
MIN_AUTO_NEXT_DURATION_SEC = 30.0
PREFETCH_WAIT_TIMEOUT_SEC = 35.0


class CatalogPlaybackContextRequest(BaseModel):
    media_url: str = Field(min_length=1, max_length=2000)
    source: str = Field(default="", max_length=32)
    detail_url: str = Field(default="", max_length=1200)
    title: str = Field(default="", max_length=240)
    year: str = Field(default="", max_length=16)
    rating: str = Field(default="", max_length=16)
    poster_url: str = Field(default="", max_length=1200)
    media_kind: CatalogMediaKind = "unknown"
    badge: str = Field(default="", max_length=64)
    series_key: str = Field(default="", max_length=300)
    episodes: list[CatalogEpisodeItem] = Field(default_factory=list, max_length=500)
    episode_index: int = -1
    episode_url: str = Field(default="", max_length=1500)
    episode_label: str = Field(default="", max_length=120)
    total_episodes: int = Field(default=0, ge=0, le=5000)
    device_target: str | None = None


@dataclass
class ActiveCatalogPlayback:
    device_location: str
    media_url: str
    source: str = ""
    detail_url: str = ""
    title: str = ""
    year: str = ""
    rating: str = ""
    poster_url: str = ""
    media_kind: CatalogMediaKind = "unknown"
    badge: str = ""
    series_key: str = ""
    episodes: list[CatalogEpisodeItem] = field(default_factory=list)
    episode_index: int = -1
    episode_url: str = ""
    episode_label: str = ""
    total_episodes: int = 0
    last_active_pos: float = 0.0
    last_duration: float = 0.0
    saw_playing: bool = False
    prefetch_job_id: str | None = None
    prefetch_target_idx: int | None = None
    prefetch_failed_idx: int | None = None
    advancing: bool = False
    casting_next: bool = False
    generation: int = 0
    created_at: float = field(default_factory=time.monotonic)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "detail_url": self.detail_url,
            "title": self.title,
            "year": self.year,
            "rating": self.rating,
            "poster_url": self.poster_url,
            "media_kind": self.media_kind,
            "badge": self.badge,
            "series_key": self.series_key,
            "episode_url": self.episode_url,
            "episode_label": self.episode_label,
            "episode_index": self.episode_index,
            "total_episodes": len(self.episodes) or self.total_episodes,
        }

    def has_next_episode(self) -> bool:
        return 0 <= self.episode_index < len(self.episodes) - 1


def should_prefetch_next(ctx: ActiveCatalogPlayback, state: str, pos: float, dur: float) -> bool:
    if ctx.advancing or not ctx.has_next_episode() or state != "PLAYING":
        return False
    effective_dur = dur if dur > 0 else ctx.last_duration
    if effective_dur < MIN_AUTO_NEXT_DURATION_SEC or pos <= 0:
        return False
    next_idx = ctx.episode_index + 1
    if ctx.prefetch_target_idx == next_idx or ctx.prefetch_failed_idx == next_idx:
        return False
    remaining = effective_dur - pos
    return 0.0 < remaining <= PREFETCH_LEAD_SECONDS


def should_advance_next(ctx: ActiveCatalogPlayback, state: str, pos: float, dur: float) -> bool:
    if ctx.advancing or not ctx.has_next_episode() or not ctx.saw_playing:
        return False
    effective_dur = dur if dur > 0 else ctx.last_duration
    if effective_dur < MIN_AUTO_NEXT_DURATION_SEC:
        return False
    next_idx = ctx.episode_index + 1
    if ctx.prefetch_failed_idx == next_idx:
        return False
    if state == "PLAYING" and pos >= effective_dur - END_NEAR_PLAYING_SECONDS:
        return True
    if state in ("STOPPED", "NO_MEDIA_PRESENT"):
        near_margin = ctx.last_active_pos >= effective_dur - END_STOPPED_MARGIN_SECONDS
        near_ratio = (ctx.last_active_pos / effective_dur) >= END_STOPPED_RATIO
        return near_margin or near_ratio
    return False
