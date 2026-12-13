"""Subtitle selection and FFmpeg streaming mux mixin for MagnetEngine."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:
    import httpx

from backend.magnet_ffmpeg import build_ffmpeg_burn_in_cmd, build_ffmpeg_soft_mux_cmd
from backend.magnet_helpers import (
    CachedTorrentMeta,
    MuxSession,
    SubtitleMode,
    detect_subtitle_language,
)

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
            # sub_local_url is absolute http://127.0.0.1:8090/stream/...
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
        if session.mode == "external_soft":
            sub_input = (
                str(session.subtitle_local_file)
                if session.subtitle_local_file and session.subtitle_local_file.exists()
                else (session.subtitle_local_url or "")
            )
            return build_ffmpeg_soft_mux_cmd(
                session.video_local_url,
                sub_input,
                subtitle_ext=session.subtitle_ext,
                subtitle_lang=session.subtitle_lang,
                subtitle_title=session.subtitle_title,
                start_sec=start_sec,
                ffmpeg_bin=ffmpeg_bin,
            )
        sub_path = (
            str(session.subtitle_local_file)
            if session.subtitle_local_file and session.subtitle_local_file.exists()
            else None
        )
        return build_ffmpeg_burn_in_cmd(
            session.video_local_url,
            sub_path,
            subtitle_ext=session.subtitle_ext,
            embedded_stream_index=session.embedded_stream_index,
            encoder=session.encoder,
            start_sec=start_sec,
            ffmpeg_bin=ffmpeg_bin,
        )

    @staticmethod
    async def _drain_stderr(stream: Any, session_id: str, *, is_popen: bool = False) -> None:
        """Continuously drain FFmpeg stderr so the Windows pipe buffer never fills and deadlocks."""
        if stream is None:
            return
        try:
            while True:
                line = await asyncio.to_thread(stream.readline) if is_popen else await stream.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    logger.debug("magnet ffmpeg[%s]: %s", session_id, text)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def stream_mux_session(self, session: MuxSession) -> AsyncIterator[bytes]:
        """Launch FFmpeg for a MuxSession and yield stdout chunks with guaranteed cleanup."""
        await self._terminate_mux_proc(session)
        cmd = self.build_session_ffmpeg_cmd(session)
        logger.info("Starting magnet FFmpeg mux (%s): %s", session.mode, " ".join(cmd))

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        mux_env = {
            k: v
            for k, v in os.environ.items()
            if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")
        }
        proc: Any
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creationflags,
                env=mux_env,
            )
        except NotImplementedError:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creationflags,
                env=mux_env,
            )

        is_popen = isinstance(proc, subprocess.Popen)
        session.active_proc = proc
        stderr_task = asyncio.create_task(
            self._drain_stderr(proc.stderr, session.session_id, is_popen=is_popen),
            name=f"magnet-stderr-{session.session_id}",
        )

        try:
            assert proc.stdout is not None
            while True:
                chunk = (
                    await asyncio.to_thread(proc.stdout.read, 65536)
                    if is_popen
                    else await proc.stdout.read(65536)
                )
                if not chunk:
                    break
                yield chunk
        except asyncio.CancelledError:
            raise
        finally:
            if session.active_proc is proc:
                await self._terminate_mux_proc(session)
            else:
                running = (proc.poll() is None) if is_popen else (proc.returncode is None)
                if running:
                    try:
                        proc.terminate()
                        if is_popen:
                            await asyncio.to_thread(proc.wait, 2.0)
                        else:
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                    except Exception:
                        try:
                            proc.kill()
                            if is_popen:
                                await asyncio.to_thread(proc.wait, 2.0)
                            else:
                                await proc.wait()
                        except Exception:
                            pass
            if is_popen:
                try:
                    if proc.stdout:
                        proc.stdout.close()
                    if proc.stderr:
                        proc.stderr.close()
                except Exception:
                    pass
            if not stderr_task.done():
                stderr_task.cancel()
            try:
                await stderr_task
            except asyncio.CancelledError:
                pass
