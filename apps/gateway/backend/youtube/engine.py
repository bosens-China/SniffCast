"""YouTube ad-free 4K/1440p/1080p/720p stream extraction, Virtual VOD HLS, SponsorBlock, and muxing."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Literal

from backend.core.http import HLS_MIME_TYPE
from backend.dlna.controller import dlna_controller
from backend.dlna.session.transport import normalize_resume_position
from backend.sniff.providers.auth import load_saved_cookies_txt
from backend.youtube.control import YouTubeControlMixin
from backend.youtube.extract import extractor as yt_extractor
from backend.youtube.extract.formats import (
    _normalized_tier_height,
    extract_youtube_video_id,
    is_hls_mpegts_compatible,
)
from backend.youtube.extract.sponsorblock import find_matching_sponsor_segment
from backend.youtube.hls.segmenter import YouTubeHlsMixin
from backend.youtube.models import (
    HLS_TEMP_ROOT,
    HLS_WAIT_TIMEOUT_SEC,
    QUALITY_HEIGHT_LIMITS,
    SponsorSegment,
    YouTubeQuality,
    YouTubeStreamSession,
    YouTubeVideoInfo,
    _HlsSegmenterState,
)
from backend.youtube.mux.ffmpeg import compute_hls_segment_durations
from backend.youtube.mux.playback import MuxBuffer, Startup, StreamMetrics, quality_height
from backend.youtube.mux.runner import YouTubeMuxMixin
from backend.youtube.relay.server import YouTubeChunkRelay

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
        self._cast_lock = asyncio.Lock()
        self._cast_seq: int = 0
        self._hls_state: _HlsSegmenterState | None = None
        self._health: StreamMetrics | None = None
        self._hls_wait_timeout: float = HLS_WAIT_TIMEOUT_SEC
        self._relay = YouTubeChunkRelay()
        self._started = False

    async def start(self) -> None:
        self._started = True
        self._cleanup_all_hls_dirs()
        logger.info("YouTubeEngine ready (auto direct/proxy route discovery + Virtual VOD HLS)")

    async def stop(self) -> None:
        self._started = False
        self._cast_seq += 1
        await self.stop_current_stream()
        await self._relay.stop()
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
        if session:
            await self._relay.clear_session(session.session_id)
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
        poster_url: str | None = None,
        quality: YouTubeQuality = "4k",
        sponsorblock: bool = True,
        cookies_txt: str | None = None,
        resume_session_id: str | None = None,
        start_position: float = 0.0,
        client_elapsed_ms: int = 0,
        device_target: str | None = None,
    ) -> dict[str, Any]:
        self._cast_seq += 1
        cast_seq = self._cast_seq
        session_id = uuid.uuid4().hex[:16]
        startup = Startup(started=time.monotonic() - client_elapsed_ms / 1000)
        startup.mark(session_id, "request")
        previous = self._active_session if resume_session_id else None
        if resume_session_id:
            if previous is None or previous.session_id != resume_session_id:
                raise ValueError("投屏会话已变化，请刷新后再切换画质")
            url, title, sponsorblock = previous.source_url, previous.title, previous.sponsorblock_enabled
        resolved_proxy, route = await yt_extractor._resolve_youtube_route()
        startup.mark(session_id, "route_ready")
        explicit_route_proxy = resolved_proxy or ""

        pre_vid = extract_youtube_video_id(url)
        effective_cookies = cookies_txt if (cookies_txt and cookies_txt.strip()) else load_saved_cookies_txt()

        async def resolve_streams() -> YouTubeVideoInfo:
            info = await yt_extractor.extract_video_info(
                url, quality=quality, proxy_url=explicit_route_proxy, cookies_txt=effective_cookies
            )
            startup.mark(session_id, "streams_ready")
            return info

        async def resolve_skips(vid: str) -> list[SponsorSegment]:
            segments = await yt_extractor.fetch_sponsorblock_segments(vid, proxy_url=explicit_route_proxy)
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

        if cast_seq != self._cast_seq:
            raise ValueError("投屏已被取消或替换")

        tier = quality_height(_normalized_tier_height(info.streams.width, info.streams.height))
        use_hls = is_hls_mpegts_compatible(
            info.streams.video_codec,
            info.streams.audio_codec,
            info.duration,
            is_live=info.is_live,
        )
        mode: Literal["hls", "mkv"] = "hls" if use_hls else "mkv"
        container = "hls" if use_hls else info.streams.container
        mime_type = HLS_MIME_TYPE if use_hls else info.streams.mime_type
        hls_seg_count = len(compute_hls_segment_durations(info.duration)) if use_hls else 0

        async with self._cast_lock:
            if cast_seq != self._cast_seq:
                raise ValueError("投屏已被取消或替换")

            start_sec = 0.0
            skipped: set[str] = set()
            if previous:
                status = (
                    dlna_controller.get_status(device_target=device_target)
                    if device_target
                    else dlna_controller.get_status()
                )
                if (
                    self._active_session is not previous
                    or info.video_id != previous.video_id
                    or previous.session_id not in status.get("media", {}).get("url", "")
                ):
                    raise ValueError("投屏会话已变化，已取消切换")
                if QUALITY_HEIGHT_LIMITS[quality] not in (None, tier):
                    raise ValueError("当前视频不提供所选画质")
                start_sec = max(0.0, float(status.get("position") or 0))
                if info.duration:
                    start_sec = min(start_sec, max(0.0, info.duration - 1))
                skipped = previous.skipped_segments.copy()
            elif start_position > 0.0 and (
                resume_pos := normalize_resume_position(start_position, info.duration)
            ) > 0.0:
                start_sec = resume_pos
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

            await self.stop_current_stream()
            resolved_title = (title or "").strip() or info.title
            session = YouTubeStreamSession(
                session_id=session_id,
                source_url=info.url,
                video_id=info.video_id,
                title=resolved_title,
                quality=quality,
                thumbnail=(info.thumbnail or (poster_url or "").strip()),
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
                video_headers=info.streams.video_headers,
                audio_headers=info.streams.audio_headers,
                video_filesize=info.streams.video_filesize,
                audio_filesize=info.streams.audio_filesize,
            )
            self._store_session(session)
            self._active_session = session
            self._init_health(session)

            lan_stream_url = self._build_stream_url(session)
            cast_kwargs: dict[str, Any] = {
                "title": session.title,
                "mime_type": session.mime_type,
                "poster_url": session.thumbnail or None,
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


def get_youtube_engine() -> YouTubeEngine:
    """FastAPI dependency returning the process-wide YouTubeEngine."""
    return youtube_engine
