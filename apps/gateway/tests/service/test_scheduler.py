"""Tests for Windows Task Scheduler wrapper and pythonw path resolution."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from backend.service.scheduler import (
    DAEMON_MODULE_ARGS,
    TASK_NAME,
    install_scheduled_task,
    query_scheduled_task,
    resolve_pythonw_executable,
    start_scheduled_task,
    stop_scheduled_task,
    uninstall_scheduled_task,
)


class SchedulerTests(unittest.TestCase):
    def test_resolve_pythonw_prefers_venv_pythonw(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gateway_dir = Path(tmp)
            scripts_dir = gateway_dir / ".venv" / "Scripts"
            scripts_dir.mkdir(parents=True)
            pythonw = scripts_dir / "pythonw.exe"
            pythonw.write_bytes(b"")

            self.assertEqual(resolve_pythonw_executable(gateway_dir), pythonw)

    def test_install_query_start_stop_and_uninstall_task(self) -> None:
        calls: list[tuple[str, dict[str, str]]] = []
        installed = False

        def fake_runner(script: str, env: dict[str, str]) -> tuple[int, str, str]:
            nonlocal installed
            calls.append((script, dict(env)))
            if "Register-ScheduledTask" in script:
                installed = True
                return 0, "", ""
            if "Unregister-ScheduledTask" in script:
                installed = False
                return 0, "", ""
            if "Get-ScheduledTask" in script:
                if not installed:
                    return 0, json.dumps({"installed": False, "state": "NotInstalled", "enabled": False}), ""
                return (
                    0,
                    json.dumps(
                        {
                            "installed": True,
                            "state": "Ready",
                            "enabled": True,
                            "last_run_result": 0,
                            "execute": "E:\\SniffCast\\apps\\gateway\\.venv\\Scripts\\pythonw.exe",
                            "arguments": DAEMON_MODULE_ARGS,
                            "working_directory": "E:\\SniffCast\\apps\\gateway",
                        }
                    ),
                    "",
                )
            return 0, "", ""

        initial = query_scheduled_task(runner=fake_runner)
        self.assertFalse(initial.installed)

        with tempfile.TemporaryDirectory() as tmp:
            gw = Path(tmp) / "dir with space"
            gw.mkdir(parents=True)
            exe = gw / "pythonw.exe"
            exe.write_bytes(b"")
            status = install_scheduled_task(gateway_dir=gw, pythonw_path=exe, runner=fake_runner)

        self.assertTrue(status.installed)
        self.assertEqual(status.state, "Ready")
        self.assertTrue(status.enabled)
        reg_script, reg_env = calls[1]
        self.assertIn("$settings.Priority = 4", reg_script)
        self.assertEqual(reg_env["SNIFFCAST_TASK_NAME"], TASK_NAME)
        self.assertEqual(reg_env["SNIFFCAST_TASK_ARGS"], DAEMON_MODULE_ARGS)
        self.assertTrue(reg_env["SNIFFCAST_TASK_EXEC"].startswith('"'))
        self.assertTrue(reg_env["SNIFFCAST_TASK_EXEC"].endswith('"'))

        start_scheduled_task(runner=fake_runner)
        stop_scheduled_task(runner=fake_runner)
        self.assertTrue(uninstall_scheduled_task(runner=fake_runner))
        self.assertFalse(uninstall_scheduled_task(runner=fake_runner))


if __name__ == "__main__":
    unittest.main()
