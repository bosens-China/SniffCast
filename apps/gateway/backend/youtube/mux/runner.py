"""FFmpeg subprocess lifecycle, HLS health scanning, and MKV MuxBuffer streaming mixin."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator

from backend.core.process import (
    AnyProcess,
    close_pipes,
    drain_stderr,
    ffmpeg_env,
    is_popen,
    is_running,
    read_chunk,
    returncode,
    spawn,
    terminate,
)
from backend.youtube.models import (
    _HLS_SEG_NAME_RE,
    HLS_SEGMENT_DURATION,
    STREAM_CHUNK_SIZE,
    YouTubeStreamSession,
    _HlsSegmenterState,
)
from backend.youtube.mux.ffmpeg import build_ffmpeg_command
from backend.youtube.mux.playback import MuxBuffer, StreamMetrics
from backend.youtube.relay.pool import is_youtube_cdn_url
from backend.youtube.relay.server import YouTubeChunkRelay

logger = logging.getLogger("sniffcast.youtube")


class YouTubeMuxMixin:
    if TYPE_CHECKING:
        _active_session: YouTubeStreamSession | None
        _mux: MuxBuffer | None
        _proc_lock: asyncio.Lock
        _health: StreamMetrics | None
        _relay: YouTubeChunkRelay

        def get_session(self, session_id: str) -> YouTubeStreamSession | None: ...
        def _init_health(self, session: YouTubeStreamSession) -> StreamMetrics: ...

    def _scan_hls_segments(self, work_dir: Path) -> dict[int, int]:
        """Return {segment_index: size_bytes} for seg_*.ts files currently in work_dir."""
        result: dict[int, int] = {}
        if not work_dir.exists():
            return result
        try:
            with os.scandir(work_dir) as it:
                for entry in it:
                    if not entry.is_file():
                        continue
                    match = _HLS_SEG_NAME_RE.match(entry.name)
                    if not match:
                        continue
                    try:
                        result[int(match.group(1))] = entry.stat().st_size
                    except OSError:
                        continue
        except OSError:
            pass
        return result

    def _refresh_hls_health_metrics(
        self,
        health: StreamMetrics,
        hls_state: _HlsSegmenterState | None,
    ) -> tuple[int, float]:
        """Refresh HLS buffer estimate; returns (buffer_pct, buffer_sec)."""
        if hls_state is None or hls_state.session_id != health.session_id:
            return 0, 0.0

        segs = self._scan_hls_segments(hls_state.work_dir)
        proc_running = is_running(hls_state.proc)
        rc = returncode(hls_state.proc)
        if (
            hls_state.start_index >= 0
            and not hls_state.paused_ahead
            and not proc_running
            and rc == 0
            and segs
        ):
            health.eof_reached = True
            if hls_state.eof_max_index is None:
                hls_state.eof_max_index = max(segs.keys())

        if not proc_running and rc not in (None, 0) and not hls_state.paused_ahead:
            health.failed = True
        if not segs:
            return (100 if health.eof_reached else 0), 0.0

        cursor = hls_state.last_served_index
        if cursor < 0:
            cursor = max(0, hls_state.start_index) - 1
        # Count only consecutive, atomically published segments.
        ahead = 0
        while segs.get(cursor + ahead + 1, 0) > 0:
            ahead += 1
        hls_state.timeline.update(hls_state.work_dir)
        buffer_sec = hls_state.timeline.seconds(cursor + 1, cursor + 1 + ahead, HLS_SEGMENT_DURATION)
        session = self._active_session
        if session and session.duration > 0:
            timeline = hls_state.timeline
            boundary = timeline.offset
            if cursor + 1 >= timeline.start:
                boundary += timeline.seconds(timeline.start, cursor + 1, HLS_SEGMENT_DURATION)
            else:
                boundary -= timeline.seconds(cursor + 1, timeline.start, HLS_SEGMENT_DURATION)
            buffer_sec = min(buffer_sec, max(0.0, session.duration - boundary))
        if health.eof_reached or hls_state.paused_ahead:
            buffer_pct = 100
        else:
            buffer_pct = min(100, max(0, int(round((buffer_sec / 180.0) * 100.0))))
        return buffer_pct, buffer_sec

    async def _spawn_ffmpeg(
        self,
        cmd: list[str],
        *,
        stdout_pipe: bool,
        proxy_url: str | None,
    ) -> AnyProcess:
        return await spawn(cmd, stdout_pipe=stdout_pipe, env=ffmpeg_env(proxy_url))

    async def _terminate_process(self, proc: AnyProcess | None) -> None:
        await terminate(proc, timeout=1.5)

    async def _cancel_task(self, task: asyncio.Task[Any] | None) -> None:
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _terminate_active_ffmpeg(self, expected: MuxBuffer | None = None) -> None:
        async with self._proc_lock:
            if self._mux is not None and (expected is None or self._mux is expected):
                await self._close_mux(self._mux)

    async def _close_mux(self, mux: MuxBuffer) -> None:
        self._mux = None
        await self._cancel_task(mux.task)
        mux.close(discard=True)

    async def _drain_stderr(self, proc: AnyProcess, session_id: str) -> None:
        def _on_line(text: str) -> None:
            logger.warning("ffmpeg[%s]: %s", session_id[:8], text)
            if "reconnect" in text.lower():
                health = self._health
                if health is not None and health.session_id == session_id:
                    health.reconnects += 1
                    health.last_reconnect_at = time.monotonic()

        await drain_stderr(proc, _on_line)

    async def _expire_unclaimed(self, mux: MuxBuffer) -> None:
        await asyncio.sleep(60)
        async with self._proc_lock:
            if self._mux is mux and not mux.claimed:
                await self._close_mux(mux)
                mux.metrics.reset()
                mux.metrics.waiting_for_tv = True

    async def _open_mux(self, session: YouTubeStreamSession, start: float, *, claim: bool) -> MuxBuffer:
        async with self._proc_lock:
            if self.get_session(session.session_id) is not session:
                raise KeyError("YouTube session changed")
            current = self._mux
            if current:
                if (
                    current.session_id == session.session_id
                    and not current.claimed
                    and abs(current.start - start) < 0.01
                    and not current.error
                ):
                    current.claimed = claim
                    return current
                await self._close_mux(current)
                if self.get_session(session.session_id) is not session:
                    raise KeyError("YouTube session changed")

            health = self._init_health(session)
            mux = MuxBuffer(session.session_id, start, health)
            mux.claimed = claim
            self._mux = mux
            mux.task = asyncio.create_task(self._pump_mux(session, mux), name=f"yt-mux-{session.session_id[:8]}")
            return mux

    async def _resolve_ffmpeg_inputs(
        self,
        session: YouTubeStreamSession,
    ) -> tuple[str, str | None, str | None]:
        """Route googlevideo.com streams through local chunked-&range= loopback relay."""
        video_relayed = False
        audio_relayed = False
        video_in = session.video_url
        audio_in = session.audio_url

        if not session.hls_segment_count and session.duration <= 0.0:
            return video_in, audio_in, session.proxy_url

        active_port = self._relay.port
        port_tag = f"http://127.0.0.1:{active_port}/" if active_port > 0 else ""

        if is_youtube_cdn_url(video_in):
            if not (session.relay_video_url and port_tag and session.relay_video_url.startswith(port_tag)):
                session.relay_video_url = await self._relay.register_stream(
                    session_id=session.session_id,
                    url=video_in,
                    headers=session.video_headers,
                    proxy_url=session.proxy_url,
                    total_size=session.video_filesize,
                    is_audio=False,
                )
            video_in = session.relay_video_url
            video_relayed = video_in.startswith("http://127.0.0.1:")

        if audio_in and is_youtube_cdn_url(audio_in):
            port_tag = f"http://127.0.0.1:{self._relay.port}/" if self._relay.port > 0 else ""
            if not (session.relay_audio_url and port_tag and session.relay_audio_url.startswith(port_tag)):
                session.relay_audio_url = await self._relay.register_stream(
                    session_id=session.session_id,
                    url=audio_in,
                    headers=session.audio_headers,
                    proxy_url=session.proxy_url,
                    total_size=session.audio_filesize,
                    is_audio=True,
                )
            audio_in = session.relay_audio_url
            audio_relayed = audio_in.startswith("http://127.0.0.1:")

        all_relayed = video_relayed and (audio_in is None or audio_relayed)
        ffmpeg_proxy = None if all_relayed else session.proxy_url
        return video_in, audio_in, ffmpeg_proxy

    async def _pump_mux(self, session: YouTubeStreamSession, mux: MuxBuffer) -> None:
        sid = session.session_id
        proc: AnyProcess | None = None
        stderr: asyncio.Task[None] | None = None
        try:
            video_in, audio_in, ffmpeg_proxy = await self._resolve_ffmpeg_inputs(session)
            cmd = build_ffmpeg_command(
                video_in,
                audio_url=audio_in,
                start_sec=mux.start,
                proxy_url=ffmpeg_proxy,
                container=session.container,
            )
            logger.info(
                "YouTube mux | session=%s resolution=%s start=%.2f cap=%dMiB",
                sid[:8],
                session.resolution,
                mux.start,
                mux.limit // (1024 * 1024),
            )
            proc = await self._spawn_ffmpeg(cmd, stdout_pipe=True, proxy_url=ffmpeg_proxy)
            stderr = asyncio.create_task(self._drain_stderr(proc, sid))
            raw_proc: Any = proc
            wrote_bytes = False
            while True:
                size = min(STREAM_CHUNK_SIZE, await mux.writable())
                chunk = await read_chunk(proc, size)
                if not chunk:
                    rc = await asyncio.to_thread(raw_proc.wait) if is_popen(proc) else await raw_proc.wait()
                    if rc != 0 or not wrote_bytes:
                        raise RuntimeError("FFmpeg could not read YouTube stream")
                    mux.metrics.eof_reached = True
                    break
                session.startup.mark(sid, "first_mux_bytes")
                wrote_bytes = True
                mux.push(chunk)
        except Exception as exc:
            mux.metrics.failed = True
            mux.error = exc
            logger.warning("YouTube mux error | session=%s type=%s", sid[:8], type(exc).__name__)
        finally:
            try:
                if proc is not None:
                    await self._terminate_process(proc)
                    await self._cancel_task(stderr)
                    close_pipes(proc)
            finally:
                mux.close()

    async def stream_session(self, session_id: str, start: float | None = None) -> AsyncIterator[bytes]:
        session = self.get_session(session_id)
        if session is None or session.mode != "mkv":
            raise KeyError(f"Unknown YouTube session: {session_id}")
        session.startup.mark(session_id, "tv_stream_request")
        seek_sec = max(0.0, start) if start is not None else session.start_sec
        mux = await self._open_mux(session, seek_sec, claim=True)
        try:
            while (chunk := await mux.read()) is not None:
                session.startup.mark(session_id, "first_response_bytes")
                yield chunk
        finally:
            await self._terminate_active_ffmpeg(mux)
