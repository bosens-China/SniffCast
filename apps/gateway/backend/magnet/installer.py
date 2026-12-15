"""On-demand TorrServer installation state machine with live progress WebSocket broadcasts."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Literal

from backend.magnet.streaming.download import (
    TorrServerPlatformTarget,
    download_torrserver_binary,
    resolve_torrserver_platform,
    validate_executable_magic,
)

if TYPE_CHECKING:
    from backend.magnet.engine import MagnetEngine

logger = logging.getLogger("sniffcast.magnet.installer")

TorrServerInstallState = Literal[
    "not_installed",
    "installing",
    "starting",
    "ready",
    "error",
    "unsupported",
]
EventBroadcaster = Callable[[str, dict[str, Any]], Awaitable[None]]

__all__ = [
    "TorrServerInstallState",
    "TorrServerInstaller",
    "TorrServerPlatformTarget",
    "download_torrserver_binary",
    "resolve_torrserver_platform",
    "torrserver_installer",
    "validate_executable_magic",
]


class TorrServerInstaller:
    """Manages on-demand TorrServer download, verification, and startup with live status events."""

    def __init__(self, *, target: TorrServerPlatformTarget | None = None) -> None:
        self._target = target
        self._broadcaster: EventBroadcaster | None = None
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._status: TorrServerInstallState = "not_installed"
        self._stage = "尚未安装 TorrServer"
        self._version = ""
        self._downloaded_bytes = 0
        self._total_bytes = 0
        self._error: str | None = None

    @property
    def target(self) -> TorrServerPlatformTarget:
        return self._target or resolve_torrserver_platform()

    def set_event_broadcaster(self, broadcaster: EventBroadcaster | None) -> None:
        self._broadcaster = broadcaster

    def _snapshot(self, *, installed: bool, running: bool) -> dict[str, Any]:
        tgt = self.target
        pct = 0.0
        if self._status == "ready":
            pct = 100.0
        elif self._total_bytes > 0:
            pct = round(min(99.0, (self._downloaded_bytes / self._total_bytes) * 100.0), 1)
        return {
            "status": self._status,
            "installed": installed,
            "running": running,
            "supported": tgt.supported,
            "platform_key": tgt.platform_key,
            "platform_label": tgt.platform_label,
            "asset_name": tgt.asset_name,
            "version": self._version,
            "stage": self._stage,
            "downloaded_bytes": self._downloaded_bytes,
            "total_bytes": self._total_bytes,
            "progress_pct": pct,
            "error": self._error,
        }

    async def _emit(self, *, installed: bool, running: bool) -> None:
        if self._broadcaster is None:
            return
        try:
            await self._broadcaster("torrserver_install", self._snapshot(installed=installed, running=running))
        except Exception as exc:
            logger.debug("TorrServer WS broadcast skipped: %s", exc)

    def _binary_exists(self, engine: MagnetEngine) -> bool:
        try:
            return engine._bin_path.exists() and engine._bin_path.stat().st_size > 0
        except OSError:
            return False

    async def get_status(self, engine: MagnetEngine) -> dict[str, Any]:
        installed = self._binary_exists(engine)
        running = await engine._is_torrserver_alive()
        if self._task is not None and not self._task.done():
            return self._snapshot(installed=installed, running=running)

        if running or (installed and self._status != "error"):
            self._status = "ready"
            self._stage = "TorrServer 已就绪"
            self._error = None
            return self._snapshot(installed=True, running=running)

        if not self.target.supported:
            self._status = "unsupported"
            self._stage = f"暂不支持自动安装当前系统：{self.target.platform_label}"
            return self._snapshot(installed=False, running=False)

        if self._status != "error":
            self._status = "not_installed"
            self._stage = "默认未安装，点击磁力资源时按需自动安装"
        return self._snapshot(installed=installed, running=False)

    async def _start_existing_binary(self, engine: MagnetEngine) -> dict[str, Any]:
        self._status = "starting"
        self._stage = "正在启动本地 TorrServer..."
        self._error = None
        await self._emit(installed=True, running=False)
        try:
            await engine.start()
            if not await engine._is_torrserver_alive():
                raise RuntimeError("本地 TorrServer 启动超时，请重试")
            self._status = "ready"
            self._stage = "TorrServer 已就绪"
            self._error = None
            await self._emit(installed=True, running=True)
            return self._snapshot(installed=True, running=True)
        except Exception as exc:
            self._status = "error"
            self._stage = "启动失败"
            self._error = str(exc)
            exists = self._binary_exists(engine)
            await self._emit(installed=exists, running=False)
            return self._snapshot(installed=exists, running=False)

    async def start_install(self, engine: MagnetEngine) -> dict[str, Any]:
        async with self._lock:
            installed = self._binary_exists(engine)
            running = await engine._is_torrserver_alive()
            if self._task is not None and not self._task.done():
                return self._snapshot(installed=installed, running=running)

            if running:
                self._status = "ready"
                self._stage = "TorrServer 已在运行"
                self._error = None
                return self._snapshot(installed=True, running=True)

            if installed:
                return await self._start_existing_binary(engine)

            tgt = self.target
            if not tgt.supported:
                self._status = "unsupported"
                self._stage = f"暂不支持当前系统 ({tgt.platform_label}) 自动安装"
                self._error = self._stage
                return self._snapshot(installed=False, running=False)

            self._status = "installing"
            self._stage = f"正在获取 {tgt.platform_label} 安装包信息..."
            self._version = ""
            self._downloaded_bytes = 0
            self._total_bytes = 0
            self._error = None
            await self._emit(installed=False, running=False)
            self._task = asyncio.create_task(self._run_install(engine, tgt), name="torrserver-install")
            return self._snapshot(installed=False, running=False)

    async def _run_install(self, engine: MagnetEngine, tgt: TorrServerPlatformTarget) -> None:
        async def _on_progress(stage: str, version: str, downloaded: int, total: int) -> None:
            self._stage = stage
            if version:
                self._version = version
            self._downloaded_bytes = downloaded
            self._total_bytes = total
            await self._emit(installed=False, running=False)

        try:
            await download_torrserver_binary(engine._bin_path, target=tgt, on_progress=_on_progress)
            self._status = "starting"
            self._stage = "下载完成，正在启动 TorrServer..."
            await self._emit(installed=True, running=False)
            await engine.start()
            if not await engine._is_torrserver_alive():
                raise RuntimeError("TorrServer 已下载但未能成功启动，请重试")
            self._status = "ready"
            self._stage = "TorrServer 已安装并就绪"
            self._error = None
            await self._emit(installed=True, running=True)
        except Exception as exc:
            self._status = "error"
            self._stage = "安装失败"
            self._error = str(exc)
            await self._emit(installed=self._binary_exists(engine), running=False)


torrserver_installer = TorrServerInstaller()
