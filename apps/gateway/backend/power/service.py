"""Cross-platform host shutdown & hibernate/sleep scheduler with cancellable countdown."""

from __future__ import annotations

import asyncio
import locale
import logging
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from backend.core.process import CREATE_NO_WINDOW
from backend.power.models import (
    HostPlatform,
    PowerAction,
    PowerActionCapability,
    PowerStatusResponse,
    ScheduledPowerTask,
)

logger = logging.getLogger("sniffcast.power")

EventBroadcaster = Callable[[str, dict[str, Any]], Awaitable[None]]
CommandRunner = Callable[[list[str]], Awaitable[tuple[int, str]]]
WhichFn = Callable[[str], str | None]


def normalize_platform(raw: str | None = None) -> HostPlatform:
    value = (raw if raw is not None else sys.platform).strip().lower()
    if value.startswith("win"):
        return "windows"
    if value in ("darwin", "macos", "osx"):
        return "macos"
    if value.startswith("linux"):
        return "linux"
    return "unknown"


def detect_in_container(platform: HostPlatform) -> bool:
    flag = os.getenv("SNIFFCAST_IN_DOCKER", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return platform == "linux" and Path("/.dockerenv").exists()


def _is_power_disabled() -> bool:
    return os.getenv("SNIFFCAST_DISABLE_HOST_POWER", "").strip().lower() in ("1", "true", "yes")


def _decode_bytes(data: bytes | None) -> str:
    if not data:
        return ""
    for enc in ("utf-8", locale.getpreferredencoding(False) or "utf-8"):
        try:
            text = data.decode(enc).strip()
            if text:
                return text
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace").strip()


async def _default_command_runner(cmd: list[str]) -> tuple[int, str]:
    def _run() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            cmd,
            capture_output=True,
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )

    proc = await asyncio.to_thread(_run)
    detail = _decode_bytes(proc.stderr) or _decode_bytes(proc.stdout)
    return int(proc.returncode), detail


def resolve_power_command(
    platform: HostPlatform,
    action: PowerAction,
    which: WhichFn = shutil.which,
) -> tuple[list[str] | None, str]:
    """Return `(argv, unsupported_reason)` for the requested OS and action."""
    if platform == "windows":
        if not which("shutdown"):
            return None, "未找到系统 shutdown 命令"
        if action == "shutdown":
            return ["shutdown", "/s", "/t", "0"], ""
        return ["shutdown", "/h"], ""

    if platform == "macos":
        if action == "shutdown":
            if not which("osascript"):
                return None, "未找到 osascript，无法执行关机"
            return ["osascript", "-e", 'tell app "System Events" to shut down'], ""
        if not which("pmset"):
            return None, "未找到 pmset，无法执行睡眠"
        return ["pmset", "sleepnow"], ""

    if platform == "linux":
        if action == "shutdown":
            if which("systemctl"):
                return ["systemctl", "poweroff"], ""
            if which("shutdown"):
                return ["shutdown", "-h", "now"], ""
            return None, "未找到 systemctl 或 shutdown 命令"
        if which("systemctl"):
            return ["systemctl", "hibernate"], ""
        if which("pm-hibernate"):
            return ["pm-hibernate"], ""
        return None, "未找到 systemctl 或 pm-hibernate 命令"

    return None, "暂不支持当前操作系统"


def format_command_error(platform: HostPlatform, action: PowerAction, label: str, code: int, detail: str) -> str:
    hint = ""
    if platform == "windows" and action == "hibernate":
        hint = "（请确认已在管理员终端运行 powercfg /hibernate on 开启休眠）"
    elif platform == "linux" and action == "hibernate":
        hint = "（请确认系统已配置足够大小的 swap 并具备休眠权限）"
    elif platform == "macos" and action == "shutdown":
        hint = "（首次使用请在电脑端允许自动化控制权限）"
    suffix = f"：{detail}" if detail else ""
    return f"{label}执行失败（退出码 {code}）{hint}{suffix}"


def _action_copy(platform: HostPlatform, action: PowerAction) -> tuple[str, str]:
    if action == "shutdown":
        return "关机", "关闭运行中的程序并彻底断电"
    if platform == "macos":
        return "睡眠", "低功耗安全睡眠，保留当前窗口与进度"
    return "休眠", "将内存写入硬盘后彻底断电，保留当前窗口"


class HostPowerService:
    """Manages a single cancellable host power countdown with WebSocket state broadcasts."""

    def __init__(
        self,
        *,
        platform_name: str | None = None,
        hostname: str | None = None,
        in_container: bool | None = None,
        which: WhichFn = shutil.which,
        command_runner: CommandRunner | None = None,
        time_fn: Callable[[], float] = time.time,
        sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self._platform: HostPlatform = normalize_platform(platform_name)
        self._hostname = (hostname or socket.gethostname() or "本机网关").strip()
        self._in_container = (
            in_container if in_container is not None else detect_in_container(self._platform)
        )
        self._which = which
        self._command_runner = command_runner or _default_command_runner
        self._time = time_fn
        self._sleep = sleep_fn
        self._broadcaster: EventBroadcaster | None = None
        self._lock = asyncio.Lock()
        self._seq = 0
        self._pending: ScheduledPowerTask | None = None
        self._timer_task: asyncio.Task[None] | None = None
        self._last_error = ""

    def set_event_broadcaster(self, broadcaster: EventBroadcaster | None) -> None:
        self._broadcaster = broadcaster

    def _capabilities(self) -> list[PowerActionCapability]:
        disabled = _is_power_disabled()
        items: list[PowerActionCapability] = []
        for action in ("hibernate", "shutdown"):
            typed_action: PowerAction = action
            label, description = _action_copy(self._platform, typed_action)
            if disabled:
                items.append(
                    PowerActionCapability(
                        action=typed_action,
                        label=label,
                        description=description,
                        supported=False,
                        reason="网关已通过环境变量禁用电脑电源控制",
                    )
                )
                continue
            if self._in_container:
                items.append(
                    PowerActionCapability(
                        action=typed_action,
                        label=label,
                        description=description,
                        supported=False,
                        reason="网关运行在 Docker 容器中，无法直接控制宿主机电源",
                    )
                )
                continue
            cmd, reason = resolve_power_command(self._platform, typed_action, self._which)
            items.append(
                PowerActionCapability(
                    action=typed_action,
                    label=label,
                    description=description,
                    supported=cmd is not None,
                    reason=reason,
                )
            )
        return items

    def get_status(self) -> PowerStatusResponse:
        return PowerStatusResponse(
            platform=self._platform,
            hostname=self._hostname,
            in_container=self._in_container,
            actions=self._capabilities(),
            pending=self._pending.model_copy() if self._pending is not None else None,
            last_error=self._last_error,
        )

    async def _broadcast(self, status: PowerStatusResponse) -> None:
        broadcaster = self._broadcaster
        if broadcaster is None:
            return
        try:
            await broadcaster("power_state", status.model_dump())
        except Exception as exc:
            logger.debug("Power state WS broadcast skipped: %r", exc)

    def _cancel_timer_locked(self) -> None:
        self._seq += 1
        timer = self._timer_task
        self._timer_task = None
        self._pending = None
        if timer is not None and not timer.done():
            timer.cancel()

    async def schedule(self, action: PowerAction, delay_seconds: int) -> PowerStatusResponse:
        caps = {cap.action: cap for cap in self._capabilities()}
        cap = caps[action]
        if not cap.supported:
            raise ValueError(cap.reason or "当前环境不支持该电源操作")

        cmd, reason = resolve_power_command(self._platform, action, self._which)
        if cmd is None:
            raise ValueError(reason or "当前环境不支持该电源操作")

        async with self._lock:
            self._cancel_timer_locked()
            seq = self._seq
            now = float(self._time())
            task_info = ScheduledPowerTask(
                action=action,
                label=cap.label,
                delay_seconds=int(delay_seconds),
                scheduled_at=now,
                execute_at=now + int(delay_seconds),
            )
            self._pending = task_info
            self._last_error = ""
            self._timer_task = asyncio.create_task(
                self._run_after_delay(seq, task_info, cmd),
                name=f"sniffcast-power-{action}-{seq}",
            )
            snapshot = self.get_status()

        logger.info("Scheduled host power action=%s delay=%ss", action, delay_seconds)
        await self._broadcast(snapshot)
        return snapshot

    async def cancel(self) -> PowerStatusResponse:
        async with self._lock:
            had_pending = self._pending is not None
            self._cancel_timer_locked()
            self._last_error = ""
            snapshot = self.get_status()

        if had_pending:
            logger.info("Cancelled scheduled host power action")
        await self._broadcast(snapshot)
        return snapshot

    async def aclose(self) -> None:
        async with self._lock:
            self._cancel_timer_locked()

    async def _run_after_delay(self, seq: int, task_info: ScheduledPowerTask, cmd: list[str]) -> None:
        try:
            await self._sleep(task_info.delay_seconds)
        except asyncio.CancelledError:
            return

        async with self._lock:
            if self._seq != seq:
                return
            self._pending = None
            self._timer_task = None

        logger.info("Executing host power action=%s cmd=%s", task_info.action, cmd)
        error_msg = ""
        try:
            code, detail = await self._command_runner(cmd)
            if code != 0:
                error_msg = format_command_error(
                    self._platform,
                    task_info.action,
                    task_info.label,
                    code,
                    detail,
                )
        except Exception as exc:
            error_msg = f"{task_info.label}执行异常：{exc}"

        async with self._lock:
            if self._seq != seq:
                return
            self._last_error = error_msg
            snapshot = self.get_status()

        if error_msg:
            logger.warning("Host power action failed: %s", error_msg)
        await self._broadcast(snapshot)


host_power_service = HostPowerService()
