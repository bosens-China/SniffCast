"""Unit tests for cross-platform TorrServer on-demand installer and API endpoints."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.magnet.engine import MagnetEngine, get_magnet_engine
from backend.magnet.installer import (
    TorrServerInstaller,
    resolve_torrserver_platform,
    validate_executable_magic,
)
from backend.magnet.metadata.uri import default_torrserver_bin
from backend.main import app


class TorrServerPlatformTests(unittest.TestCase):
    def test_platform_resolution_for_major_os_and_arch(self) -> None:
        mac_arm = resolve_torrserver_platform("Darwin", "arm64")
        self.assertTrue(mac_arm.supported)
        self.assertEqual(mac_arm.asset_name, "TorrServer-darwin-arm64")
        self.assertEqual(mac_arm.binary_name, "TorrServer")

        mac_x64 = resolve_torrserver_platform("Darwin", "x86_64")
        self.assertTrue(mac_x64.supported)
        self.assertEqual(mac_x64.asset_name, "TorrServer-darwin-amd64")

        win_x64 = resolve_torrserver_platform("Windows", "AMD64")
        self.assertTrue(win_x64.supported)
        self.assertEqual(win_x64.asset_name, "TorrServer-windows-amd64.exe")
        self.assertEqual(win_x64.binary_name, "TorrServer.exe")

        lin_arm = resolve_torrserver_platform("Linux", "aarch64")
        self.assertTrue(lin_arm.supported)
        self.assertEqual(lin_arm.asset_name, "TorrServer-linux-arm64")

        weird = resolve_torrserver_platform("Solaris", "sparc")
        self.assertFalse(weird.supported)

        self.assertEqual(default_torrserver_bin("Windows").name, "TorrServer.exe")
        self.assertEqual(default_torrserver_bin("Darwin").name, "TorrServer")
        self.assertEqual(default_torrserver_bin("Linux").name, "TorrServer")

    def test_executable_magic_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bin"
            p.write_bytes(b"\xcf\xfa\xed\xfe" + b"\x00" * 16)
            mac_target = resolve_torrserver_platform("Darwin", "arm64")
            win_target = resolve_torrserver_platform("Windows", "AMD64")
            self.assertTrue(validate_executable_magic(p, mac_target.expected_magics))
            self.assertFalse(validate_executable_magic(p, win_target.expected_magics))


class TorrServerInstallerFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_not_installed_then_installs_and_starts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_path = Path(tmp) / "TorrServer"
            engine = MagnetEngine(torrserver_bin=bin_path, data_dir=Path(tmp) / "data")
            alive_state = {"alive": False}

            async def _fake_alive() -> bool:
                return alive_state["alive"]

            async def _fake_start() -> None:
                alive_state["alive"] = True

            engine._is_torrserver_alive = _fake_alive  # type: ignore[method-assign]
            engine.start = _fake_start  # type: ignore[method-assign]

            target = resolve_torrserver_platform("Darwin", "arm64")
            installer = TorrServerInstaller(target=target)
            events: list[tuple[str, dict]] = []

            async def _capture(evt: str, data: dict) -> None:
                events.append((evt, data))

            installer.set_event_broadcaster(_capture)

            st0 = await installer.get_status(engine)
            self.assertEqual(st0["status"], "not_installed")
            self.assertFalse(st0["installed"])

            async def _fake_download(dest: Path, *, target=None, proxy_url=None, on_progress=None) -> tuple[int, str]:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"\xcf\xfa\xed\xfe" + b"\x01" * 64)
                if on_progress is not None:
                    await on_progress("正在下载", "MatriX.152", 68, 68)
                return 68, "MatriX.152"

            with patch("backend.magnet.installer.download_torrserver_binary", side_effect=_fake_download):
                snap = await installer.start_install(engine)
                self.assertEqual(snap["status"], "installing")
                assert installer._task is not None
                await asyncio.wait_for(installer._task, timeout=5.0)

            st1 = await installer.get_status(engine)
            self.assertEqual(st1["status"], "ready")
            self.assertTrue(st1["installed"])
            self.assertTrue(st1["running"])
            self.assertTrue(bin_path.exists())
            self.assertTrue(any(e == "torrserver_install" and d["status"] == "ready" for e, d in events))

    async def test_startup_failure_stays_error_and_retry_recovers_without_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_path = Path(tmp) / "TorrServer"
            bin_path.write_bytes(b"\xcf\xfa\xed\xfe" + b"\x01" * 64)
            engine = MagnetEngine(torrserver_bin=bin_path, data_dir=Path(tmp) / "data")
            state = {"alive": False, "should_fail": True}

            async def _fake_alive() -> bool:
                return state["alive"]

            async def _fake_start() -> None:
                if state["should_fail"]:
                    raise RuntimeError("port 8090 busy")
                state["alive"] = True

            engine._is_torrserver_alive = _fake_alive  # type: ignore[method-assign]
            engine.start = _fake_start  # type: ignore[method-assign]

            installer = TorrServerInstaller(target=resolve_torrserver_platform("Darwin", "arm64"))
            snap_err = await installer.start_install(engine)
            self.assertEqual(snap_err["status"], "error")
            self.assertIn("8090", snap_err["error"] or "")

            # Polling get_status must NOT overwrite error with fake ready just because file exists
            polled = await installer.get_status(engine)
            self.assertEqual(polled["status"], "error")
            self.assertFalse(polled["running"])

            # Retrying once port is free recovers cleanly to ready
            state["should_fail"] = False
            snap_ok = await installer.start_install(engine)
            self.assertEqual(snap_ok["status"], "ready")
            self.assertTrue(snap_ok["running"])


class TorrServerRoutesTests(unittest.TestCase):
    def test_status_and_install_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_engine = MagnetEngine(torrserver_bin=Path(tmp) / "TorrServer", data_dir=Path(tmp) / "data")
            fake_engine._is_torrserver_alive = AsyncMock(return_value=False)  # type: ignore[method-assign]
            app.dependency_overrides[get_magnet_engine] = lambda: fake_engine
            try:
                with TestClient(app) as client:
                    res = client.get("/api/magnet/torrserver/status")
                    self.assertEqual(res.status_code, 200)
                    body = res.json()
                    self.assertIn(body["status"], ("not_installed", "unsupported"))
                    self.assertFalse(body["installed"])

                    with patch(
                        "backend.magnet.routes.torrserver_installer.start_install",
                        new=AsyncMock(return_value={**body, "status": "installing"}),
                    ):
                        res2 = client.post("/api/magnet/torrserver/install")
                        self.assertEqual(res2.status_code, 200)
                        self.assertEqual(res2.json()["status"], "installing")
            finally:
                app.dependency_overrides.pop(get_magnet_engine, None)


if __name__ == "__main__":
    unittest.main()
