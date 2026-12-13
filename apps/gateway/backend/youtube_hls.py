"""Virtual VOD HLS segmenter lifecycle, ahead-prefetch watchdog, and segment serving mixin."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

from backend.youtube_extractor import _resolve_youtube_route, extract_video_info
from backend.youtube_ffmpeg import build_ffmpeg_hls_command
from backend.youtube_formats import _is_popen, _is_proc_running, _proc_returncode
from backend.youtube_hls_fs import YouTubeHlsFsMixin
from backend.youtube_models import (
    HLS_MAX_AHEAD_SEGMENTS,
    HLS_POLL_INTERVAL_SEC,
    HLS_PREFETCH_WINDOW_AHEAD,
    HLS_SEGMENT_DURATION,
    HLS_TEMP_ROOT,
    HLS_WATCHDOG_INTERVAL_SEC,
    SESSION_URL_REFRESH_SEC,
    YouTubeStreamSession,
    _HlsSegmenterState,
)
from backend.youtube_packets import read_packet_sizes
from backend.youtube_playback import StreamMetrics

logger = logging.getLogger("sniffcast.youtube")


def _mod() -> Any:
    return sys.modules["backend.youtube_engine"]


class YouTubeHlsMixin(YouTubeHlsFsMixin):
    if TYPE_CHECKING:
        _warm_task: asyncio.Task[Any] | None
        _hls_lock: asyncio.Lock
        _hls_state: _HlsSegmenterState | None
        _health: StreamMetrics | None
        _hls_wait_timeout: float

        def get_session(self, session_id: str) -> YouTubeStreamSession | None: ...
        def _init_health(self, session: YouTubeStreamSession) -> StreamMetrics: ...
        def _record_speed_sample(
            self, health: StreamMetrics, delta_bytes: int, now: float | None = None
        ) -> None: ...
        async def _cancel_task(self, task: asyncio.Task[Any] | None) -> None: ...
        async def _terminate_process(
            self, proc: asyncio.subprocess.Process | subprocess.Popen[bytes] | None
        ) -> None: ...
        async def _terminate_active_ffmpeg(self, expected: Any = None) -> None: ...
        async def _spawn_ffmpeg(
            self, cmd: list[str], *, stdout_pipe: bool = True, proxy_url: str | None = None
        ) -> asyncio.subprocess.Process | subprocess.Popen[bytes]: ...
        async def _drain_stderr(
            self, proc: asyncio.subprocess.Process | subprocess.Popen[bytes], session_id: str
        ) -> None: ...

    async def _terminate_hls_proc_locked(self, state: _HlsSegmenterState) -> None:
        """Terminate HLS FFmpeg, stderr drainer, and watchdog strictly while holding self._hls_lock."""
        proc = state.proc
        stderr_task = state.stderr_task
        packet_task = state.packet_task
        state.packet_task = None
        watchdog_task = state.watchdog_task
        state.proc = None
        state.stderr_task = None
        state.watchdog_task = None

        current_task = asyncio.current_task()
        if watchdog_task is not None and watchdog_task is not current_task:
            await self._cancel_task(watchdog_task)
        if proc is not None:
            await self._terminate_process(proc)
        if stderr_task is not None:
            await self._cancel_task(stderr_task)
        await self._cancel_task(packet_task)
        if proc is not None and _is_popen(proc):
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()

    async def _stop_hls_segmenter(self, *, remove_dir: bool = False) -> None:
        async with self._hls_lock:
            state = self._hls_state
            if state is None:
                return
            work_dir = state.work_dir
            state.generation += 1
            await self._terminate_hls_proc_locked(state)
            if remove_dir:
                self._hls_state = None
                self._remove_hls_dir(work_dir)

    async def _pause_hls_if_ahead(self, session_id: str, generation: int) -> bool:
        """Pause background HLS FFmpeg when written frontier exceeds HLS_MAX_AHEAD_SEGMENTS."""
        async with self._hls_lock:
            state = self._hls_state
            if state is None or state.session_id != session_id or state.generation != generation:
                return False
            if not _is_proc_running(state.proc):
                return False

            segs = self._scan_hls_segments(state.work_dir)
            if not segs:
                return False

            max_written = max(segs.keys())
            served = state.last_served_index if state.last_served_index >= 0 else max(0, state.start_index) - 1
            state.timeline.update(state.work_dir)
            if (max_written - served < HLS_MAX_AHEAD_SEGMENTS
                    and state.timeline.seconds(served + 1, max_written + 1, HLS_SEGMENT_DURATION) < 180):
                return False

            logger.info(
                "Pausing HLS segmenter ahead cap | session=%s | written=%d served=%d cap=%d",
                session_id[:8],
                max_written,
                served,
                HLS_MAX_AHEAD_SEGMENTS,
            )
            state.paused_ahead = True
            await self._terminate_hls_proc_locked(state)
            state.timeline.update(state.work_dir)

            # Every .ts file is already complete. Only .tmp may be truncated.
            for partial_path in state.work_dir.glob("seg_*.ts.tmp"):
                try:
                    partial_path.unlink(missing_ok=True)
                except OSError:
                    pass
            return True

    async def _hls_ahead_watchdog(self, session_id: str, generation: int) -> None:
        """Lightweight watchdog that caps paused HLS disk growth at HLS_MAX_AHEAD_SEGMENTS."""
        try:
            while True:
                await _mod().asyncio.sleep(HLS_WATCHDOG_INTERVAL_SEC)
                state = self._hls_state
                if state is None or state.session_id != session_id or state.generation != generation:
                    return
                if not _is_proc_running(state.proc):
                    return
                if await self._pause_hls_if_ahead(session_id, generation):
                    return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("HLS ahead watchdog stopped for %s: %s", session_id[:8], exc)

    async def _track_hls_packets(
        self, proc: asyncio.subprocess.Process | subprocess.Popen[bytes], health: StreamMetrics
    ) -> None:
        if proc.stdout is None:
            return
        async for size in read_packet_sizes(proc.stdout, threaded=_is_popen(proc)):
            self._record_speed_sample(health, size)

    async def ensure_hls_segment(
        self,
        session_id: str,
        index: int,
        *,
        timeout: float | None = None,
        prefetch: bool = False,
        resume_generation: int | None = None,
    ) -> Path:
        """Ensure Virtual VOD HLS segment `seg_{index}.ts` is flushed on disk and return its path."""
        session = self.get_session(session_id)
        if session is None or session.mode != "hls":
            raise KeyError(f"Unknown HLS YouTube session: {session_id}")
        if index < 0 or (session.hls_segment_count > 0 and index >= session.hls_segment_count):
            raise IndexError(f"HLS segment index out of range: {index}")

        work_dir = HLS_TEMP_ROOT / session.session_id
        seg_path = work_dir / f"seg_{index}.ts"

        wait_timeout = self._hls_wait_timeout if timeout is None else float(timeout)

        # Do not let a delayed request for a previous cast replace the current process.
        async with self._hls_lock:
            if self.get_session(session_id) is not session:
                raise KeyError("YouTube session changed")
            state = self._hls_state
            if (prefetch and resume_generation is None and state and state.session_id == session_id
                    and state.start_index >= 0 and state.start_index != index):
                raise asyncio.CancelledError("TV already requested a different HLS position")
            if resume_generation is not None and (
                state is None or not state.paused_ahead or state.generation != resume_generation
            ):
                raise asyncio.CancelledError("HLS refill superseded")
            if state is None or state.session_id != session.session_id:
                if state is not None:
                    old_dir = state.work_dir
                    state.generation += 1
                    await self._terminate_hls_proc_locked(state)
                    self._remove_hls_dir(old_dir)
                work_dir.mkdir(parents=True, exist_ok=True)
                state = _HlsSegmenterState(session_id=session.session_id, work_dir=work_dir)
                self._hls_state = state

            segs = self._scan_hls_segments(work_dir)
            running = _is_proc_running(state.proc)
            rc = _proc_returncode(state.proc)

            # Record clean EOF frontier when FFmpeg exited normally (not paused_ahead)
            if (
                state.start_index >= 0
                and not state.paused_ahead
                and not running
                and rc == 0
                and state.eof_max_index is None
            ):
                state.eof_max_index = max(segs.keys()) if segs else max(state.start_index - 1, -1)

            # EOF tail fast path: serve a minimal valid 188-byte MPEG-TS null packet
            if state.eof_max_index is not None and index > state.eof_max_index:
                if not prefetch:
                    state.last_served_index = index
                return self._ensure_eof_null_segment(work_dir)

            highest_written = max(segs.keys()) if segs else (state.start_index - 1)

            # Fast path: segment already finalized on disk (<1ms)
            if segs.get(index, 0) > 0:
                session.startup.mark(session_id, "first_segment_ready")
                if prefetch:
                    return seg_path
                state.last_served_index = index
                self._prune_hls_segments(work_dir, keep_center=index, session_id=session.session_id)
                # Restart before the last ~40 seconds run out. A seek or a new
                # foreground request supersedes the queued refill.
                if (state.paused_ahead
                        and state.timeline.seconds(index + 1, highest_written + 1, HLS_SEGMENT_DURATION) <= 40
                        and highest_written + 1 < session.hls_segment_count
                        and (not self._warm_task or self._warm_task.done())):
                    self._warm_task = asyncio.create_task(
                        self._warm_hls(session, highest_written + 1, state.generation)
                    )
                return seg_path

            # Check if currently running FFmpeg will produce `index` within the prefetch window
            window_upper = max(state.start_index, highest_written) + HLS_PREFETCH_WINDOW_AHEAD
            within_window = (
                running
                and state.start_index >= 0
                and index >= state.start_index
                and (index in segs or index >= highest_written)
                and index <= window_upper
            )

            if not within_window:
                # Always terminate any existing FFmpeg strictly inside self._hls_lock before spawning
                await self._terminate_hls_proc_locked(state)
                await self._terminate_active_ffmpeg()

                is_paused_resume = (
                    state.paused_ahead
                    and state.start_index >= 0
                    and index >= state.start_index
                    and index == highest_written + 1
                )
                work_dir.mkdir(parents=True, exist_ok=True)
                if is_paused_resume:
                    # Background refill must preserve the unplayed tail of the old window.
                    center = state.last_served_index if prefetch else index
                    self._prune_hls_segments(work_dir, keep_center=center, session_id=session.session_id)
                else:
                    self._clear_hls_files(work_dir)
                    state.eof_max_index = None
                    state.last_served_index = -1
                state.paused_ahead = False

                # Refresh signed URLs if session is approaching expiry
                if time.time() - session.created_at > SESSION_URL_REFRESH_SEC:
                    logger.info("Refreshing expired YouTube stream URLs for HLS %s", session.video_id)
                    refreshed_proxy, refreshed_route = await _resolve_youtube_route()
                    refreshed = await extract_video_info(
                        session.source_url,
                        quality=session.quality,
                        proxy_url=refreshed_proxy or "",
                        bypass_cache=True,
                    )
                    session.video_url = refreshed.streams.video_url
                    session.audio_url = refreshed.streams.audio_url
                    session.proxy_url = refreshed_proxy
                    session.route = refreshed_route
                    session.created_at = time.time()

                offset = state.timeline.restart(index, HLS_SEGMENT_DURATION, is_paused_resume)
                cmd = build_ffmpeg_hls_command(
                    session.video_url,
                    work_dir,
                    audio_url=session.audio_url,
                    start_index=index,
                    start_offset=offset,
                    seg_duration=HLS_SEGMENT_DURATION,
                    proxy_url=session.proxy_url,
                )
                logger.info(
                    "Starting FFmpeg HLS segmenter | session=%s | %s (%s+%s) | start_seg=%d (%.1fs) | route=%s",
                    session.session_id[:8],
                    session.resolution,
                    session.video_codec,
                    session.audio_codec,
                    index,
                    offset,
                    session.route,
                )
                proc = await self._spawn_ffmpeg(cmd, stdout_pipe=True, proxy_url=session.proxy_url)
                stderr_task = asyncio.create_task(
                    self._drain_stderr(proc, session.session_id),
                    name=f"ffmpeg-hls-stderr-{session.session_id[:8]}",
                )
                state.generation += 1
                next_gen = state.generation
                watchdog_task = asyncio.create_task(
                    self._hls_ahead_watchdog(session.session_id, next_gen),
                    name=f"ffmpeg-hls-watchdog-{session.session_id[:8]}",
                )
                state.proc = proc
                state.stderr_task = stderr_task
                state.watchdog_task = watchdog_task
                state.start_index = index
                state.started_at = _mod().time.monotonic()

                # Reset health window cleanly on seek/restart so seek latency isn't flagged as slow
                health = self._health
                if health is None or health.session_id != session.session_id:
                    health = self._init_health(session)
                else:
                    health.reset()
                state.packet_task = asyncio.create_task(
                    self._track_hls_packets(proc, health),
                    name=f"ffmpeg-hls-packets-{session.session_id[:8]}",
                )

            my_gen = state.generation
            watched_proc = state.proc

        # Poll asynchronously until seg_{index}.ts is guaranteed completely flushed
        deadline = _mod().time.monotonic() + wait_timeout

        while True:
            cur_state = self._hls_state
            if cur_state is None or cur_state.session_id != session.session_id:
                raise KeyError(f"HLS session closed while waiting for seg_{index}.ts")
            if cur_state.generation != my_gen:
                raise asyncio.CancelledError(f"HLS request for seg_{index}.ts superseded by seek")

            # FFmpeg's temp_file flag publishes each segment only after closing it.
            running = _is_proc_running(watched_proc)
            if seg_path.is_file() and seg_path.stat().st_size > 0:
                break
            if not running:
                exit_rc = _proc_returncode(watched_proc)
                if not cur_state.paused_ahead and exit_rc == 0:
                    segs = self._scan_hls_segments(work_dir)
                    cur_state.eof_max_index = max(segs, default=cur_state.start_index - 1)
                    if not prefetch:
                        cur_state.last_served_index = index
                    return self._ensure_eof_null_segment(work_dir)
                raise FileNotFoundError(f"FFmpeg exited (rc={exit_rc}) before producing seg_{index}.ts")

            if _mod().time.monotonic() >= deadline:
                logger.warning("HLS segment timeout | session=%s index=%d wait=%.1fs",
                               session_id[:8], index, wait_timeout)
                raise TimeoutError(f"Timed out waiting for HLS segment seg_{index}.ts")

            await _mod().asyncio.sleep(HLS_POLL_INTERVAL_SEC)

        session.startup.mark(session_id, "first_segment_ready")
        cur_state = self._hls_state
        if not prefetch and cur_state is not None and cur_state.session_id == session.session_id:
            cur_state.last_served_index = index
            self._prune_hls_segments(work_dir, keep_center=index, session_id=session.session_id)

        return seg_path

    async def _warm_hls(
        self, session: YouTubeStreamSession, index: int = 0, generation: int | None = None
    ) -> None:
        try:
            await self.ensure_hls_segment(session.session_id, index, prefetch=True, resume_generation=generation)
        except Exception as exc:
            logger.warning("HLS prefetch | session=%s error=%s", session.session_id[:8], type(exc).__name__)
