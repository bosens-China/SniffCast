"""Windowless background daemon entrypoint (`pythonw.exe -m backend.service.daemon`)."""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import IO, Any

import uvicorn

from backend.core.config import config_manager, configure_gateway_logging
from backend.core.process import CREATE_NO_WINDOW
from backend.service.runtime import (
    GATEWAY_DIR,
    STATIC_INDEX_FILE,
    ServiceRuntimeInfo,
    clear_stop_signal,
    enrich_windows_user_path,
    get_active_service_runtime,
    get_process_create_time,
    remove_runtime_files,
    should_stop_instance,
    write_runtime_info,
)

_DEVNULL_HANDLES: list[IO[str]] = []
_DAEMON_WORKER_ENV = "SNIFFCAST_DAEMON_WORKER"
_CREATIONFLAGS_POS_INDEX = 13  # `creationflags` index in `Popen.__init__(self, *pos_args, **kwargs)`
_CONSOLE_CREATION_FLAGS = (
    CREATE_NO_WINDOW
    | getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    | getattr(subprocess, "DETACHED_PROCESS", 0)
)
_ORIG_POPEN_INIT: Any | None = None


def ensure_windowless_streams() -> None:
    """Bind missing `stdout`/`stderr` under `pythonw.exe` to `os.devnull` so libraries never crash."""
    if sys.stdout is None:
        handle = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        _DEVNULL_HANDLES.append(handle)
        sys.stdout = handle
    if sys.stderr is None:
        handle = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        _DEVNULL_HANDLES.append(handle)
        sys.stderr = handle


def install_windowless_subprocess_guard() -> bool:
    """Default `creationflags |= CREATE_NO_WINDOW` in-place on `subprocess.Popen.__init__` on Windows.

    Patches `__init__` in-place (instead of replacing `subprocess.Popen`) so existing subclasses
    such as `asyncio.windows_utils.Popen` (Playwright driver) and `yt_dlp.utils.Popen` inherit
    the guard while preserving explicit `CREATE_NEW_CONSOLE` / `DETACHED_PROCESS` and GUI apps.
    """
    global _ORIG_POPEN_INIT
    if sys.platform != "win32" or CREATE_NO_WINDOW == 0 or _ORIG_POPEN_INIT is not None:
        return False

    orig_init: Any = subprocess.Popen.__init__
    _ORIG_POPEN_INIT = orig_init

    @functools.wraps(orig_init)
    def _windowless_popen_init(self: Any, *pos_args: Any, **kwargs: Any) -> None:
        if len(pos_args) > _CREATIONFLAGS_POS_INDEX:
            raw_flags = pos_args[_CREATIONFLAGS_POS_INDEX]
            flags = 0 if raw_flags is None else int(raw_flags)
            if (flags & _CONSOLE_CREATION_FLAGS) == 0:
                patched = list(pos_args)
                patched[_CREATIONFLAGS_POS_INDEX] = flags | CREATE_NO_WINDOW
                pos_args = tuple(patched)
        else:
            raw_flags = kwargs.get("creationflags", 0)
            flags = 0 if raw_flags is None else int(raw_flags)
            if (flags & _CONSOLE_CREATION_FLAGS) == 0:
                kwargs["creationflags"] = flags | CREATE_NO_WINDOW
        orig_init(self, *pos_args, **kwargs)

    subprocess.Popen.__init__ = _windowless_popen_init  # type: ignore[method-assign]
    return True


def uninstall_windowless_subprocess_guard() -> bool:
    """Restore original `subprocess.Popen.__init__` if patched by `install_windowless_subprocess_guard`."""
    global _ORIG_POPEN_INIT
    if _ORIG_POPEN_INIT is None:
        return False
    subprocess.Popen.__init__ = _ORIG_POPEN_INIT  # type: ignore[method-assign]
    _ORIG_POPEN_INIT = None
    return True


def resolve_worker_python_executable(
    *,
    executable: str | Path | None = None,
    gateway_dir: Path = GATEWAY_DIR,
) -> Path | None:
    """Locate sibling `python.exe` for headless worker delegation from `pythonw.exe` on Windows."""
    current = Path(sys.executable if executable is None else executable)
    candidates = (
        gateway_dir / ".venv" / "Scripts" / "python.exe",
        current.with_name("python.exe"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def maybe_delegate_to_python_worker(*, gateway_dir: Path = GATEWAY_DIR) -> int | None:
    """When launched via `pythonw.exe` on Windows, delegate the daemon to headless `python.exe`.

    Windows Defender Firewall typically allows `python.exe` (not `pythonw.exe`) across both
    Private and Public network profiles (such as when a TUN VPN classifies a virtual adapter as
    Public). Spawning `python.exe` with `CREATE_NO_WINDOW` stays 100% windowless while ensuring
    the listening socket belongs to `python.exe`.
    """
    if sys.platform != "win32":
        return None
    if os.getenv(_DAEMON_WORKER_ENV) == "1":
        return None
    if Path(sys.executable).name.lower() != "pythonw.exe":
        return None

    python_exe = resolve_worker_python_executable(executable=sys.executable, gateway_dir=gateway_dir)
    if python_exe is None:
        return None

    env = {**os.environ, _DAEMON_WORKER_ENV: "1"}
    try:
        proc = subprocess.Popen(
            [str(python_exe), "-m", "backend.service.daemon"],
            cwd=str(gateway_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        return None

    try:
        return int(proc.wait())
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        raise


async def watch_stop_signal(
    server: uvicorn.Server,
    instance_id: str,
    *,
    poll_interval: float = 0.25,
) -> None:
    """Poll the local stop flag and trigger graceful Uvicorn + FastAPI lifespan shutdown."""
    logger = logging.getLogger("sniffcast.service")
    while not server.should_exit:
        if should_stop_instance(instance_id):
            logger.info("Received graceful stop signal for background daemon (PID=%s)", os.getpid())
            server.should_exit = True
            return
        await asyncio.sleep(poll_interval)


async def run_daemon_server(*, host: str, port: int, instance_id: str) -> None:
    config = uvicorn.Config(
        "backend.main:app",
        host=host,
        port=port,
        log_config=None,
        access_log=True,
        timeout_graceful_shutdown=3,
    )
    server = uvicorn.Server(config)
    watcher = asyncio.create_task(
        watch_stop_signal(server, instance_id),
        name="sniffcast-daemon-stop-watch",
    )
    try:
        await server.serve()
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass


def main() -> int:
    ensure_windowless_streams()
    delegated_code = maybe_delegate_to_python_worker()
    if delegated_code is not None:
        return delegated_code

    os.environ["SNIFFCAST_DAEMON_MODE"] = "1"
    os.environ.pop("SNIFFCAST_DEV_MODE", None)
    install_windowless_subprocess_guard()

    gateway_str = str(GATEWAY_DIR)
    os.chdir(GATEWAY_DIR)
    if gateway_str not in sys.path:
        sys.path.insert(0, gateway_str)

    added_paths = enrich_windows_user_path()
    configure_gateway_logging()
    logger = logging.getLogger("sniffcast.service")

    existing = get_active_service_runtime()
    current_pid = os.getpid()
    if existing is not None and existing.pid != current_pid:
        logger.info(
            "SniffCast background daemon already running (PID=%s, port=%s); skipping duplicate start",
            existing.pid,
            existing.port,
        )
        return 0

    cfg = config_manager.config
    host = os.getenv("SNIFFCAST_HOST", cfg.host).strip() or "0.0.0.0"
    port = cfg.resolved_port()
    instance_id = uuid.uuid4().hex
    clear_stop_signal()

    runtime_info = ServiceRuntimeInfo(
        pid=current_pid,
        create_time=get_process_create_time(current_pid),
        instance_id=instance_id,
        host=host,
        port=port,
        started_at=time.time(),
        executable=sys.executable,
    )
    write_runtime_info(runtime_info)

    logger.info(
        "Starting SniffCast background daemon | PID=%s listen=%s:%s static_ready=%s ffmpeg=%s node=%s added_path=%d",
        current_pid,
        host,
        port,
        STATIC_INDEX_FILE.is_file(),
        shutil.which("ffmpeg") or "missing",
        shutil.which("node") or "missing",
        len(added_paths),
    )

    try:
        asyncio.run(run_daemon_server(host=host, port=port, instance_id=instance_id))
        logger.info("SniffCast background daemon stopped cleanly (PID=%s)", current_pid)
        return 0
    except Exception:
        logger.exception("SniffCast background daemon terminated with fatal error (PID=%s)", current_pid)
        return 1
    finally:
        remove_runtime_files(instance_id)


if __name__ == "__main__":
    raise SystemExit(main())
