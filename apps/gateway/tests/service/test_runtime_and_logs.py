"""Tests for runtime PID/creation-time validation, PATH enrichment, and log tail/follow."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path

from backend.service.runtime import (
    ServiceRuntimeInfo,
    clear_stop_signal,
    enrich_windows_user_path,
    follow_log_file,
    get_active_service_runtime,
    get_process_create_time,
    is_process_alive,
    read_runtime_info,
    remove_runtime_files,
    request_graceful_stop,
    should_stop_instance,
    tail_log_lines,
    write_runtime_info,
)


class RuntimeAndLogsTests(unittest.TestCase):
    def test_current_process_alive_and_pid_reuse_guard(self) -> None:
        pid = os.getpid()
        created = get_process_create_time(pid)
        self.assertTrue(is_process_alive(pid, created))
        if created > 0:
            self.assertFalse(is_process_alive(pid, created + 1))
        self.assertFalse(is_process_alive(-1, 0))

    def test_runtime_persistence_and_stale_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt_file = root / "service_runtime.json"
            stop_file = root / "service.stop"

            info = ServiceRuntimeInfo(
                pid=43210,
                create_time=987654321,
                instance_id="inst-abc",
                host="0.0.0.0",
                port=8000,
                started_at=100.0,
                executable="pythonw.exe",
            )
            write_runtime_info(info, rt_file)
            loaded = read_runtime_info(rt_file)
            self.assertEqual(loaded, info)

            active = get_active_service_runtime(
                runtime_file=rt_file,
                stop_file=stop_file,
                alive_fn=lambda pid, ct: pid == 43210 and ct == 987654321,
            )
            self.assertEqual(active, info)

            request_graceful_stop("inst-abc", stop_file=stop_file)
            self.assertTrue(should_stop_instance("inst-abc", stop_file=stop_file))
            self.assertFalse(should_stop_instance("other-inst", stop_file=stop_file))

            # Another instance ID must not remove active instance's runtime metadata
            remove_runtime_files("other-inst", runtime_file=rt_file, stop_file=stop_file)
            self.assertTrue(rt_file.is_file())

            # Dead process auto-cleans stale runtime & stop signal files
            stale = get_active_service_runtime(
                runtime_file=rt_file,
                stop_file=stop_file,
                alive_fn=lambda _pid, _ct: False,
            )
            self.assertIsNone(stale)
            self.assertFalse(rt_file.exists())
            self.assertFalse(stop_file.exists())

    def test_enrich_windows_user_path_adds_fnm_and_winget_without_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gateway_dir = root / "gateway"
            venv_scripts = gateway_dir / ".venv" / "Scripts"
            fnm_default = root / "appdata" / "fnm" / "aliases" / "default"
            winget_links = root / "localappdata" / "Microsoft" / "WinGet" / "Links"
            venv_scripts.mkdir(parents=True)
            fnm_default.mkdir(parents=True)
            winget_links.mkdir(parents=True)

            env: dict[str, str] = {
                "PATH": str(venv_scripts),
                "APPDATA": str(root / "appdata"),
                "LOCALAPPDATA": str(root / "localappdata"),
            }
            added = enrich_windows_user_path(env, gateway_dir=gateway_dir)
            self.assertEqual(len(added), 2)
            self.assertIn(str(fnm_default), env["PATH"].split(os.pathsep))
            self.assertIn(str(winget_links), env["PATH"].split(os.pathsep))

            # Second call is idempotent
            self.assertEqual(enrich_windows_user_path(env, gateway_dir=gateway_dir), [])

    def test_tail_and_follow_log_file_handles_rotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "sniffcast.log"
            log_file.write_text("line-1\nline-2\nline-3\n", encoding="utf-8")

            self.assertEqual(tail_log_lines(log_file, lines=2), ["line-2", "line-3"])

            buf = io.StringIO()
            step = 0

            def _stop_check() -> bool:
                nonlocal step
                step += 1
                if step == 1:
                    with log_file.open("a", encoding="utf-8") as fh:
                        fh.write("line-4\n")
                    return False
                if step == 2:
                    # Simulate log rotation truncating file to a smaller size
                    log_file.write_text("rotated-1\n", encoding="utf-8")
                    return False
                return True

            follow_log_file(
                log_file,
                initial_lines=2,
                out=buf,
                poll_interval=0.001,
                stop_check=_stop_check,
            )
            rendered = buf.getvalue().splitlines()
            self.assertEqual(rendered, ["line-2", "line-3", "line-4", "rotated-1"])

            clear_stop_signal(stop_file=Path(tmp) / "nonexistent.stop")


if __name__ == "__main__":
    unittest.main()
