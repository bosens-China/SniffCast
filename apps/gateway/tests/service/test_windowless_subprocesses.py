"""Tests ensuring Windows subprocess calls avoid flashing console windows."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from backend.api import test_media
from backend.core import config as core_config
from backend.core.process import CREATE_NO_WINDOW, _POPEN_TYPE
from backend.service import daemon


class WindowlessSubprocessTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self) -> None:
        daemon.uninstall_windowless_subprocess_guard()

    def test_list_ipv4_candidates_passes_create_no_window(self) -> None:
        captured: dict[str, Any] = {}

        def fake_run(cmd: list[str], **kwargs: Any) -> MagicMock:
            captured["cmd"] = cmd
            captured.update(kwargs)
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = json.dumps({"InterfaceAlias": "WLAN", "IPAddress": "192.168.1.50"})
            return proc

        with (
            patch("backend.core.config.platform.system", return_value="Windows"),
            patch("backend.core.config.subprocess.run", side_effect=fake_run),
        ):
            candidates = core_config.list_ipv4_candidates()

        self.assertEqual(captured.get("creationflags"), CREATE_NO_WINDOW)
        self.assertEqual(candidates[0]["ip"], "192.168.1.50")

    async def test_ensure_test_media_passes_create_no_window(self) -> None:
        captured_flags: list[Any] = []

        async def fake_exec(*_args: Any, **kwargs: Any) -> MagicMock:
            captured_flags.append(kwargs.get("creationflags"))
            proc = MagicMock()
            proc.returncode = 0
            proc.communicate = AsyncMock(return_value=(b"", b""))
            return proc

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch.object(test_media, "TEST_MP4", root / "test.mp4"),
                patch.object(test_media, "TEST_SRT", root / "test.srt"),
                patch.object(test_media, "TEST_MKV", root / "test.mkv"),
                patch("backend.api.test_media.shutil.which", return_value="ffmpeg"),
                patch("backend.api.test_media.asyncio.create_subprocess_exec", side_effect=fake_exec),
            ):
                await test_media.ensure_test_media(mode="mkv_softsub")

        self.assertEqual(captured_flags, [CREATE_NO_WINDOW, CREATE_NO_WINDOW])

    @unittest.skipUnless(sys.platform == "win32", "Windows-only Popen creationflags guard")
    def test_daemon_popen_guard_patches_in_place_and_covers_subclasses(self) -> None:
        recorded: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

        def fake_orig_init(_self: Any, *pos_args: Any, **kwargs: Any) -> None:
            recorded.append((pos_args, dict(kwargs)))

        class _PreExistingSubclass(subprocess.Popen[bytes]):
            def __init__(self, args: list[str], **kwargs: Any) -> None:
                super().__init__(args, **kwargs)

        with patch.object(subprocess.Popen, "__init__", fake_orig_init):
            self.assertTrue(daemon.install_windowless_subprocess_guard())
            # Idempotent second install does not double-wrap
            self.assertFalse(daemon.install_windowless_subprocess_guard())
            # Class identity remains intact for isinstance checks
            self.assertIs(subprocess.Popen, _POPEN_TYPE)

            # Default call gets CREATE_NO_WINDOW without touching startupinfo
            subprocess.Popen(["node", "-v"])
            self.assertEqual(recorded[-1][1].get("creationflags"), CREATE_NO_WINDOW)
            self.assertNotIn("startupinfo", recorded[-1][1])

            # Explicit creationflags=0 also gets CREATE_NO_WINDOW
            subprocess.Popen(["node", "-v"], creationflags=0)
            self.assertEqual(recorded[-1][1].get("creationflags"), CREATE_NO_WINDOW)

            # Extra non-console flag is preserved and OR'd with CREATE_NO_WINDOW
            group_flag = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
            subprocess.Popen(["node", "-v"], creationflags=group_flag)
            self.assertEqual(recorded[-1][1].get("creationflags"), group_flag | CREATE_NO_WINDOW)

            # Explicit CREATE_NEW_CONSOLE / DETACHED_PROCESS are respected untouched
            new_console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)
            detached = getattr(subprocess, "DETACHED_PROCESS", 0x8)
            subprocess.Popen(["cmd"], creationflags=new_console)
            self.assertEqual(recorded[-1][1].get("creationflags"), new_console)
            subprocess.Popen(["cmd"], creationflags=detached)
            self.assertEqual(recorded[-1][1].get("creationflags"), detached)

            # Positional creationflags (index 13 after self) is updated in-place
            pos_args = (
                ["node", "-v"],  # 0: args
                -1,  # 1: bufsize
                None,  # 2: executable
                None,  # 3: stdin
                None,  # 4: stdout
                None,  # 5: stderr
                None,  # 6: preexec_fn
                True,  # 7: close_fds
                False,  # 8: shell
                None,  # 9: cwd
                None,  # 10: env
                None,  # 11: universal_newlines
                None,  # 12: startupinfo
                0,  # 13: creationflags
            )
            subprocess.Popen(*pos_args)  # type: ignore[arg-type]
            self.assertEqual(recorded[-1][0][13], CREATE_NO_WINDOW)

            # Pre-existing subclass (like asyncio.windows_utils.Popen / yt_dlp.utils.Popen)
            _PreExistingSubclass(["node", "run-driver"])
            self.assertEqual(recorded[-1][1].get("creationflags"), CREATE_NO_WINDOW)

            self.assertTrue(daemon.uninstall_windowless_subprocess_guard())
            self.assertFalse(daemon.uninstall_windowless_subprocess_guard())

    def test_daemon_popen_guard_noop_off_windows(self) -> None:
        with patch("backend.service.daemon.sys.platform", "linux"):
            self.assertFalse(daemon.install_windowless_subprocess_guard())

    def test_resolve_worker_python_prefers_venv_then_sibling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fallback_dir = root / "sys_py"
            fallback_dir.mkdir()
            sys_pythonw = fallback_dir / "pythonw.exe"
            sys_python = fallback_dir / "python.exe"
            sys_pythonw.write_bytes(b"")
            sys_python.write_bytes(b"")

            # Falls back to sibling python.exe when .venv is absent
            self.assertEqual(
                daemon.resolve_worker_python_executable(executable=sys_pythonw, gateway_dir=root),
                sys_python,
            )

            # Prefers gateway .venv/Scripts/python.exe when present
            venv_scripts = root / ".venv" / "Scripts"
            venv_scripts.mkdir(parents=True)
            venv_python = venv_scripts / "python.exe"
            venv_python.write_bytes(b"")
            self.assertEqual(
                daemon.resolve_worker_python_executable(executable=sys_pythonw, gateway_dir=root),
                venv_python,
            )

            # Returns None when neither exists
            empty_dir = root / "empty"
            empty_dir.mkdir()
            self.assertIsNone(
                daemon.resolve_worker_python_executable(
                    executable=empty_dir / "pythonw.exe",
                    gateway_dir=empty_dir,
                )
            )

    def test_maybe_delegate_to_python_worker_spawns_windowless_child(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / ".venv" / "Scripts"
            scripts.mkdir(parents=True)
            pythonw = scripts / "pythonw.exe"
            python_exe = scripts / "python.exe"
            pythonw.write_bytes(b"")
            python_exe.write_bytes(b"")

            captured: dict[str, Any] = {}
            fake_proc = MagicMock()
            fake_proc.wait.return_value = 0

            def fake_popen(cmd: list[str], **kwargs: Any) -> MagicMock:
                captured["cmd"] = cmd
                captured.update(kwargs)
                return fake_proc

            clean_env = {k: v for k, v in os.environ.items() if k != "SNIFFCAST_DAEMON_WORKER"}
            with (
                patch("backend.service.daemon.sys.platform", "win32"),
                patch("backend.service.daemon.sys.executable", str(pythonw)),
                patch.dict(os.environ, clean_env, clear=True),
                patch("backend.service.daemon.subprocess.Popen", side_effect=fake_popen),
            ):
                rc = daemon.maybe_delegate_to_python_worker(gateway_dir=root)

            self.assertEqual(rc, 0)
            self.assertEqual(captured["cmd"], [str(python_exe), "-m", "backend.service.daemon"])
            self.assertEqual(captured["cwd"], str(root))
            self.assertEqual(captured["env"].get("SNIFFCAST_DAEMON_WORKER"), "1")
            self.assertEqual(captured["stdin"], subprocess.DEVNULL)
            self.assertEqual(captured["stdout"], subprocess.DEVNULL)
            self.assertEqual(captured["stderr"], subprocess.DEVNULL)
            self.assertEqual(captured["creationflags"], CREATE_NO_WINDOW)
            fake_proc.wait.assert_called_once_with()

    def test_maybe_delegate_skips_when_already_worker_or_non_pythonw_or_non_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / ".venv" / "Scripts"
            scripts.mkdir(parents=True)
            pythonw = scripts / "pythonw.exe"
            python_exe = scripts / "python.exe"
            pythonw.write_bytes(b"")
            python_exe.write_bytes(b"")

            with patch("backend.service.daemon.subprocess.Popen") as popen_mock:
                # Worker env already set
                with (
                    patch("backend.service.daemon.sys.platform", "win32"),
                    patch("backend.service.daemon.sys.executable", str(pythonw)),
                    patch.dict(os.environ, {"SNIFFCAST_DAEMON_WORKER": "1"}),
                ):
                    self.assertIsNone(daemon.maybe_delegate_to_python_worker(gateway_dir=root))

                # Already running under python.exe
                clean_env = {k: v for k, v in os.environ.items() if k != "SNIFFCAST_DAEMON_WORKER"}
                with (
                    patch("backend.service.daemon.sys.platform", "win32"),
                    patch("backend.service.daemon.sys.executable", str(python_exe)),
                    patch.dict(os.environ, clean_env, clear=True),
                ):
                    self.assertIsNone(daemon.maybe_delegate_to_python_worker(gateway_dir=root))

                # Off Windows
                with (
                    patch("backend.service.daemon.sys.platform", "linux"),
                    patch("backend.service.daemon.sys.executable", str(pythonw)),
                    patch.dict(os.environ, clean_env, clear=True),
                ):
                    self.assertIsNone(daemon.maybe_delegate_to_python_worker(gateway_dir=root))

                popen_mock.assert_not_called()

    def test_maybe_delegate_terminates_child_on_interrupt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / ".venv" / "Scripts"
            scripts.mkdir(parents=True)
            pythonw = scripts / "pythonw.exe"
            (scripts / "python.exe").write_bytes(b"")
            pythonw.write_bytes(b"")

            fake_proc = MagicMock()
            fake_proc.poll.return_value = None
            fake_proc.wait.side_effect = [KeyboardInterrupt(), 0]

            clean_env = {k: v for k, v in os.environ.items() if k != "SNIFFCAST_DAEMON_WORKER"}
            with (
                patch("backend.service.daemon.sys.platform", "win32"),
                patch("backend.service.daemon.sys.executable", str(pythonw)),
                patch.dict(os.environ, clean_env, clear=True),
                patch("backend.service.daemon.subprocess.Popen", return_value=fake_proc),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    daemon.maybe_delegate_to_python_worker(gateway_dir=root)

            fake_proc.terminate.assert_called_once_with()

    def test_main_returns_delegated_exit_code_without_starting_server(self) -> None:
        with (
            patch("backend.service.daemon.maybe_delegate_to_python_worker", return_value=0) as delegate_mock,
            patch("backend.service.daemon.run_daemon_server") as server_mock,
            patch("backend.service.daemon.write_runtime_info") as runtime_mock,
        ):
            self.assertEqual(daemon.main(), 0)
            delegate_mock.assert_called_once_with()
            server_mock.assert_not_called()
            runtime_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
