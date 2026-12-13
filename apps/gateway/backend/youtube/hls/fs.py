"""Virtual VOD HLS directory hygiene, process teardown, segment pruning, and EOF null helpers."""

from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
from typing import TYPE_CHECKING, Any

from backend.core.process import AnyProcess, close_pipes
from backend.youtube.models import (
    HLS_KEEP_BEHIND_SEGMENTS,
    HLS_MAX_CACHED_SEGMENTS,
    HLS_TEMP_ROOT,
    MPEGTS_NULL_PACKET,
    _HlsSegmenterState,
)


class YouTubeHlsFsMixin:
    if TYPE_CHECKING:
        _hls_lock: asyncio.Lock
        _hls_state: _HlsSegmenterState | None

        def _scan_hls_segments(self, work_dir: Path) -> dict[int, int]: ...
        async def _cancel_task(self, task: asyncio.Task[Any] | None) -> None: ...
        async def _terminate_process(self, proc: AnyProcess | None) -> None: ...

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
        close_pipes(proc)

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

    @staticmethod
    def _remove_hls_dir(path: Path) -> None:
        try:
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        except Exception:
            pass

    def _cleanup_all_hls_dirs(self) -> None:
        try:
            if HLS_TEMP_ROOT.exists():
                for child in HLS_TEMP_ROOT.iterdir():
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
        except Exception:
            pass

    @staticmethod
    def _clear_hls_files(work_dir: Path) -> None:
        if not work_dir.exists():
            return
        try:
            for child in work_dir.iterdir():
                if child.is_file():
                    try:
                        child.unlink()
                    except OSError:
                        pass
        except OSError:
            pass

    def _prune_hls_segments(self, work_dir: Path, keep_center: int, session_id: str) -> None:
        """Delete old segments < keep_center - 3 and keep disk cache bounded around keep_center."""
        segs = self._scan_hls_segments(work_dir)
        if not segs:
            return
        to_delete: list[int] = [
            idx for idx in sorted(segs.keys()) if idx < keep_center - HLS_KEEP_BEHIND_SEGMENTS
        ]
        remaining_count = len(segs) - len(to_delete)
        if remaining_count > HLS_MAX_CACHED_SEGMENTS:
            candidates = [
                idx for idx in sorted(segs.keys()) if idx not in to_delete and idx < keep_center
            ]
            for idx in candidates:
                if remaining_count <= HLS_MAX_CACHED_SEGMENTS:
                    break
                to_delete.append(idx)
                remaining_count -= 1

        for idx in to_delete:
            try:
                (work_dir / f"seg_{idx}.ts").unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _ensure_eof_null_segment(work_dir: Path) -> Path:
        work_dir.mkdir(parents=True, exist_ok=True)
        null_path = work_dir / "_eof_null.ts"
        try:
            if not null_path.exists() or null_path.stat().st_size != len(MPEGTS_NULL_PACKET):
                null_path.write_bytes(MPEGTS_NULL_PACKET)
        except OSError:
            null_path.write_bytes(MPEGTS_NULL_PACKET)
        return null_path
