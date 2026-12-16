"""YouTube stream telemetry, URL building, virtual seek, URL refresh, and SponsorBlock watcher."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from backend.core.config import config_manager
from backend.dlna.controller import dlna_controller
from backend.youtube.extract import extractor as yt_extractor
from backend.youtube.extract.sponsorblock import find_matching_sponsor_segment
from backend.youtube.models import (
    HLS_TEMP_ROOT,
    MAX_CACHED_SESSIONS,
    SESSION_URL_REFRESH_SEC,
    YouTubeStreamSession,
    _HlsSegmenterState,
)
from backend.youtube.mux.playback import MuxBuffer, StreamMetrics, quality_height, target_rate
from backend.youtube.relay.server import YouTubeChunkRelay

logger = logging.getLogger("sniffcast.youtube")


class YouTubeControlMixin:
    if TYPE_CHECKING:
        _sessions: dict[str, YouTubeStreamSession]
        _active_session: YouTubeStreamSession | None
        _mux: MuxBuffer | None
        _watcher_task: asyncio.Task[None] | None
        _seek_lock: asyncio.Lock
        _hls_state: _HlsSegmenterState | None
        _health: StreamMetrics | None
        _relay: YouTubeChunkRelay

        def _refresh_hls_health_metrics(
            self, health: StreamMetrics, hls_state: _HlsSegmenterState | None
        ) -> tuple[int, float]: ...
        @staticmethod
        def _remove_hls_dir(path: Path) -> None: ...
        async def _cancel_task(self, task: asyncio.Task[Any] | None) -> None: ...
        async def _stop_hls_segmenter(self, *, remove_dir: bool = False) -> None: ...
        async def _terminate_active_ffmpeg(self, expected: MuxBuffer | None = None) -> None: ...

    def _init_health(self, session: YouTubeStreamSession) -> StreamMetrics:
        health = StreamMetrics(
            session_id=session.session_id,
            mode=session.mode,
            route=session.route,
            height=quality_height(session.height or 0),
            target_bps=target_rate(
                session.tbr_kbps, session.height or 0, session.is_adaptive, session.audio_kbps
            ),
        )
        self._health = health
        return health

    def _record_speed_sample(
        self, health: StreamMetrics, delta_bytes: int, now: float | None = None
    ) -> None:
        health.add(delta_bytes, time.monotonic() if now is None else now)

    def note_tv_status(self, status: dict[str, Any]) -> None:
        session = self._active_session
        if (
            session
            and session.session_id in (status.get("media", {}).get("url") or "")
            and status.get("transport_state") == "PLAYING"
        ):
            session.startup.mark(session.session_id, "tv_playing")

    def get_stream_health(self) -> dict[str, Any] | None:
        """Return live YouTube stream health telemetry, or None when no stream is active."""
        session = self._active_session
        if session is None:
            return None

        health = self._health
        if health is None or health.session_id != session.session_id:
            health = self._init_health(session)

        now = time.monotonic()
        hls_state = (
            self._hls_state
            if (self._hls_state is not None and self._hls_state.session_id == health.session_id)
            else None
        )
        if health.mode == "hls":
            pct, seconds = self._refresh_hls_health_metrics(health, hls_state)
            paused = bool(hls_state and hls_state.paused_ahead)
            started = bool(hls_state and hls_state.started_at)
        else:
            pct, seconds = 0, 0.0
            paused = health.blocked
            started = self._mux is not None or bool(health.samples)
        return {
            **health.report(now, pct, seconds, paused, started),
            "session_id": session.session_id,
            "available_heights": session.available_heights,
        }

    def _build_stream_url(self, session: YouTubeStreamSession) -> str:
        base = config_manager.config.base_url().rstrip("/")
        if session.mode == "hls":
            url = f"{base}/api/youtube/hls/{session.session_id}/index.m3u8"
            return f"{url}?rev={session.revision}" if session.revision > 0 else url
        ext = "mp4" if session.container == "mp4" else "mkv"
        url = f"{base}/api/youtube/stream/{session.session_id}.{ext}"
        query: dict[str, str] = {}
        if session.start_sec > 0.0:
            query["start"] = f"{session.start_sec:.2f}"
        if session.revision > 0:
            query["rev"] = str(session.revision)
        return f"{url}?{urlencode(query)}" if query else url

    def _session_extra(self, session: YouTubeStreamSession) -> dict[str, Any]:
        return {
            "upstream_url": session.source_url,
            "youtube_url": session.source_url,
            "video_id": session.video_id,
            "quality": session.quality,
            "session_id": session.session_id,
            "resolution": session.resolution,
            "video_codec": session.video_codec,
            "audio_codec": session.audio_codec,
            "mode": session.mode,
            "route": session.route,
            "sponsorblock_enabled": session.sponsorblock_enabled,
            "sponsorblock_segments": [s.to_dict() for s in session.sponsor_segments],
        }

    def _store_session(self, session: YouTubeStreamSession) -> None:
        self._sessions[session.session_id] = session
        while len(self._sessions) > MAX_CACHED_SESSIONS:
            oldest_key = next(iter(self._sessions))
            if self._active_session and oldest_key == self._active_session.session_id:
                break
            self._sessions.pop(oldest_key, None)
            self._remove_hls_dir(HLS_TEMP_ROOT / oldest_key)

    async def _stop_watcher(self) -> None:
        task = self._watcher_task
        self._watcher_task = None
        await self._cancel_task(task)

    def _start_watcher(self, session: YouTubeStreamSession) -> None:
        if not session.sponsorblock_enabled or not session.sponsor_segments:
            return
        if self._watcher_task and not self._watcher_task.done():
            self._watcher_task.cancel()
        self._watcher_task = asyncio.create_task(
            self._sponsorblock_watch_loop(session.session_id),
            name=f"yt-sponsorblock-{session.session_id[:8]}",
        )

    async def _refresh_session_urls_if_expired(self, session: YouTubeStreamSession) -> None:
        """Re-extract signed googlevideo URLs when a long-lived session approaches expiry."""
        if time.time() - session.created_at <= SESSION_URL_REFRESH_SEC:
            return
        logger.info("Refreshing expired YouTube stream URLs for %s", session.video_id)
        refreshed_proxy, refreshed_route = await yt_extractor._resolve_youtube_route()
        refreshed = await yt_extractor.extract_video_info(
            session.source_url,
            quality=session.quality,
            proxy_url=refreshed_proxy or "",
            bypass_cache=True,
        )
        session.video_url = refreshed.streams.video_url
        session.audio_url = refreshed.streams.audio_url
        session.video_headers = refreshed.streams.video_headers
        session.audio_headers = refreshed.streams.audio_headers
        session.video_filesize = refreshed.streams.video_filesize
        session.audio_filesize = refreshed.streams.audio_filesize
        session.relay_video_url = None
        session.relay_audio_url = None
        await self._relay.clear_session(session.session_id)
        session.proxy_url = refreshed_proxy
        session.route = refreshed_route
        session.created_at = time.time()

    async def handle_virtual_seek(
        self,
        seconds: float,
        *,
        device_target: str | None = None,
    ) -> dict[str, Any] | None:
        """Seek active YouTube playback: native DLNA seek first for HLS mode, or re-cut stream for MKV mode."""
        async with self._seek_lock:
            session = self._active_session
            if session is None:
                return None

            current_status = (
                dlna_controller.get_status(device_target=device_target)
                if device_target
                else dlna_controller.get_status()
            )
            if current_status.get("media", {}).get("source_type") != "youtube":
                return None

            target = max(0.0, float(seconds))
            if session.duration > 0:
                target = min(target, max(0.0, session.duration - 1.0))

            await self._refresh_session_urls_if_expired(session)

            if session.mode == "hls":
                try:
                    logger.info("YouTube HLS native DLNA seek -> %.1fs (session=%s)", target, session.session_id[:8])
                    status = await (
                        dlna_controller.seek(target, device_target=device_target)
                        if device_target
                        else dlna_controller.seek(target)
                    )
                    session.start_sec = target
                    return status
                except Exception as exc:
                    logger.warning(
                        "Native DLNA seek failed for HLS session %s, falling back to re-cast: %s",
                        session.session_id[:8],
                        exc,
                    )
                    await self._stop_hls_segmenter(remove_dir=False)
                    session.start_sec = target
                    session.revision += 1
                    lan_stream_url = self._build_stream_url(session)
                    recast_kwargs: dict[str, Any] = {
                        "title": session.title,
                        "mime_type": session.mime_type,
                        "poster_url": session.thumbnail or None,
                        "source_type": "youtube",
                        "start_position": target,
                        "virtual_offset": 0.0,
                        "virtual_duration": session.duration if session.duration > 0 else None,
                        "extra": self._session_extra(session),
                    }
                    if device_target:
                        recast_kwargs["device_target"] = device_target
                    status = await dlna_controller.cast_url(lan_stream_url, **recast_kwargs)
                    if session.sponsorblock_enabled and session.sponsor_segments:
                        if self._watcher_task is None or self._watcher_task.done():
                            self._start_watcher(session)
                    return status

            await self._terminate_active_ffmpeg()
            session.start_sec = target
            session.revision += 1

            lan_stream_url = self._build_stream_url(session)
            logger.info(
                "YouTube virtual seek -> %.1fs (session=%s, rev=%d)",
                target,
                session.session_id[:8],
                session.revision,
            )
            mkv_kwargs: dict[str, Any] = {
                "title": session.title,
                "mime_type": session.mime_type,
                "poster_url": session.thumbnail or None,
                "source_type": "youtube",
                "virtual_offset": target,
                "virtual_duration": session.duration if session.duration > 0 else None,
                "extra": self._session_extra(session),
            }
            if device_target:
                mkv_kwargs["device_target"] = device_target
            status = await dlna_controller.cast_url(lan_stream_url, **mkv_kwargs)

            if session.sponsorblock_enabled and session.sponsor_segments:
                if self._watcher_task is None or self._watcher_task.done():
                    self._start_watcher(session)
            return status

    async def handle_virtual_seek_relative(
        self,
        delta_seconds: float,
        *,
        device_target: str | None = None,
    ) -> dict[str, Any] | None:
        """Relative virtual seek helper for `/api/control/seek_relative`."""
        if self._active_session is None:
            return None
        current_status = (
            dlna_controller.get_status(device_target=device_target)
            if device_target
            else dlna_controller.get_status()
        )
        if current_status.get("media", {}).get("source_type") != "youtube":
            return None
        current_pos = float(current_status.get("position") or 0.0)
        return await self.handle_virtual_seek(
            max(0.0, current_pos + float(delta_seconds)),
            device_target=device_target,
        )

    async def _sponsorblock_watch_loop(self, session_id: str) -> None:
        """Monitor DLNA playback position and auto-skip SponsorBlock intervals via virtual seek."""
        logger.info("SponsorBlock watcher active for session %s", session_id[:8])
        try:
            while True:
                await asyncio.sleep(0.8)
                session = self._active_session
                if session is None or session.session_id != session_id:
                    return
                if not session.sponsorblock_enabled or not session.sponsor_segments:
                    return

                status = (
                    dlna_controller.get_status(device_target=session.device_target)
                    if session.device_target
                    else dlna_controller.get_status()
                )
                if status.get("media", {}).get("source_type") != "youtube":
                    return
                if str(status.get("transport_state") or "").upper() != "PLAYING":
                    continue

                pos = float(status.get("position") or 0.0)
                seg = find_matching_sponsor_segment(pos, session.sponsor_segments, session.skipped_segments)
                if seg is not None:
                    session.skipped_segments.add(seg.key)
                    logger.info("SponsorBlock auto-skip [%s] at %.1fs -> %.1fs", seg.category, pos, seg.end)
                    try:
                        if session.device_target:
                            await self.handle_virtual_seek(seg.end, device_target=session.device_target)
                        else:
                            await self.handle_virtual_seek(seg.end)
                    except Exception as exc:
                        logger.warning("SponsorBlock virtual seek failed: %s", exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("SponsorBlock watcher stopped unexpectedly: %s", exc)
