"""High-level controller for Windows background service lifecycle and log inspection."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from backend.core.config import LOG_FILE, config_manager
from backend.core.process import CREATE_NO_WINDOW
from backend.power.service import normalize_platform
from backend.service.runtime import (
    GATEWAY_DIR,
    RUNTIME_FILE,
    STATIC_INDEX_FILE,
    STOP_SIGNAL_FILE,
    ServiceRuntimeInfo,
    clear_stop_signal,
    follow_log_file,
    get_active_service_runtime,
    is_process_alive,
    is_tcp_port_open,
    probe_local_health,
    remove_runtime_files,
    request_graceful_stop,
    tail_log_lines,
)
from backend.service.scheduler import (
    DAEMON_MODULE_ARGS,
    TASK_NAME,
    PowerShellRunner,
    TaskScheduleStatus,
    _default_powershell_runner,
    install_scheduled_task,
    query_scheduled_task,
    resolve_pythonw_executable,
    start_scheduled_task,
    stop_scheduled_task,
    uninstall_scheduled_task,
)

DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _default_detached_spawner(pythonw_exe: Path, gateway_dir: Path) -> None:
    flags = CREATE_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [str(pythonw_exe), *DAEMON_MODULE_ARGS.split()],
        cwd=str(gateway_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def _default_force_killer(pid: int) -> None:
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        capture_output=True,
        timeout=8,
        creationflags=CREATE_NO_WINDOW,
        check=False,
    )


class ServiceManager:
    """User-facing lifecycle manager for the Windows background gateway service."""

    def __init__(
        self,
        *,
        platform_name: str | None = None,
        gateway_dir: Path = GATEWAY_DIR,
        runtime_file: Path = RUNTIME_FILE,
        stop_file: Path = STOP_SIGNAL_FILE,
        static_index_file: Path = STATIC_INDEX_FILE,
        log_file: Path = LOG_FILE,
        task_name: str = TASK_NAME,
        ps_runner: PowerShellRunner = _default_powershell_runner,
        alive_fn: Callable[[int, int], bool] = is_process_alive,
        port_open_fn: Callable[[int], bool] = is_tcp_port_open,
        health_probe_fn: Callable[[int], dict[str, Any] | None] = probe_local_health,
        detached_spawner: Callable[[Path, Path], None] = _default_detached_spawner,
        force_killer: Callable[[int], None] = _default_force_killer,
        sleep_fn: Callable[[float], None] = time.sleep,
        out: TextIO | None = None,
        startup_timeout_sec: float = 30.0,
        stop_timeout_sec: float = 12.0,
    ) -> None:
        self._platform = normalize_platform(platform_name)
        self._gateway_dir = gateway_dir
        self._runtime_file = runtime_file
        self._stop_file = stop_file
        self._static_index_file = static_index_file
        self._log_file = log_file
        self._task_name = task_name
        self._ps_runner = ps_runner
        self._alive_fn = alive_fn
        self._port_open_fn = port_open_fn
        self._health_probe_fn = health_probe_fn
        self._detached_spawner = detached_spawner
        self._force_killer = force_killer
        self._sleep = sleep_fn
        self._out = sys.stdout if out is None else out
        self._startup_timeout = startup_timeout_sec
        self._stop_timeout = stop_timeout_sec

    def _println(self, text: str = "") -> None:
        self._out.write(f"{text}\n")
        self._out.flush()

    def _configured_port(self) -> int:
        return config_manager.config.resolved_port()

    def _require_windows(self) -> bool:
        if self._platform == "windows":
            return True
        self._println(
            "当前后台常驻与开机自启命令（service:*）仅面向 Windows 实现；"
            "其他系统请使用 `pnpm run start` 前台启动，或使用系统自带的 launchd / systemd --user。"
        )
        return False

    def _active_runtime(self) -> ServiceRuntimeInfo | None:
        return get_active_service_runtime(
            runtime_file=self._runtime_file,
            stop_file=self._stop_file,
            alive_fn=self._alive_fn,
        )

    def _task_status(self) -> TaskScheduleStatus:
        return query_scheduled_task(self._task_name, runner=self._ps_runner)

    def _check_unmanaged_port_conflict(self, port: int) -> bool:
        if self._active_runtime() is not None:
            return False
        if not self._port_open_fn(port):
            return False
        self._println(
            f"端口 {port} 当前已被其他前台进程占用（如正在运行的 `pnpm run start` 或 `pnpm run dev`）。\n"
            "请先关闭该前台终端释放端口，再执行后台服务启动命令。"
        )
        return True

    def _wait_until_ready(self, fallback_port: int) -> tuple[ServiceRuntimeInfo | None, dict[str, Any] | None]:
        deadline = time.monotonic() + self._startup_timeout
        while time.monotonic() < deadline:
            rt = self._active_runtime()
            probe_port = rt.port if rt is not None else fallback_port
            health = self._health_probe_fn(probe_port)
            if rt is not None and health is not None:
                return rt, health
            self._sleep(0.25)
        rt = self._active_runtime()
        probe_port = rt.port if rt is not None else fallback_port
        return rt, self._health_probe_fn(probe_port)

    def _print_summary(
        self,
        title: str,
        *,
        runtime: ServiceRuntimeInfo | None,
        task: TaskScheduleStatus,
        health: dict[str, Any] | None,
        port: int,
    ) -> None:
        lan_url = (
            str(health.get("base_url"))
            if isinstance(health, dict) and health.get("base_url")
            else f"http://{config_manager.config.resolved_lan_ip()}:{port}"
        )
        self._println(title)
        if runtime is not None:
            health_note = "健康检查通过" if health is not None else "启动初始化中"
            self._println(f"  运行状态: 运行中（PID {runtime.pid}，端口 {runtime.port}，{health_note}）")
        elif self._port_open_fn(port):
            self._println(f"  运行状态: 后台服务未运行（但端口 {port} 正被其他前台进程占用）")
        else:
            self._println("  运行状态: 未运行")

        if task.installed and task.enabled:
            self._println(f"  开机自启: 已启用（Windows 计划任务 {self._task_name}，状态 {task.state}）")
        elif task.installed:
            self._println(f"  开机自启: 已注册但被禁用（Windows 计划任务 {self._task_name}）")
        else:
            self._println("  开机自启: 未启用（执行 `pnpm run service:install` 可开启重启自动恢复）")

        static_ready = self._static_index_file.is_file()
        static_note = "已就绪" if static_ready else "尚未构建（请运行 `pnpm run build:remote`）"
        self._println(f"  网页遥控: {lan_url}/ （本机 http://127.0.0.1:{port}/，H5 静态资源：{static_note}）")
        self._println(f"  日志文件: {self._log_file}")

    def _print_recent_failure_logs(self) -> None:
        recent = tail_log_lines(self._log_file, lines=20)
        if not recent:
            return
        self._println("\n最近日志输出：")
        for line in recent:
            self._println(f"  {line}")

    def status(self) -> int:
        if not self._require_windows():
            return 1
        runtime = self._active_runtime()
        port = runtime.port if runtime is not None else self._configured_port()
        task = self._task_status()
        health = self._health_probe_fn(port) if runtime is not None else None
        self._print_summary("SniffCast 后台服务状态", runtime=runtime, task=task, health=health, port=port)
        return 0

    def install(self) -> int:
        if not self._require_windows():
            return 1
        port = self._configured_port()
        if self._check_unmanaged_port_conflict(port):
            return 1
        if self._active_runtime() is not None:
            self.stop(quiet=True)

        pythonw = resolve_pythonw_executable(self._gateway_dir)
        task = install_scheduled_task(
            gateway_dir=self._gateway_dir,
            pythonw_path=pythonw,
            task_name=self._task_name,
            runner=self._ps_runner,
        )
        clear_stop_signal(stop_file=self._stop_file)
        if task.state.lower() == "running":
            stop_scheduled_task(self._task_name, runner=self._ps_runner)
        start_scheduled_task(self._task_name, runner=self._ps_runner)
        runtime, health = self._wait_until_ready(port)
        task = self._task_status()
        if runtime is None or health is None:
            self._println("已注册开机自启计划任务，但后台网关未在预期时间内通过健康检查。")
            self._print_recent_failure_logs()
            return 1
        self._print_summary(
            "SniffCast 后台服务已安装并启动（重启电脑登录桌面后将自动恢复运行）",
            runtime=runtime,
            task=task,
            health=health,
            port=runtime.port,
        )
        return 0

    def start(self) -> int:
        if not self._require_windows():
            return 1
        port = self._configured_port()
        existing = self._active_runtime()
        task = self._task_status()
        if existing is not None:
            health = self._health_probe_fn(existing.port)
            self._print_summary(
                "SniffCast 后台服务已在运行中",
                runtime=existing,
                task=task,
                health=health,
                port=existing.port,
            )
            return 0
        if self._check_unmanaged_port_conflict(port):
            return 1

        clear_stop_signal(stop_file=self._stop_file)
        if task.installed and task.enabled:
            if task.state.lower() == "running":
                stop_scheduled_task(self._task_name, runner=self._ps_runner)
            start_scheduled_task(self._task_name, runner=self._ps_runner)
        else:
            pythonw = resolve_pythonw_executable(self._gateway_dir)
            self._detached_spawner(pythonw, self._gateway_dir)

        runtime, health = self._wait_until_ready(port)
        task = self._task_status()
        if runtime is None or health is None:
            self._println("SniffCast 后台服务启动超时或失败。")
            self._print_recent_failure_logs()
            return 1
        self._print_summary("SniffCast 后台服务已启动", runtime=runtime, task=task, health=health, port=runtime.port)
        return 0

    def stop(self, *, quiet: bool = False) -> int:
        if not self._require_windows():
            return 1
        runtime = self._active_runtime()
        task = self._task_status()
        if runtime is None:
            if task.installed and task.state.lower() == "running":
                stop_scheduled_task(self._task_name, runner=self._ps_runner)
            remove_runtime_files(runtime_file=self._runtime_file, stop_file=self._stop_file)
            if not quiet:
                self._println("SniffCast 后台服务当前未运行。")
            return 0

        request_graceful_stop(runtime.instance_id, stop_file=self._stop_file)
        deadline = time.monotonic() + self._stop_timeout
        while time.monotonic() < deadline:
            if not self._alive_fn(runtime.pid, runtime.create_time):
                break
            self._sleep(0.2)

        if self._alive_fn(runtime.pid, runtime.create_time):
            self._force_killer(runtime.pid)
            if task.installed:
                stop_scheduled_task(self._task_name, runner=self._ps_runner)
            for _ in range(5):
                if not self._alive_fn(runtime.pid, runtime.create_time):
                    break
                self._sleep(0.2)

        remove_runtime_files(runtime.instance_id, runtime_file=self._runtime_file, stop_file=self._stop_file)
        if not quiet:
            autostart_tip = "（开机自启仍保留，下次重启或运行 `pnpm run service:start` 即可恢复）" if task.installed else ""
            self._println(f"SniffCast 后台服务已停止（原 PID {runtime.pid}）{autostart_tip}。")
        return 0

    def restart(self) -> int:
        if not self._require_windows():
            return 1
        self.stop(quiet=True)
        return self.start()

    def uninstall(self) -> int:
        if not self._require_windows():
            return 1
        self.stop(quiet=True)
        removed = uninstall_scheduled_task(self._task_name, runner=self._ps_runner)
        if removed:
            self._println(f"已停止后台服务并移除 Windows 开机自启计划任务（{self._task_name}）。")
        else:
            self._println("后台服务已停止（当前未注册开机自启计划任务）。")
        return 0

    def logs(self, *, lines: int = 100, follow: bool = False) -> int:
        self._println(f"日志文件: {self._log_file}")
        if not self._log_file.is_file():
            self._println("暂无日志文件（网关首次启动后将自动生成）。")
            return 0
        if follow:
            self._println("正在实时追踪日志（按 Ctrl+C 退出，不影响后台服务运行）...\n")
            try:
                follow_log_file(self._log_file, initial_lines=lines, out=self._out)
            except KeyboardInterrupt:
                self._println("\n已退出日志追踪。")
            return 0

        recent = tail_log_lines(self._log_file, lines=lines)
        if not recent:
            self._println("日志文件当前为空。")
            return 0
        for line in recent:
            self._println(line)
        self._println("\n提示：如需实时滚动查看日志，请运行 `pnpm run service:logs:follow`。")
        return 0
