"""Tests for ServiceManager lifecycle commands and windowless daemon stop watcher."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from backend.service.daemon import _DEVNULL_HANDLES, ensure_windowless_streams, watch_stop_signal
from backend.service.manager import ServiceManager
from backend.service.runtime import (
    ServiceRuntimeInfo,
    read_runtime_info,
    request_graceful_stop,
    write_runtime_info,
)


class _DummyServer:
    def __init__(self) -> None:
        self.should_exit = False


class ManagerAndDaemonTests(unittest.IsolatedAsyncioTestCase):
    async def test_watch_stop_signal_sets_server_should_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stop_file = Path(tmp) / "service.stop"
            server = _DummyServer()
            request_graceful_stop("inst-1", stop_file=stop_file)

            # Verify matching stop file triggers graceful exit via patched stop check
            from unittest.mock import patch

            with patch(
                "backend.service.daemon.should_stop_instance",
                side_effect=lambda inst: inst == "inst-1" and stop_file.is_file(),
            ):
                await asyncio.wait_for(watch_stop_signal(server, "inst-1", poll_interval=0.01), timeout=1.0)
            self.assertTrue(server.should_exit)

    def test_ensure_windowless_streams_populates_none_streams(self) -> None:
        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            sys.stdout = None  # type: ignore[assignment]
            sys.stderr = None  # type: ignore[assignment]
            ensure_windowless_streams()
            self.assertIsNotNone(sys.stdout)
            self.assertIsNotNone(sys.stderr)
            sys.stdout.write("safe")
            sys.stderr.write("safe")
        finally:
            sys.stdout = orig_out
            sys.stderr = orig_err
            while _DEVNULL_HANDLES:
                _DEVNULL_HANDLES.pop().close()

    def test_non_windows_guard_rejects_lifecycle_but_allows_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_file = root / "sniffcast.log"
            log_file.write_text("boot-ok\n", encoding="utf-8")
            out = io.StringIO()
            mgr = ServiceManager(
                platform_name="linux",
                gateway_dir=root,
                runtime_file=root / "rt.json",
                stop_file=root / "service.stop",
                static_index_file=root / "index.html",
                log_file=log_file,
                out=out,
            )
            self.assertEqual(mgr.install(), 1)
            self.assertIn("仅面向 Windows", out.getvalue())

            log_out = io.StringIO()
            mgr_logs = ServiceManager(
                platform_name="linux",
                gateway_dir=root,
                log_file=log_file,
                out=log_out,
            )
            self.assertEqual(mgr_logs.logs(lines=10), 0)
            self.assertIn("boot-ok", log_out.getvalue())

    def test_install_status_restart_stop_and_uninstall_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt_file = root / "service_runtime.json"
            stop_file = root / "service.stop"
            static_index = root / "static" / "index.html"
            static_index.parent.mkdir(parents=True)
            static_index.write_text("<html></html>", encoding="utf-8")
            log_file = root / "sniffcast.log"
            log_file.write_text("ready\n", encoding="utf-8")

            state: dict[str, Any] = {
                "installed": False,
                "running": False,
                "pid": 24680,
                "create_time": 111222,
                "instance_id": "inst-win-1",
            }

            def spawn_daemon() -> None:
                state["running"] = True
                write_runtime_info(
                    ServiceRuntimeInfo(
                        pid=state["pid"],
                        create_time=state["create_time"],
                        instance_id=state["instance_id"],
                        host="0.0.0.0",
                        port=8000,
                        started_at=1.0,
                        executable="pythonw.exe",
                    ),
                    rt_file,
                )

            def fake_ps(script: str, _env: dict[str, str]) -> tuple[int, str, str]:
                if "Register-ScheduledTask" in script:
                    state["installed"] = True
                    return 0, "", ""
                if "Start-ScheduledTask" in script:
                    spawn_daemon()
                    return 0, "", ""
                if "Stop-ScheduledTask" in script or "Unregister-ScheduledTask" in script:
                    if "Stop-ScheduledTask" in script:
                        state["running"] = False
                    if "Unregister-ScheduledTask" in script:
                        state["installed"] = False
                    return 0, "", ""
                if "Get-ScheduledTask" in script:
                    if not state["installed"]:
                        return 0, json.dumps({"installed": False, "state": "NotInstalled", "enabled": False}), ""
                    return (
                        0,
                        json.dumps(
                            {
                                "installed": True,
                                "state": "Running" if state["running"] else "Ready",
                                "enabled": True,
                                "last_run_result": 0,
                            }
                        ),
                        "",
                    )
                return 0, "", ""

            def fake_alive(pid: int, ct: int) -> bool:
                if stop_file.is_file():
                    state["running"] = False
                return bool(state["running"] and pid == state["pid"] and ct == state["create_time"])

            def fake_health(port: int) -> dict[str, Any] | None:
                if not state["running"]:
                    return None
                return {"ok": True, "base_url": f"http://192.168.1.20:{port}"}

            out = io.StringIO()
            mgr = ServiceManager(
                platform_name="windows",
                gateway_dir=root,
                runtime_file=rt_file,
                stop_file=stop_file,
                static_index_file=static_index,
                log_file=log_file,
                ps_runner=fake_ps,
                alive_fn=fake_alive,
                port_open_fn=lambda _p: bool(state["running"]),
                health_probe_fn=fake_health,
                sleep_fn=lambda _s: None,
                out=out,
            )

            self.assertEqual(mgr.install(), 0)
            self.assertTrue(state["installed"])
            self.assertTrue(state["running"])
            self.assertIsNotNone(read_runtime_info(rt_file))

            self.assertEqual(mgr.status(), 0)
            self.assertIn("http://192.168.1.20:8000/", out.getvalue())

            state["pid"] = 24681
            state["instance_id"] = "inst-win-2"
            self.assertEqual(mgr.restart(), 0)
            self.assertTrue(state["running"])

            self.assertEqual(mgr.stop(), 0)
            self.assertFalse(state["running"])
            self.assertTrue(state["installed"])

            self.assertEqual(mgr.uninstall(), 0)
            self.assertFalse(state["installed"])

    def test_unmanaged_port_conflict_blocks_start_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = io.StringIO()
            mgr = ServiceManager(
                platform_name="windows",
                gateway_dir=root,
                runtime_file=root / "rt.json",
                stop_file=root / "service.stop",
                static_index_file=root / "index.html",
                log_file=root / "sniffcast.log",
                ps_runner=lambda _s, _e: (
                    0,
                    json.dumps({"installed": False, "state": "NotInstalled", "enabled": False}),
                    "",
                ),
                alive_fn=lambda _p, _c: False,
                port_open_fn=lambda _p: True,
                health_probe_fn=lambda _p: None,
                sleep_fn=lambda _s: None,
                out=out,
            )
            self.assertEqual(mgr.start(), 1)
            self.assertIn("已被其他前台进程占用", out.getvalue())

    def test_stop_timeout_kills_process_tree_before_stopping_scheduled_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt_file = root / "rt.json"
            stop_file = root / "service.stop"
            write_runtime_info(
                ServiceRuntimeInfo(
                    pid=9988,
                    create_time=5566,
                    instance_id="hung-inst",
                    host="0.0.0.0",
                    port=8123,
                    started_at=1.0,
                    executable="pythonw.exe",
                ),
                rt_file,
            )

            events: list[str] = []
            alive = True

            def fake_killer(pid: int) -> None:
                nonlocal alive
                events.append(f"force_kill:{pid}")
                alive = False

            def fake_ps(script: str, _env: dict[str, str]) -> tuple[int, str, str]:
                if "Stop-ScheduledTask" in script:
                    events.append("stop_task")
                    return 0, "", ""
                return (
                    0,
                    json.dumps({"installed": True, "state": "Running", "enabled": True}),
                    "",
                )

            mgr = ServiceManager(
                platform_name="windows",
                gateway_dir=root,
                runtime_file=rt_file,
                stop_file=stop_file,
                static_index_file=root / "index.html",
                log_file=root / "sniffcast.log",
                ps_runner=fake_ps,
                alive_fn=lambda pid, ct: alive and pid == 9988 and ct == 5566,
                port_open_fn=lambda _p: alive,
                health_probe_fn=lambda p: {"ok": True} if p == 8123 else None,
                force_killer=fake_killer,
                sleep_fn=lambda _s: None,
                stop_timeout_sec=0.0,
                out=io.StringIO(),
            )
            from backend.core.config import resolve_env_port
            from unittest.mock import patch

            with patch.dict("os.environ", {"SNIFFCAST_PORT": "invalid"}):
                self.assertEqual(resolve_env_port(8000), 8000)
                self.assertEqual(mgr.status(), 0)

            self.assertEqual(mgr.stop(), 0)
            self.assertEqual(events, ["force_kill:9988", "stop_task"])


if __name__ == "__main__":
    unittest.main()
