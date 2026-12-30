"""Tests for cross-platform HostPowerService scheduling, cancellation, error handling, and routes."""

from __future__ import annotations

import asyncio
import os
import unittest
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.power.service import HostPowerService, resolve_power_command


class PowerCommandResolutionTests(unittest.TestCase):
    def test_windows_commands(self) -> None:
        def which(name: str) -> str | None:
            return f"C:/Windows/System32/{name}.exe" if name == "shutdown" else None

        self.assertEqual(resolve_power_command("windows", "shutdown", which)[0], ["shutdown", "/s", "/t", "0"])
        self.assertEqual(resolve_power_command("windows", "hibernate", which)[0], ["shutdown", "/h"])

    def test_macos_commands(self) -> None:
        def which(name: str) -> str | None:
            return f"/usr/bin/{name}" if name in ("osascript", "pmset") else None

        self.assertEqual(
            resolve_power_command("macos", "shutdown", which)[0],
            ["osascript", "-e", 'tell app "System Events" to shut down'],
        )
        self.assertEqual(resolve_power_command("macos", "hibernate", which)[0], ["pmset", "sleepnow"])

    def test_linux_systemctl_and_fallbacks(self) -> None:
        def has_systemd(name: str) -> str | None:
            return "/usr/bin/systemctl" if name == "systemctl" else None

        self.assertEqual(resolve_power_command("linux", "shutdown", has_systemd)[0], ["systemctl", "poweroff"])
        self.assertEqual(resolve_power_command("linux", "hibernate", has_systemd)[0], ["systemctl", "hibernate"])

        def fallback(name: str) -> str | None:
            return f"/sbin/{name}" if name in ("shutdown", "pm-hibernate") else None

        self.assertEqual(resolve_power_command("linux", "shutdown", fallback)[0], ["shutdown", "-h", "now"])
        self.assertEqual(resolve_power_command("linux", "hibernate", fallback)[0], ["pm-hibernate"])

        def missing(_name: str) -> str | None:
            return None

        cmd, reason = resolve_power_command("linux", "hibernate", missing)
        self.assertIsNone(cmd)
        self.assertIn("systemctl", reason)


class HostPowerServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_schedule_and_cancel_prevents_execution(self) -> None:
        executed: list[list[str]] = []
        broadcasts: list[tuple[str, dict[str, Any]]] = []
        gate = asyncio.Event()

        async def fake_sleep(_seconds: float) -> None:
            await gate.wait()

        async def fake_runner(cmd: list[str]) -> tuple[int, str]:
            executed.append(cmd)
            return 0, ""

        async def fake_broadcast(event: str, data: dict[str, Any]) -> None:
            broadcasts.append((event, data))

        svc = HostPowerService(
            platform_name="win32",
            hostname="BEDROOM-PC",
            in_container=False,
            which=lambda name: "shutdown.exe" if name == "shutdown" else None,
            command_runner=fake_runner,
            time_fn=lambda: 1000.0,
            sleep_fn=fake_sleep,
        )
        svc.set_event_broadcaster(fake_broadcast)

        scheduled = await svc.schedule("hibernate", 30)
        self.assertEqual(scheduled.platform, "windows")
        self.assertEqual(scheduled.hostname, "BEDROOM-PC")
        self.assertIsNotNone(scheduled.pending)
        assert scheduled.pending is not None
        self.assertEqual(scheduled.pending.action, "hibernate")
        self.assertEqual(scheduled.pending.label, "休眠")
        self.assertEqual(scheduled.pending.execute_at, 1030.0)

        cancelled = await svc.cancel()
        self.assertIsNone(cancelled.pending)
        gate.set()
        await asyncio.sleep(0)
        self.assertEqual(executed, [])
        self.assertEqual([ev for ev, _ in broadcasts], ["power_state", "power_state"])

    async def test_replacing_schedule_only_executes_latest_action(self) -> None:
        executed: list[list[str]] = []
        gates: list[asyncio.Event] = []

        async def fake_sleep(_seconds: float) -> None:
            ev = asyncio.Event()
            gates.append(ev)
            await ev.wait()

        async def fake_runner(cmd: list[str]) -> tuple[int, str]:
            executed.append(cmd)
            return 0, ""

        svc = HostPowerService(
            platform_name="darwin",
            hostname="LivingMac",
            in_container=False,
            which=lambda name: f"/usr/bin/{name}",
            command_runner=fake_runner,
            time_fn=lambda: 2000.0,
            sleep_fn=fake_sleep,
        )

        first = await svc.schedule("hibernate", 30)
        assert first.pending is not None
        self.assertEqual(first.pending.label, "睡眠")
        await asyncio.sleep(0)

        second = await svc.schedule("shutdown", 60)
        assert second.pending is not None
        self.assertEqual(second.pending.action, "shutdown")
        await asyncio.sleep(0)

        for ev in gates:
            ev.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)

        self.assertEqual(executed, [["osascript", "-e", 'tell app "System Events" to shut down']])
        self.assertIsNone(svc.get_status().pending)
        self.assertEqual(svc.get_status().last_error, "")

    async def test_execution_failure_records_actionable_error(self) -> None:
        broadcasts: list[dict[str, Any]] = []

        async def immediate_sleep(_seconds: float) -> None:
            return None

        async def failing_runner(_cmd: list[str]) -> tuple[int, str]:
            return 1, "休眠未启用"

        async def fake_broadcast(_event: str, data: dict[str, Any]) -> None:
            broadcasts.append(data)

        svc = HostPowerService(
            platform_name="win32",
            hostname="WIN-HOST",
            in_container=False,
            which=lambda name: "shutdown.exe" if name == "shutdown" else None,
            command_runner=failing_runner,
            sleep_fn=immediate_sleep,
        )
        svc.set_event_broadcaster(fake_broadcast)

        await svc.schedule("hibernate", 10)
        await asyncio.sleep(0)
        await asyncio.sleep(0)

        status = svc.get_status()
        self.assertIsNone(status.pending)
        self.assertIn("powercfg /hibernate on", status.last_error)
        self.assertIn("休眠未启用", status.last_error)
        self.assertTrue(any("powercfg /hibernate on" in b.get("last_error", "") for b in broadcasts))

    async def test_container_and_env_disable_reject_schedule(self) -> None:
        container_svc = HostPowerService(
            platform_name="linux",
            hostname="docker-host",
            in_container=True,
            which=lambda name: f"/usr/bin/{name}",
        )
        st = container_svc.get_status()
        self.assertTrue(st.in_container)
        self.assertTrue(all(not item.supported for item in st.actions))
        with self.assertRaises(ValueError):
            await container_svc.schedule("shutdown", 30)

        with patch.dict(os.environ, {"SNIFFCAST_DISABLE_HOST_POWER": "1"}):
            disabled_svc = HostPowerService(
                platform_name="win32",
                hostname="WIN-HOST",
                in_container=False,
                which=lambda name: "shutdown.exe" if name == "shutdown" else None,
            )
            self.assertTrue(all(not item.supported for item in disabled_svc.get_status().actions))
            with self.assertRaises(ValueError):
                await disabled_svc.schedule("shutdown", 30)


class PowerRouteTests(unittest.TestCase):
    def test_power_routes_schedule_status_cancel_and_validation(self) -> None:
        fake_svc = HostPowerService(
            platform_name="win32",
            hostname="TEST-PC",
            in_container=False,
            which=lambda name: "shutdown.exe" if name == "shutdown" else None,
            command_runner=AsyncMock(return_value=(0, "")),
            time_fn=lambda: 5000.0,
        )

        with patch("backend.power.routes.host_power_service", fake_svc):
            client = TestClient(app)
            res = client.get("/api/power/status")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["platform"], "windows")
            self.assertEqual(body["hostname"], "TEST-PC")
            self.assertIsNone(body["pending"])
            self.assertEqual([a["action"] for a in body["actions"]], ["hibernate", "shutdown"])

            bad_delay = client.post("/api/power/schedule", json={"action": "shutdown", "delay_seconds": 1})
            self.assertEqual(bad_delay.status_code, 422)

            sched = client.post("/api/power/schedule", json={"action": "shutdown", "delay_seconds": 30})
            self.assertEqual(sched.status_code, 200)
            self.assertEqual(sched.json()["pending"]["action"], "shutdown")
            self.assertEqual(sched.json()["pending"]["execute_at"], 5030.0)

            cancelled = client.post("/api/power/cancel")
            self.assertEqual(cancelled.status_code, 200)
            self.assertIsNone(cancelled.json()["pending"])

    def test_power_route_returns_400_when_unsupported(self) -> None:
        container_svc = HostPowerService(
            platform_name="linux",
            hostname="docker-box",
            in_container=True,
        )
        with patch("backend.power.routes.host_power_service", container_svc):
            client = TestClient(app)
            res = client.post("/api/power/schedule", json={"action": "hibernate", "delay_seconds": 30})
            self.assertEqual(res.status_code, 400)
            self.assertIn("Docker", res.json()["detail"])

    def test_power_routes_reject_cross_origin_website_and_allow_extension(self) -> None:
        fake_svc = HostPowerService(
            platform_name="win32",
            hostname="TEST-PC",
            in_container=False,
            which=lambda name: "shutdown.exe" if name == "shutdown" else None,
            command_runner=AsyncMock(return_value=(0, "")),
        )
        evil_headers = {"Origin": "https://evil.example.com"}
        ext_origin = "chrome-extension://bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

        with patch("backend.power.routes.host_power_service", fake_svc):
            client = TestClient(app)
            self.assertEqual(client.get("/api/power/status", headers=evil_headers).status_code, 403)
            self.assertEqual(
                client.post(
                    "/api/power/schedule",
                    json={"action": "shutdown", "delay_seconds": 30},
                    headers=evil_headers,
                ).status_code,
                403,
            )
            self.assertEqual(client.post("/api/power/cancel", headers=evil_headers).status_code, 403)

            ok = client.get("/api/power/status", headers={"Origin": ext_origin})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.headers.get("access-control-allow-origin"), ext_origin)


if __name__ == "__main__":
    unittest.main()
