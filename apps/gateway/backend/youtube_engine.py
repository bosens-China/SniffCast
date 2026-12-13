"""YouTube ad-free 4K/1440p/1080p/720p stream extraction, Virtual VOD HLS, SponsorBlock, and muxing."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import subprocess
import time
import uuid
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
import yt_dlp

from backend.config import DATA_DIR, config_manager
from backend.dlna_controller import dlna_controller
from backend.youtube_control import YouTubeControlMixin
from backend.youtube_extractor import (
    _extract_info_cache,
    _extract_info_inflight,
    _extract_info_sync,
    _fetch_raw_video_info_cached,
    _resolve_youtube_route,
    clear_extract_info_cache,
    extract_video_info,
    fetch_sponsorblock_segments,
)
from backend.youtube_ffmpeg import (
    build_ffmpeg_command,
    build_ffmpeg_hls_command,
    find_matching_sponsor_segment,
    parse_sponsorblock_segments,
)
from backend.youtube_formats import (
    _audio_codec_rank,
    _audio_sort_key,
    _ffmpeg_subprocess_env,
    _filter_by_height_limit,
    _has_audio,
    _has_video,
    _is_aac,
    _is_direct_http_format,
    _is_h264,
    _is_hevc,
    _is_popen,
    _is_proc_running,
    _normalized_tier_height,
    _proc_returncode,
    _safe_float,
    _safe_int,
    _video_codec_rank,
    _video_sort_key,
    build_hls_vod_manifest,
    compute_hls_segment_durations,
    extract_youtube_video_id,
    is_hls_mpegts_compatible,
    select_best_streams,
)
from backend.youtube_hls import YouTubeHlsMixin
from backend.youtube_models import (
    DEFAULT_SPONSORBLOCK_CATEGORIES,
    HLS_KEEP_BEHIND_SEGMENTS,
    HLS_MAX_AHEAD_SEGMENTS,
    HLS_MAX_CACHED_SEGMENTS,
    HLS_POLL_INTERVAL_SEC,
    HLS_PREFETCH_WINDOW_AHEAD,
    HLS_SEGMENT_DURATION,
    HLS_TARGET_DURATION_PAD,
    HLS_TEMP_ROOT,
    HLS_WAIT_TIMEOUT_SEC,
    HLS_WATCHDOG_INTERVAL_SEC,
    MAX_CACHED_SESSIONS,
    MPEGTS_NULL_PACKET,
    QUALITY_HEIGHT_LIMITS,
    SESSION_URL_REFRESH_SEC,
    SPONSORBLOCK_API_URL,
    STREAM_CHUNK_SIZE,
    YOUTUBE_EXTRACT_TIMEOUT_SEC,
    YOUTUBE_INFO_CACHE_MAX_SIZE,
    YOUTUBE_INFO_CACHE_TTL_SEC,
    YOUTUBE_ROUTE_PROBE_URL,
    CastYouTubeRequest,
    SelectedStreams,
    SponsorSegment,
    YouTubeInspectRequest,
    YouTubeQuality,
    YouTubeStreamSession,
    YouTubeVideoInfo,
    _CachedVideoInfo,
    _HlsSegmenterState,
    _format_youtube_error,
    _parse_single_byte_range,
    _stream_dlna_headers,
    _strip_ansi,
)
from backend.youtube_mux import YouTubeMuxMixin
from backend.youtube_playback import (
    HlsTimeline,
    MuxBuffer,
    Startup,
    StreamMetrics,
    quality_height,
    target_rate,
)
from backend.youtube_routes import router

try:
    from backend.network_router import select_http_route
except Exception:  # pragma: no cover
    select_http_route = None  # type: ignore[assignment]

logger = logging.getLogger("sniffcast.youtube")


class YouTubeEngine(YouTubeControlMixin, YouTubeHlsMixin, YouTubeMuxMixin):
    def __init__(self) -> None:
        self._sessions: dict[str, YouTubeStreamSession] = {}
        self._active_session: YouTubeStreamSession | None = None
        self._mux: MuxBuffer | None = None
        self._warm_task: asyncio.Task | None = None
        self._watcher_task: asyncio.Task[None] | None = None
        self._proc_lock = asyncio.Lock()
        self._seek_lock = asyncio.Lock()
        self._hls_lock = asyncio.Lock()
        self._hls_state: _HlsSegmenterState | None = None
        self._health: StreamMetrics | None = None
        self._hls_wait_timeout: float = HLS_WAIT_TIMEOUT_SEC
        self._started = False

    async def start(self) -> None:
        self._started = True
        self._cleanup_all_hls_dirs()
        logger.info("YouTubeEngine ready (auto direct/proxy route discovery + Virtual VOD HLS)")

    async def stop(self) -> None:
        self._started = False
        await self.stop_current_stream()
        for sid in list(self._sessions.keys()):
            self._remove_hls_dir(HLS_TEMP_ROOT / sid)
        self._sessions.clear()
        self._active_session = None
        self._health = None
        logger.info("YouTubeEngine stopped")

    async def stop_current_stream(self) -> None:
        """Stop SponsorBlock watcher, terminate any MKV/HLS FFmpeg process, and clean HLS temp dir."""
        session = self._active_session
        self._active_session = None
        if session:
            self._sessions.pop(session.session_id, None)
        await self._stop_watcher()
        await self._cancel_task(self._warm_task)
        self._warm_task = None
        await self._terminate_active_ffmpeg()
        await self._stop_hls_segmenter(remove_dir=True)
        self._health = None

    def get_session(self, session_id: str) -> YouTubeStreamSession | None:
        return self._sessions.get(session_id)

    def get_active_session(self) -> YouTubeStreamSession | None:
        return self._active_session

    async def cast_youtube(
        self,
        url: str,
        *,
        title: str = "",
        quality: YouTubeQuality = "4k",
        sponsorblock: bool = True,
        cookies_txt: str | None = None,
        resume_session_id: str | None = None,
        client_elapsed_ms: int = 0,
        device_target: str | None = None,
    ) -> dict[str, Any]:
        session_id = uuid.uuid4().hex[:16]
        startup = Startup(started=time.monotonic() - client_elapsed_ms / 1000)
        startup.mark(session_id, "request")
        previous = self._active_session if resume_session_id else None
        if resume_session_id:
            if previous is None or previous.session_id != resume_session_id:
                raise ValueError("投屏会话已变化，请刷新后再切换画质")
            url, title, sponsorblock = previous.source_url, previous.title, previous.sponsorblock_enabled
        resolved_proxy, route = await _resolve_youtube_route()
        startup.mark(session_id, "route_ready")
        explicit_route_proxy = resolved_proxy or ""

        pre_vid = extract_youtube_video_id(url)
        async def resolve_streams() -> YouTubeVideoInfo:
            info = await extract_video_info(
                url, quality=quality, proxy_url=explicit_route_proxy, cookies_txt=cookies_txt,
            )
            startup.mark(session_id, "streams_ready")
            return info

        async def resolve_skips(vid: str) -> list[SponsorSegment]:
            segments = await fetch_sponsorblock_segments(vid, proxy_url=explicit_route_proxy)
            startup.mark(session_id, "skip_list_ready")
            return segments

        if previous:
            info = await resolve_streams()
            segments = previous.sponsor_segments
        elif sponsorblock and pre_vid:
            info, segments = await asyncio.gather(resolve_streams(), resolve_skips(pre_vid))
        else:
            info = await resolve_streams()
            segments = await resolve_skips(info.video_id) if sponsorblock and info.video_id else []

        tier = quality_height(_normalized_tier_height(info.streams.width, info.streams.height))
        start_sec = 0.0
        skipped: set[str] = set()
        if previous:
            status = (
                dlna_controller.get_status(device_target=device_target)
                if device_target
                else dlna_controller.get_status()
            )
            if (self._active_session is not previous or info.video_id != previous.video_id
                    or previous.session_id not in status.get("media", {}).get("url", "")):
                raise ValueError("投屏会话已变化，已取消切换")
            if QUALITY_HEIGHT_LIMITS[quality] not in (None, tier):
                raise ValueError("当前视频不提供所选画质")
            start_sec = max(0.0, float(status.get("position") or 0))
            if info.duration:
                start_sec = min(start_sec, max(0.0, info.duration - 1))
            skipped = previous.skipped_segments.copy()
        elif sponsorblock and segments:
            opening = find_matching_sponsor_segment(0.2, segments)
            if opening is not None and opening.start <= 0.5 and opening.end > 1.0:
                start_sec = opening.end
                skipped.add(opening.key)
                logger.info(
                    "SponsorBlock auto-skipping opening %s segment (0.0s -> %.1fs)",
                    opening.category,
                    opening.end,
                )

        use_hls = is_hls_mpegts_compatible(
            info.streams.video_codec,
            info.streams.audio_codec,
            info.duration,
            is_live=info.is_live,
        )
        mode: Literal["hls", "mkv"] = "hls" if use_hls else "mkv"
        container = "hls" if use_hls else info.streams.container
        mime_type = "application/vnd.apple.mpegurl" if use_hls else info.streams.mime_type
        hls_seg_count = len(compute_hls_segment_durations(info.duration)) if use_hls else 0

        await self.stop_current_stream()
        resolved_title = (title or "").strip() or info.title
        session = YouTubeStreamSession(
            session_id=session_id,
            source_url=info.url,
            video_id=info.video_id,
            title=resolved_title,
            quality=quality,
            duration=info.duration,
            video_url=info.streams.video_url,
            audio_url=info.streams.audio_url,
            is_adaptive=info.streams.is_adaptive,
            video_codec=info.streams.video_codec,
            audio_codec=info.streams.audio_codec,
            resolution=info.streams.resolution,
            container=container,
            mime_type=mime_type,
            mode=mode,
            route=route,
            proxy_url=resolved_proxy,
            height=tier,
            tbr_kbps=info.streams.tbr,
            audio_kbps=info.streams.audio_kbps,
            available_heights=sorted({quality_height(h) for h in info.available_heights} | {tier}, reverse=True),
            startup=startup,
            hls_segment_count=hls_seg_count,
            start_sec=start_sec,
            revision=0,
            sponsorblock_enabled=sponsorblock,
            sponsor_segments=segments,
            skipped_segments=skipped,
            device_target=device_target,
        )
        self._store_session(session)
        self._active_session = session
        self._init_health(session)

        lan_stream_url = self._build_stream_url(session)
        cast_kwargs: dict[str, Any] = {
            "title": session.title,
            "mime_type": session.mime_type,
            "source_type": "youtube",
            "virtual_offset": 0.0 if use_hls else session.start_sec,
            "virtual_duration": session.duration if session.duration > 0 else None,
            "extra": self._session_extra(session),
        }
        if use_hls and session.start_sec > 1.0:
            cast_kwargs["start_position"] = session.start_sec
        if device_target:
            cast_kwargs["device_target"] = device_target

        try:
            if use_hls:
                self._warm_task = asyncio.create_task(self._warm_hls(session))
            else:
                mux = await self._open_mux(session, start_sec, claim=False)
                self._warm_task = asyncio.create_task(self._expire_unclaimed(mux))
            startup.mark(session_id, "dlna_start")
            status = await dlna_controller.cast_url(lan_stream_url, **cast_kwargs)
            startup.mark(session_id, "dlna_return")
        except (Exception, asyncio.CancelledError):
            if self._active_session is session:
                await self.stop_current_stream()
            raise

        if self._active_session is not session:
            raise ValueError("投屏已被取消或替换")
        self.note_tv_status(status)
        self._start_watcher(session)
        enriched = dict(status)
        enriched["stream_health"] = self.get_stream_health()
        return enriched


youtube_engine = YouTubeEngine()


async def handle_virtual_seek(
    seconds: float,
    *,
    device_target: str | None = None,
) -> dict[str, Any] | None:
    """Module-level convenience hook for `main.py` / `dlna_controller` virtual seek."""
    return await youtube_engine.handle_virtual_seek(seconds, device_target=device_target)


async def handle_virtual_seek_relative(
    delta_seconds: float,
    *,
    device_target: str | None = None,
) -> dict[str, Any] | None:
    """Module-level convenience hook for relative virtual seek."""
    return await youtube_engine.handle_virtual_seek_relative(
        delta_seconds,
        device_target=device_target,
    )
