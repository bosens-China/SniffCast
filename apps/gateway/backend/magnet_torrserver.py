"""TorrServer subprocess management, RAM cache configuration, and runtime stats mixin."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING, Any

import httpx

from backend.config import config_manager
from backend.magnet_models import MuxSession

logger = logging.getLogger("sniffcast.magnet")


class TorrServerMixin:
    if TYPE_CHECKING:
        _bin_path: Path
        _data_dir: Path
        _subs_dir: Path
        _proc: asyncio.subprocess.Process | subprocess.Popen[bytes] | None
        _owns_proc: bool
        _client: httpx.AsyncClient | None
        _owns_client: bool
        _sessions: dict[str, MuxSession]
        _active_hash: str | None
        _active_file_index: int | None
        _runtime_stats: dict[str, Any] | None
        _stats_task: asyncio.Task[None] | None
        _start_lock: asyncio.Lock

    @property
    def local_api_base(self) -> str:
        return f"http://127.0.0.1:{config_manager.config.torrserver_port}"

    @property
    def lan_stream_base(self) -> str:
        cfg = config_manager.config
        return f"http://{cfg.resolved_lan_ip()}:{cfg.torrserver_port}"

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            # trust_env=False ensures local proxy (Clash/Mihomo) never intercepts 127.0.0.1
            self._client = httpx.AsyncClient(
                base_url=self.local_api_base,
                timeout=httpx.Timeout(connect=5.0, read=20.0, write=10.0, pool=5.0),
                trust_env=False,
            )
            self._owns_client = True
        return self._client

    async def _is_torrserver_alive(self) -> bool:
        try:
            resp = await self._get_client().get("/echo", timeout=2.0)
            return resp.status_code == 200
        except Exception:
            return False

    async def configure_ram_cache(self, cache_mb: int | None = None) -> dict[str, Any]:
        """Configure TorrServer for pure-RAM caching (zero disk wear)."""
        mb = int(cache_mb if cache_mb is not None else config_manager.config.torrserver_cache_mb)
        client = self._get_client()

        base_sets: dict[str, Any] = {}
        try:
            get_resp = await client.post("/settings", json={"action": "get"}, timeout=5.0)
            if get_resp.status_code == 200:
                parsed = get_resp.json()
                if isinstance(parsed, dict):
                    base_sets.update(parsed)
        except Exception as exc:
            logger.debug("TorrServer /settings get skipped: %s", exc)

        ram_overrides: dict[str, Any] = {
            "CacheSize": mb * 1024 * 1024,
            "UseDisk": False,
            "RemoveCacheOnDrop": True,
            "PreloadCache": 20,
            "ReaderReadAHead": 95,
            "RetrackersMode": 1,
            "EnableDLNA": False,
            "EnableRutorSearch": False,
            "TorrentDisconnectTimeout": 30,
            "ConnectionsLimit": 60,
        }
        merged = {**base_sets, **ram_overrides}

        resp = await client.post("/settings", json={"action": "set", "sets": merged}, timeout=5.0)
        resp.raise_for_status()
        logger.info("TorrServer configured for pure-RAM cache: %d MB (UseDisk=False)", mb)
        return merged

    async def start(self) -> None:
        """Start TorrServer subprocess (bound to 0.0.0.0) and apply pure-RAM cache settings."""
        async with self._start_lock:
            self._data_dir.mkdir(parents=True, exist_ok=True)
            self._subs_dir.mkdir(parents=True, exist_ok=True)

            if await self._is_torrserver_alive():
                logger.info("Reusing existing TorrServer instance on port %d", config_manager.config.torrserver_port)
                try:
                    await self.configure_ram_cache()
                except Exception as exc:
                    logger.warning("Failed to push RAM cache settings to existing TorrServer: %s", exc)
                return

            if not self._bin_path.exists() or self._bin_path.stat().st_size == 0:
                logger.warning(
                    "TorrServer binary missing at %s. Run `uv run python scripts/download_torrserver.py`.",
                    self._bin_path,
                )
                return

            port = config_manager.config.torrserver_port
            cmd = [
                str(self._bin_path),
                "--port",
                str(port),
                "--ip",
                "0.0.0.0",
                "--path",
                str(self._data_dir),
            ]
            logger.info("Starting TorrServer on 0.0.0.0:%d (%s)", port, self._bin_path)
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            torr_env = {
                k: v
                for k, v in os.environ.items()
                if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")
            }
            # Use subprocess.Popen so TorrServer starts cleanly even under uvicorn --reload
            # (which uses SelectorEventLoop on Windows where asyncio.create_subprocess_exec raises NotImplementedError).
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                env=torr_env,
            )
            self._owns_proc = True

            # Wait up to 8 seconds for TorrServer HTTP server to become responsive
            ready = False
            for _ in range(32):
                if self._proc.poll() is not None:
                    raise RuntimeError(f"TorrServer exited prematurely with code {self._proc.returncode}")
                if await self._is_torrserver_alive():
                    ready = True
                    break
                await asyncio.sleep(0.25)

            if not ready:
                await self._terminate_torrserver_proc()
                raise RuntimeError(f"TorrServer failed to respond on port {port} within timeout")

            await self.configure_ram_cache()

    async def ensure_started(self) -> None:
        """Ensure TorrServer is running; raises clear RuntimeError if binary is missing."""
        if await self._is_torrserver_alive():
            return
        await self.start()
        if not await self._is_torrserver_alive():
            raise RuntimeError(
                f"TorrServer 未运行，请先执行 `uv run python scripts/download_torrserver.py` 下载至 {self._bin_path}"
            )

    async def _terminate_torrserver_proc(self) -> None:
        if self._proc is not None and self._owns_proc:
            proc: Any = self._proc
            self._proc = None
            self._owns_proc = False
            is_popen = isinstance(proc, subprocess.Popen)
            running = (proc.poll() is None) if is_popen else (proc.returncode is None)
            if running:
                try:
                    proc.terminate()
                    if is_popen:
                        await asyncio.to_thread(proc.wait, 3.0)
                    else:
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                except (asyncio.TimeoutError, subprocess.TimeoutExpired):
                    proc.kill()
                    if is_popen:
                        await asyncio.to_thread(proc.wait, 2.0)
                    else:
                        await proc.wait()
                except ProcessLookupError:
                    pass

    async def stop(self) -> None:
        """Clean up active FFmpeg streams, stop stats poller, and shut down TorrServer."""
        await self.cleanup_active_stream(drop_torrent=True)
        await self._terminate_torrserver_proc()
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def _terminate_mux_proc(self, session: MuxSession) -> None:
        proc: Any = session.active_proc
        session.active_proc = None
        if proc is None:
            return
        is_popen = isinstance(proc, subprocess.Popen)
        running = (proc.poll() is None) if is_popen else (proc.returncode is None)
        if running:
            try:
                proc.terminate()
                if is_popen:
                    await asyncio.to_thread(proc.wait, 2.5)
                else:
                    await asyncio.wait_for(proc.wait(), timeout=2.5)
            except (asyncio.TimeoutError, subprocess.TimeoutExpired):
                proc.kill()
                try:
                    if is_popen:
                        await asyncio.to_thread(proc.wait, 2.0)
                    else:
                        await proc.wait()
                except Exception:
                    pass
            except ProcessLookupError:
                pass

    async def cleanup_active_stream(self, drop_torrent: bool = False) -> None:
        """Stop background stats polling, kill active FFmpeg mux processes, and delete temp subs."""
        if self._stats_task and not self._stats_task.done():
            self._stats_task.cancel()
            try:
                await self._stats_task
            except asyncio.CancelledError:
                pass
        self._stats_task = None

        for session in list(self._sessions.values()):
            await self._terminate_mux_proc(session)
            if session.subtitle_local_file and session.subtitle_local_file.exists():
                try:
                    session.subtitle_local_file.unlink()
                except OSError:
                    pass
        self._sessions.clear()

        if drop_torrent and self._active_hash:
            old_hash = self._active_hash
            try:
                await self._get_client().post(
                    "/torrents",
                    json={"action": "drop", "hash": old_hash},
                    timeout=3.0,
                )
            except Exception:
                pass

        self._active_hash = None
        self._active_file_index = None
        self._runtime_stats = None

    def get_runtime_stats(self) -> dict[str, Any] | None:
        """Return latest cached MagnetRuntimeStats for status enrichment (or None when idle)."""
        if self._runtime_stats is None:
            return None
        return dict(self._runtime_stats)

    async def refresh_runtime_stats(self) -> dict[str, Any] | None:
        """Query TorrServer for live download speed, peer count, and preload percentage."""
        if not self._active_hash:
            self._runtime_stats = None
            return None
        try:
            resp = await self._get_client().post(
                "/torrents",
                json={"action": "get", "hash": self._active_hash},
                timeout=3.0,
            )
            if resp.status_code != 200:
                return self._runtime_stats
            data = resp.json()
            if not isinstance(data, dict):
                return self._runtime_stats

            download_speed = int(round(float(data.get("download_speed") or 0.0)))
            peers = int(data.get("active_peers") or data.get("total_peers") or 0)
            preload_size = float(data.get("preload_size") or 0.0)
            preloaded_bytes = float(data.get("preloaded_bytes") or 0.0)
            if preload_size > 0:
                preload_pct = round(min(100.0, max(0.0, (preloaded_bytes / preload_size) * 100.0)), 1)
            elif int(data.get("stat") or 0) >= 3 and float(data.get("loaded_size") or 0) > 0:
                preload_pct = 100.0
            else:
                preload_pct = 0.0

            stats: dict[str, Any] = {
                "downloadSpeedBytes": max(0, download_speed),
                "peers": max(0, peers),
                "preloadPercent": preload_pct,
            }
            if self._active_file_index is not None:
                stats["activeFileIndex"] = self._active_file_index
            self._runtime_stats = stats
            return dict(stats)
        except Exception as exc:
            logger.debug("Magnet stats poll error: %s", exc)
            return self._runtime_stats

    def _start_stats_poller(self) -> None:
        if self._stats_task is None or self._stats_task.done():
            self._stats_task = asyncio.create_task(self._stats_poll_loop(), name="magnet-stats")

    async def _stats_poll_loop(self) -> None:
        while self._active_hash:
            await self.refresh_runtime_stats()
            await asyncio.sleep(1.5)
