"""Magnet & TorrServer streaming engine with pure-RAM cache and 3-tier subtitle casting."""

from __future__ import annotations

import asyncio
import logging
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from backend.config import config_manager
from backend.dlna_controller import dlna_controller, guess_mime_type
from backend.magnet_ffmpeg import (
    build_ffmpeg_burn_in_cmd,
    build_ffmpeg_soft_mux_cmd,
    detect_ffmpeg_encoders,
    escape_ffmpeg_filter_path,
    select_burn_in_encoder,
)
from backend.magnet_helpers import (
    BACKEND_DIR,
    CURATED_TRACKERS,
    MIN_VIDEO_SIZE_BYTES,
    SUBTITLE_EXTENSIONS,
    TORRSERVER_BIN,
    TORRSERVER_DATA_DIR,
    TORRSERVER_SUBS_DIR,
    VIDEO_EXTENSIONS,
    CachedTorrentMeta,
    CastMagnetRequest,
    InspectMagnetRequest,
    MuxSession,
    SubtitleMode,
    augment_magnet_trackers,
    build_torrserver_stream_url,
    detect_subtitle_language,
    episode_sort_key,
    extract_display_name,
    extract_episode_code,
    extract_info_hash,
    filter_and_match_files,
    is_subtitle_file,
    is_video_file,
    natural_sort_key,
)
from backend.magnet_mux import MagnetMuxMixin
from backend.magnet_routes import router
from backend.magnet_torrserver import TorrServerMixin

__all__ = [
    "BACKEND_DIR",
    "CURATED_TRACKERS",
    "MIN_VIDEO_SIZE_BYTES",
    "SUBTITLE_EXTENSIONS",
    "TORRSERVER_BIN",
    "TORRSERVER_DATA_DIR",
    "TORRSERVER_SUBS_DIR",
    "VIDEO_EXTENSIONS",
    "CachedTorrentMeta",
    "CastMagnetRequest",
    "InspectMagnetRequest",
    "MagnetEngine",
    "MuxSession",
    "SubtitleMode",
    "augment_magnet_trackers",
    "build_ffmpeg_burn_in_cmd",
    "build_ffmpeg_soft_mux_cmd",
    "build_torrserver_stream_url",
    "detect_ffmpeg_encoders",
    "detect_subtitle_language",
    "dlna_controller",
    "episode_sort_key",
    "escape_ffmpeg_filter_path",
    "extract_display_name",
    "extract_episode_code",
    "extract_info_hash",
    "filter_and_match_files",
    "is_subtitle_file",
    "is_video_file",
    "magnet_engine",
    "natural_sort_key",
    "router",
    "select_burn_in_encoder",
]

logger = logging.getLogger("sniffcast.magnet")


class MagnetEngine(TorrServerMixin, MagnetMuxMixin):
    """Manages TorrServer subprocess lifecycle, magnet inspection, and 3-tier subtitle casting."""

    def __init__(
        self,
        *,
        torrserver_bin: Path | None = None,
        data_dir: Path | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bin_path = torrserver_bin or TORRSERVER_BIN
        self._data_dir = data_dir or TORRSERVER_DATA_DIR
        self._subs_dir = self._data_dir / "subs"

        self._proc: asyncio.subprocess.Process | subprocess.Popen[bytes] | None = None
        self._owns_proc = False
        self._client: httpx.AsyncClient | None = http_client
        self._owns_client = http_client is None
        self._start_lock = asyncio.Lock()

        self._active_hash: str | None = None
        self._active_file_index: int | None = None
        self._runtime_stats: dict[str, Any] | None = None
        self._stats_task: asyncio.Task[None] | None = None

        self._sessions: dict[str, MuxSession] = {}
        self._meta_cache: dict[str, CachedTorrentMeta] = {}

    async def inspect_magnet(
        self,
        magnet_uri: str,
        *,
        timeout_sec: float = 20.0,
        poll_interval_sec: float = 0.5,
    ) -> dict[str, Any]:
        """Add magnet to TorrServer, wait for file metadata, filter/sort videos, and match subtitles."""
        augmented = augment_magnet_trackers(magnet_uri)
        info_hash = extract_info_hash(augmented)
        dn = extract_display_name(augmented)

        await self.ensure_started()
        client = self._get_client()

        add_resp = await client.post(
            "/torrents",
            json={
                "action": "add",
                "link": augmented,
                "title": dn,
                "save_to_db": False,
            },
            timeout=10.0,
        )
        add_resp.raise_for_status()
        torrent_data: dict[str, Any] = add_resp.json() if add_resp.content else {}
        resolved_hash = str(torrent_data.get("hash") or info_hash).lower()

        deadline = time.monotonic() + timeout_sec
        file_stats = torrent_data.get("file_stats") or []

        while not file_stats and time.monotonic() < deadline:
            await asyncio.sleep(poll_interval_sec)
            get_resp = await client.post(
                "/torrents",
                json={"action": "get", "hash": resolved_hash},
                timeout=8.0,
            )
            if get_resp.status_code == 200 and get_resp.content:
                data = get_resp.json()
                if isinstance(data, dict):
                    torrent_data = data
                    file_stats = data.get("file_stats") or []

        if not file_stats:
            raise TimeoutError("等待磁力种子元数据超时，请检查做种节点或稍后重试")

        title = (
            str(torrent_data.get("title") or "").strip()
            or str(torrent_data.get("name") or "").strip()
            or dn
            or resolved_hash[:12]
        )
        files = filter_and_match_files(file_stats)
        raw_map = {int(f["id"]): f for f in file_stats if "id" in f}

        self._meta_cache[resolved_hash] = CachedTorrentMeta(
            info_hash=resolved_hash,
            title=title,
            files=files,
            raw_files=raw_map,
        )

        return {
            "info_hash": resolved_hash,
            "title": title,
            "files": files,
        }

    async def cast_magnet(
        self,
        *,
        magnet_uri: str,
        title: str = "",
        file_index: int | None = None,
        subtitle_mode: SubtitleMode = "auto",
        subtitle_track_id: str | None = None,
        device_target: str | None = None,
    ) -> dict[str, Any]:
        """Resolve magnet file & subtitles, apply 3-tier subtitle strategy, and cast to DLNA TV."""
        info_hash = extract_info_hash(magnet_uri)
        meta = self._meta_cache.get(info_hash)
        if meta is None:
            await self.inspect_magnet(magnet_uri)
            meta = self._meta_cache.get(info_hash)
            if meta is None:
                raise RuntimeError("磁力元数据缓存失败")

        target_video: dict[str, Any] | None = None
        if file_index is not None:
            for item in meta.files:
                if item["index"] == file_index:
                    target_video = item
                    break
            if target_video is None and file_index in meta.raw_files:
                raw = meta.raw_files[file_index]
                norm_path = str(raw["path"]).replace("\\", "/")
                target_video = {
                    "index": file_index,
                    "name": Path(norm_path).name,
                    "path": norm_path,
                    "sizeBytes": int(raw.get("length", 0) or 0),
                }
        elif meta.files:
            target_video = meta.files[0]

        if target_video is None:
            raise ValueError("该磁力种子中未找到可播放的视频文件 (>= 50MB)")

        chosen_index = int(target_video["index"])
        video_name = str(target_video["name"])
        resolved_title = title.strip() or Path(video_name).stem or meta.title

        ext_sub, emb_sub_idx = self._resolve_subtitle_choice(
            meta, target_video, subtitle_mode, subtitle_track_id
        )

        # Clean up any previous magnet stream / FFmpeg process before launching a new one
        drop_old = self._active_hash is not None and self._active_hash != meta.info_hash
        await self.cleanup_active_stream(drop_torrent=drop_old)

        lan_video_url = build_torrserver_stream_url(
            self.lan_stream_base, meta.info_hash, chosen_index, video_name
        )
        local_video_url = build_torrserver_stream_url(
            self.local_api_base, meta.info_hash, chosen_index, video_name
        )

        lan_sub_url: str | None = None
        local_sub_url: str | None = None
        if ext_sub is not None:
            lan_sub_url = build_torrserver_stream_url(
                self.lan_stream_base, meta.info_hash, ext_sub["id"], ext_sub["name"]
            )
            local_sub_url = build_torrserver_stream_url(
                self.local_api_base, meta.info_hash, ext_sub["id"], ext_sub["name"]
            )

        gateway_base = config_manager.config.base_url()
        cast_url = lan_video_url
        cast_mime = guess_mime_type(video_name)
        dlna_subtitle_url: str | None = None

        if subtitle_mode == "external_soft" and ext_sub is not None and local_sub_url is not None:
            session_id = uuid.uuid4().hex[:12]
            sub_temp = await self._download_subtitle_temp(session_id, local_sub_url, ext_sub["name"])
            sub_ext = Path(ext_sub["name"]).suffix.lower().lstrip(".") or "srt"
            session = MuxSession(
                session_id=session_id,
                mode="external_soft",
                info_hash=meta.info_hash,
                file_index=chosen_index,
                video_local_url=local_video_url,
                subtitle_local_url=local_sub_url,
                subtitle_local_file=sub_temp,
                subtitle_ext=sub_ext,
                subtitle_lang=ext_sub.get("lang"),
                subtitle_title=ext_sub["name"],
            )
            self._sessions[session_id] = session
            cast_url = f"{gateway_base}/api/magnet/mux/{session_id}.mkv"
            cast_mime = "video/x-matroska"
            dlna_subtitle_url = None

        elif subtitle_mode == "burn_in":
            session_id = uuid.uuid4().hex[:12]
            sub_temp = None
            sub_ext = "srt"
            if ext_sub is not None and local_sub_url is not None:
                sub_temp = await self._download_subtitle_temp(session_id, local_sub_url, ext_sub["name"])
                sub_ext = Path(ext_sub["name"]).suffix.lower().lstrip(".") or "srt"
            encoder = select_burn_in_encoder()
            session = MuxSession(
                session_id=session_id,
                mode="burn_in",
                info_hash=meta.info_hash,
                file_index=chosen_index,
                video_local_url=local_video_url,
                subtitle_local_url=local_sub_url,
                subtitle_local_file=sub_temp,
                subtitle_ext=sub_ext,
                subtitle_lang=ext_sub.get("lang") if ext_sub else None,
                subtitle_title=ext_sub["name"] if ext_sub else "Embedded Subtitle",
                embedded_stream_index=emb_sub_idx,
                encoder=encoder,
            )
            self._sessions[session_id] = session
            cast_url = f"{gateway_base}/api/magnet/mux/{session_id}.mp4"
            cast_mime = "video/mp4"
            dlna_subtitle_url = None

        else:
            # auto / embedded / off -> direct TorrServer LAN stream with full Range 206
            cast_url = lan_video_url
            cast_mime = guess_mime_type(video_name)
            if subtitle_mode == "auto" and lan_sub_url is not None:
                dlna_subtitle_url = lan_sub_url

        try:
            cast_kwargs: dict[str, Any] = {
                "url": cast_url,
                "title": resolved_title,
                "mime_type": cast_mime,
                "subtitle_url": dlna_subtitle_url,
                "source_type": "magnet",
                "extra": {
                    "info_hash": meta.info_hash,
                    "file_index": chosen_index,
                    "subtitle_mode": subtitle_mode,
                },
            }
            if device_target:
                cast_kwargs["device_target"] = device_target
            status = await dlna_controller.cast_url(**cast_kwargs)
        except Exception:
            await self.cleanup_active_stream(drop_torrent=False)
            raise

        self._active_hash = meta.info_hash
        self._active_file_index = chosen_index
        await self.refresh_runtime_stats()
        self._start_stats_poller()
        status["magnet_stats"] = self.get_runtime_stats()
        return status


magnet_engine = MagnetEngine()
