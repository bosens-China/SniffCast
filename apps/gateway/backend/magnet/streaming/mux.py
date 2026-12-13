"""Subtitle selection and FFmpeg streaming mux mixin for MagnetEngine."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:
    import httpx

from backend.core.process import (
    close_pipes,
    drain_stderr,
    env_without_proxy,
    read_chunk,
    spawn,
    terminate,
)
from backend.magnet.metadata.subtitles import detect_subtitle_language
from backend.magnet.models import CachedTorrentMeta, MuxSession, SubtitleMode
from backend.magnet.streaming.ffmpeg import build_ffmpeg_burn_in_cmd, build_ffmpeg_soft_mux_cmd

logger = logging.getLogger("sniffcast.magnet")


class MagnetMuxMixin:
    if TYPE_CHECKING:
        _subs_dir: Path
        _sessions: dict[str, MuxSession]

        def _get_client(self) -> httpx.AsyncClient: ...
        async def _terminate_mux_proc(self, session: MuxSession) -> None: ...

    def _resolve_subtitle_choice(
        self,
        meta: CachedTorrentMeta,
        target_video: dict[str, Any],
        subtitle_mode: SubtitleMode,
        subtitle_track_id: str | None,
    ) -> tuple[dict[str, Any] | None, int | None]:
        """Return (external_sub_file_info, embedded_stream_index) based on mode and track ID."""
        if subtitle_mode in ("off", "embedded"):
            return None, None

        if subtitle_track_id:
            tid = subtitle_track_id.strip()
            if tid.startswith("emb:"):
                try:
                    return None, int(tid.split(":", 1)[1])
                except ValueError:
                    return None, 0
            ext_id_str = tid.split(":", 1)[1] if tid.startswith("ext:") else tid
            try:
                ext_id = int(ext_id_str)
            except ValueError:
                ext_id = -1
            if ext_id in meta.raw_files:
                raw = meta.raw_files[ext_id]
                name = Path(str(raw["path"]).replace("\\", "/")).name
                return (
                    {
                        "id": ext_id,
                        "path": str(raw["path"]),
                        "name": name,
                        "lang": detect_subtitle_language(name),
                    },
                    None,
                )

        matched = target_video.get("subtitles") or []
        if not matched:
            return None, None

        chosen_track = matched[0]
        if subtitle_mode == "auto":
            # DLNA CaptionInfoEx works best with .srt
            for tr in matched:
                if str(tr.get("name") or "").lower().endswith(".srt"):
                    chosen_track = tr
                    break

        try:
            ext_id = int(str(chosen_track["id"]).split(":", 1)[1])
        except (IndexError, ValueError):
            return None, None
        raw_sub = meta.raw_files.get(ext_id)
        if not raw_sub:
            return None, None
        name = Path(str(raw_sub["path"]).replace("\\", "/")).name
        return (
            {
                "id": ext_id,
                "path": str(raw_sub["path"]),
                "name": name,
                "lang": chosen_track.get("lang") or detect_subtitle_language(name),
            },
            None,
        )

    async def _download_subtitle_temp(
        self,
        session_id: str,
        sub_local_url: str,
        sub_name: str,
    ) -> Path | None:
        """Fetch external subtitle file from TorrServer into a local temp file for FFmpeg."""
        self._subs_dir.mkdir(parents=True, exist_ok=True)
        ext = Path(sub_name).suffix.lower() or ".srt"
        safe_hash = hashlib.md5(f"{session_id}:{sub_name}".encode("utf-8")).hexdigest()[:10]
        dest = self._subs_dir / f"sub_{session_id}_{safe_hash}{ext}"
        try:
            resp = await self._get_client().get(sub_local_url, timeout=15.0)
            resp.raise_for_status()
            if resp.content:
                dest.write_bytes(resp.content)
                return dest
        except Exception as exc:
            logger.warning("Could not pre-download subtitle %s: %s", sub_name, exc)
        return None

    def get_session(self, session_id: str) -> MuxSession | None:
        return self._sessions.get(session_id)

    def build_session_ffmpeg_cmd(self, session: MuxSession, start_sec: float = 0.0) -> list[str]:
        ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
        sub_file = (
            str(session.subtitle_local_file)
            if session.subtitle_local_file and session.subtitle_local_file.exists()
            else None
        )
        if session.mode == "external_soft":
            return build_ffmpeg_soft_mux_cmd(
                session.video_local_url,
                sub_file or (session.subtitle_local_url or ""),
                subtitle_ext=session.subtitle_ext,
                subtitle_lang=session.subtitle_lang,
                subtitle_title=session.subtitle_title,
                start_sec=start_sec,
                ffmpeg_bin=ffmpeg_bin,
            )
        return build_ffmpeg_burn_in_cmd(
            session.video_local_url,
            sub_file,
            subtitle_ext=session.subtitle_ext,
            embedded_stream_index=session.embedded_stream_index,
            encoder=session.encoder,
            start_sec=start_sec,
            ffmpeg_bin=ffmpeg_bin,
        )

    async def stream_mux_session(self, session: MuxSession) -> AsyncIterator[bytes]:
        """Launch FFmpeg for a MuxSession and yield stdout chunks with guaranteed cleanup."""
        await self._terminate_mux_proc(session)
        cmd = self.build_session_ffmpeg_cmd(session)
        logger.info("Starting magnet FFmpeg mux (%s): %s", session.mode, " ".join(cmd))

        proc = await spawn(cmd, stdout_pipe=True, env=env_without_proxy())
        session.active_proc = proc
        stderr_task = asyncio.create_task(
            drain_stderr(proc, lambda line: logger.debug("magnet ffmpeg[%s]: %s", session.session_id, line)),
            name=f"magnet-stderr-{session.session_id}",
        )

        try:
            while chunk := await read_chunk(proc, 65536):
                yield chunk
        except asyncio.CancelledError:
            raise
        finally:
            if session.active_proc is proc:
                await self._terminate_mux_proc(session)
            else:
                await terminate(proc, timeout=2.0)
            close_pipes(proc)
            if not stderr_task.done():
                stderr_task.cancel()
            try:
                await stderr_task
            except asyncio.CancelledError:
                pass
