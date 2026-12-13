"""Virtual VOD HLS directory hygiene, segment pruning, and EOF null segment helpers."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import TYPE_CHECKING

from backend.youtube_models import (
    HLS_KEEP_BEHIND_SEGMENTS,
    HLS_MAX_CACHED_SEGMENTS,
    HLS_TEMP_ROOT,
    MPEGTS_NULL_PACKET,
)


class YouTubeHlsFsMixin:
    if TYPE_CHECKING:
        def _scan_hls_segments(self, work_dir: Path) -> dict[int, int]: ...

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
