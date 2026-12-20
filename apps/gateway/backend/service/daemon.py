"""Windowless background daemon entrypoint (`pythonw.exe -m backend.service.daemon`)."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
import time
import uuid
from typing import IO

import uvicorn

from backend.core.config import config_manager, configure_gateway_logging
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
    os.environ["SNIFFCAST_DAEMON_MODE"] = "1"
    os.environ.pop("SNIFFCAST_DEV_MODE", None)
    ensure_windowless_streams()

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
