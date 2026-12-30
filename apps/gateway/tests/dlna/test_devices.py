"""Multi-device DLNA discovery, connection and independent playback control."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from backend import main
from backend.core import storage
from backend.dlna.controller import DLNAController
from backend.dlna.models import (
    DiscoveredDevice,
)


def _make_fake_dmr(state: str = "STOPPED") -> MagicMock:
    dmr = MagicMock()
    dmr.transport_state = state
    dmr.media_position = 0.0
    dmr.media_duration = 0.0
    dmr.volume_level = 0.3
    dmr.is_volume_muted = False
    dmr.async_update = AsyncMock(return_value=None)
    dmr.async_get_protocol_info = AsyncMock(return_value={"sink": [], "source": []})
    return dmr


def _make_device(
    *,
    name: str,
    location: str,
    udn: str,
    ip: str,
    preferred: bool = False,
    manual: bool = False,
) -> DiscoveredDevice:
    return DiscoveredDevice(
        udn=udn,
        name=name,
        model_name="4K Smart TV",
        manufacturer="SmartTV",
        location=location,
        ip=ip,
        has_av_transport=True,
        has_rendering_control=True,
        preferred=preferred,
        manual=manual,
    )


class TestMultiDeviceControllerAndApi(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self._tmp.name) / "state.json"
        self.enterContext(patch.object(storage, "HISTORY_FILE", self.state_file.with_name("history.json")))
        self._state_patcher = patch.object(storage, "STATE_FILE", self.state_file)
        self._state_patcher.start()

        # Snapshot and isolate the global dlna_controller for API tests
        self.ctrl = DLNAController()
        self._ctrl_patcher = patch.object(main, "dlna_controller", self.ctrl)
        self._ctrl_patcher.start()

        # Prevent lifespan from launching real SSDP/TorrServer during TestClient tests
        self._lifespan_patches = [
            patch.object(self.ctrl, "start", new_callable=AsyncMock),
            patch.object(self.ctrl, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
        ]
        for p in self._lifespan_patches:
            p.start()

        self.client = TestClient(main.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        for p in reversed(self._lifespan_patches):
            p.stop()
        self._ctrl_patcher.stop()
        self._state_patcher.stop()
        self._tmp.cleanup()

    def test_add_xml_and_ip_devices_locked_single_flag_and_remove_fallback(self) -> None:
        tv1_loc = "http://192.168.31.207:16034"
        tv2_loc = "http://192.168.31.208:49152/description.xml"
        tv3_loc = "http://192.168.31.209:16162"

        tv1_dmr = _make_fake_dmr("STOPPED")
        tv2_dmr = _make_fake_dmr("STOPPED")
        tv3_dmr = _make_fake_dmr("STOPPED")

        async def fake_inspect(location: str):
            if location == tv1_loc:
                return (
                    _make_device(
                        name="Living Room 4K TV",
                        location=tv1_loc,
                        udn="uuid:tv-1",
                        ip="192.168.31.207",
                        preferred=True,
                    ),
                    tv1_dmr,
                )
            if location == tv2_loc:
                return (
                    _make_device(
                        name="Bedroom TV",
                        location=tv2_loc,
                        udn="uuid:tv-2",
                        ip="192.168.31.208",
                    ),
                    tv2_dmr,
                )
            if location == tv3_loc:
                return (
                    _make_device(
                        name="Study Projector",
                        location=tv3_loc,
                        udn="uuid:tv-3",
                        ip="192.168.31.209",
                    ),
                    tv3_dmr,
                )
            return None

        with patch.object(self.ctrl, "_inspect_location", side_effect=fake_inspect):
            # 0 devices -> locked_single_device is False
            r0 = self.client.get("/api/devices")
            self.assertEqual(r0.status_code, 200)
            self.assertFalse(r0.json()["locked_single_device"])
            self.assertEqual(r0.json()["devices"], [])

            # 1) Add first device by full XML URL
            r1 = self.client.post("/api/devices/add", json={"target": tv1_loc})
            self.assertEqual(r1.status_code, 200)
            body1 = r1.json()
            self.assertTrue(body1["device"]["manual"])
            self.assertEqual(body1["device"]["location"], tv1_loc)
            self.assertEqual(body1["selected"]["location"], tv1_loc)
            self.assertTrue(body1["connected"])
            self.assertTrue(body1["locked_single_device"])
            self.assertEqual(len(body1["devices"]), 1)
            self.assertEqual(len(storage.state_store.list_saved_devices()), 1)

            # 2) Add second device by bare IPv4 address (probes common endpoints)
            r2 = self.client.post("/api/devices/add", json={"target": "192.168.31.208"})
            self.assertEqual(r2.status_code, 200)
            body2 = r2.json()
            self.assertEqual(body2["device"]["location"], tv2_loc)
            self.assertTrue(body2["device"]["manual"])
            self.assertEqual(body2["selected"]["location"], tv2_loc)
            self.assertFalse(body2["locked_single_device"])
            self.assertEqual(len(body2["devices"]), 2)
            self.assertEqual(len(storage.state_store.list_saved_devices()), 2)

            # GET /api/devices reflects 2 devices -> locked_single_device is False
            r_list = self.client.get("/api/devices")
            self.assertEqual(r_list.status_code, 200)
            self.assertFalse(r_list.json()["locked_single_device"])
            self.assertEqual(len(r_list.json()["devices"]), 2)

            # 3) Add third device by IP:port
            r3 = self.client.post("/api/devices/add", json={"target": "192.168.31.209:16162"})
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(r3.json()["device"]["location"], tv3_loc)
            self.assertEqual(len(r3.json()["devices"]), 3)

            # 4) Remove currently selected device (tv3) -> falls back to preferred tv1
            rm3 = self.client.post("/api/devices/remove", json={"target": tv3_loc})
            self.assertEqual(rm3.status_code, 200)
            rm3_body = rm3.json()
            self.assertTrue(rm3_body["ok"])
            self.assertEqual(len(rm3_body["devices"]), 2)
            self.assertEqual(rm3_body["selected"]["location"], tv1_loc)
            self.assertFalse(rm3_body["locked_single_device"])

            # 5) Remove tv2 -> 1 device left (tv1), locked_single_device becomes True
            rm2 = self.client.post("/api/devices/remove", json={"target": "uuid:tv-2"})
            self.assertEqual(rm2.status_code, 200)
            rm2_body = rm2.json()
            self.assertTrue(rm2_body["ok"])
            self.assertEqual(len(rm2_body["devices"]), 1)
            self.assertTrue(rm2_body["locked_single_device"])
            self.assertEqual(rm2_body["selected"]["location"], tv1_loc)

            # 6) Remove last device (tv1) -> selected becomes None, connected False
            rm1 = self.client.post("/api/devices/remove", json={"target": tv1_loc})
            self.assertEqual(rm1.status_code, 200)
            rm1_body = rm1.json()
            self.assertEqual(rm1_body["devices"], [])
            self.assertIsNone(rm1_body["selected"])
            self.assertFalse(rm1_body["connected"])
            self.assertFalse(rm1_body["locked_single_device"])
            self.assertEqual(storage.state_store.list_saved_devices(), [])

            # 7) Removing nonexistent device returns 404
            rm_missing = self.client.post("/api/devices/remove", json={"target": tv1_loc})
            self.assertEqual(rm_missing.status_code, 404)

    def test_add_device_invalid_and_unreachable_ip(self) -> None:
        r_bad = self.client.post("/api/devices/add", json={"target": "not-an-ip-or-url"})
        self.assertEqual(r_bad.status_code, 400)
        self.assertIn("无效的设备地址", r_bad.json()["detail"])

        with (
            patch.object(self.ctrl, "_inspect_location", new_callable=AsyncMock, return_value=None),
            patch.object(self.ctrl, "_ssdp_find_by_ip", new_callable=AsyncMock, return_value=None),
        ):
            r_miss = self.client.post("/api/devices/add", json={"target": "192.168.31.250"})
            self.assertEqual(r_miss.status_code, 400)
            self.assertIn("192.168.31.250", r_miss.json()["detail"])

    def test_scan_merges_saved_devices_and_handles_offline_gracefully(self) -> None:
        online_saved_loc = "http://192.168.31.207:16034"
        offline_saved_loc = "http://192.168.31.211:16034"

        storage.state_store.upsert_saved_device(
            {
                "udn": "uuid:saved-online",
                "name": "Saved Online TV",
                "location": online_saved_loc,
                "ip": "192.168.31.207",
            }
        )
        storage.state_store.upsert_saved_device(
            {
                "udn": "uuid:saved-offline",
                "name": "Saved Offline TV",
                "location": offline_saved_loc,
                "ip": "192.168.31.211",
            }
        )

        online_dmr = _make_fake_dmr("STOPPED")

        async def fake_inspect(location: str):
            if location == online_saved_loc:
                return (
                    _make_device(
                        name="Saved Online TV",
                        location=online_saved_loc,
                        udn="uuid:saved-online",
                        ip="192.168.31.207",
                    ),
                    online_dmr,
                )
            return None

        with (
            patch("backend.dlna.controller.async_search", new_callable=AsyncMock, return_value=None),
            patch.object(self.ctrl, "_inspect_location", side_effect=fake_inspect),
        ):
            r_scan = self.client.post("/api/devices/scan?timeout=1")
            self.assertEqual(r_scan.status_code, 200)
            body = r_scan.json()
            self.assertEqual(len(body["devices"]), 1)
            self.assertTrue(body["devices"][0]["manual"])
            self.assertEqual(body["devices"][0]["location"], online_saved_loc)
            self.assertTrue(body["locked_single_device"])
            self.assertTrue(body["connected"])

    def test_startup_probe_saved_devices_ignores_offline(self) -> None:
        ctrl = DLNAController()
        online_loc = "http://192.168.31.220:16034"
        offline_loc = "http://192.168.31.221:16034"
        saved = [
            {"udn": "uuid:off", "name": "Offline", "location": offline_loc, "ip": "192.168.31.221"},
            {"udn": "uuid:on", "name": "Online", "location": online_loc, "ip": "192.168.31.220"},
        ]

        async def fake_inspect(location: str):
            if location == offline_loc:
                raise ConnectionError("TV powered off")
            if location == online_loc:
                return (
                    _make_device(
                        name="Online",
                        location=online_loc,
                        udn="uuid:on",
                        ip="192.168.31.220",
                    ),
                    _make_fake_dmr(),
                )
            return None

        async def _run() -> None:
            with patch.object(ctrl, "_inspect_location", side_effect=fake_inspect):
                await ctrl._probe_saved_devices(saved, auto_select=True)

        asyncio.run(_run())
        devices = ctrl.list_devices()
        self.assertEqual(len(devices), 1)
        self.assertTrue(devices[0]["manual"])
        self.assertEqual(devices[0]["location"], online_loc)
        self.assertTrue(ctrl.get_status()["connected"])

    def test_multi_device_concurrent_cast_status_and_independent_control(self) -> None:
        loc_a = "http://192.168.31.201:49152/description.xml"
        loc_b = "http://192.168.31.202:49152/description.xml"
        dmr_a = _make_fake_dmr("PLAYING")
        dmr_a.construct_play_media_metadata = AsyncMock(return_value="<DIDL-Lite><item><res>u</res></item></DIDL-Lite>")
        dmr_a.async_set_transport_uri = AsyncMock(return_value=None)
        dmr_a.async_play = AsyncMock(return_value=None)
        dmr_a.async_pause = AsyncMock(return_value=None)
        dmr_a.async_stop = AsyncMock(return_value=None)
        dmr_a.media_position = 45.0
        dmr_a.media_duration = 300.0

        dmr_b = _make_fake_dmr("PLAYING")
        dmr_b.construct_play_media_metadata = AsyncMock(return_value="<DIDL-Lite><item><res>u</res></item></DIDL-Lite>")
        dmr_b.async_set_transport_uri = AsyncMock(return_value=None)
        dmr_b.async_play = AsyncMock(return_value=None)
        dmr_b.async_pause = AsyncMock(return_value=None)
        dmr_b.async_stop = AsyncMock(return_value=None)
        dmr_b.media_position = 12.0
        dmr_b.media_duration = 180.0

        async def fake_inspect(location: str):
            if location == loc_a:
                return _make_device(name="Living Room TV", location=loc_a, udn="uuid:tv-a", ip="192.168.31.201"), dmr_a
            if location == loc_b:
                return _make_device(name="Bedroom TV", location=loc_b, udn="uuid:tv-b", ip="192.168.31.202"), dmr_b
            return None

        with patch.object(self.ctrl, "_inspect_location", side_effect=fake_inspect):
            self.assertEqual(self.client.post("/api/devices/add", json={"target": loc_a}).status_code, 200)
            self.assertEqual(self.client.post("/api/devices/add", json={"target": loc_b}).status_code, 200)

            r_cast_a = self.client.post(
                "/api/cast/url",
                json={"url": "http://example.com/a.mp4", "title": "Movie A", "device_target": loc_a},
            )
            self.assertEqual(r_cast_a.status_code, 200)
            self.assertEqual(r_cast_a.json()["device"]["location"], loc_a)
            self.assertEqual(r_cast_a.json()["media"]["title"], "Movie A")

            r_cast_b = self.client.post(
                "/api/cast/url",
                json={"url": "http://example.com/b.mp4", "title": "Movie B", "device_target": loc_b},
            )
            self.assertEqual(r_cast_b.status_code, 200)
            self.assertEqual(r_cast_b.json()["device"]["location"], loc_b)
            self.assertEqual(r_cast_b.json()["media"]["title"], "Movie B")

            # Both devices retain independent status & playback control
            st_a = self.client.get("/api/status", params={"device": loc_a}).json()
            st_b = self.client.get("/api/status", params={"device": loc_b}).json()
            self.assertEqual(st_a["media"]["title"], "Movie A")
            self.assertEqual(st_b["media"]["title"], "Movie B")
            self.assertEqual(st_a["position"], 45.0)
            self.assertEqual(st_b["position"], 12.0)

            # Pausing TV A does not pause TV B
            self.assertEqual(self.client.post("/api/control/pause", json={"device_target": loc_a}).status_code, 200)
            dmr_a.async_pause.assert_awaited_once()
            dmr_b.async_pause.assert_not_awaited()

            # Stopping TV B does not stop TV A
            self.assertEqual(self.client.post("/api/control/stop", json={"device_target": loc_b}).status_code, 200)
            dmr_b.async_stop.assert_awaited()
            self.assertEqual(self.client.get("/api/status", params={"device": loc_a}).json()["media"]["title"], "Movie A")

    def test_auto_scan_fast_probe_single_flight_cooldown_and_multi_device_choice(self) -> None:
        loc_a = "http://192.168.31.231:49152/description.xml"
        loc_b = "http://192.168.31.232:49152/description.xml"
        dev_a = _make_device(name="Living Room TV", location=loc_a, udn="uuid:auto-a", ip="192.168.31.231", preferred=True)
        dev_b = _make_device(name="Bedroom TV", location=loc_b, udn="uuid:auto-b", ip="192.168.31.232")
        dmr_a = _make_fake_dmr("STOPPED")
        dmr_b = _make_fake_dmr("STOPPED")

        # 1) Multiple unfamiliar devices under auto=True should NOT blind-select either TV
        ctrl_multi = DLNAController()
        events: list[dict] = []

        async def record_devices(payload: dict) -> None:
            events.append(payload)

        ctrl_multi.add_device_listener(record_devices)

        async def fake_ssdp_multi(cb, **_kwargs):
            await cb({"location": loc_a})
            await cb({"location": loc_b})

        async def fake_inspect(loc: str):
            if loc == loc_a:
                return dev_a, dmr_a
            if loc == loc_b:
                return dev_b, dmr_b
            return None

        async def _run_multi() -> None:
            with (
                patch("backend.dlna.controller.async_search", side_effect=fake_ssdp_multi) as mock_search,
                patch.object(ctrl_multi, "_inspect_location", side_effect=fake_inspect),
            ):
                # Concurrent auto scans merge into a single SSDP run (single-flight)
                r1, r2 = await asyncio.gather(
                    ctrl_multi.discover(timeout=1, auto=True),
                    ctrl_multi.discover(timeout=1, auto=True),
                )
                self.assertEqual(len(r1), 2)
                self.assertEqual(len(r2), 2)
                self.assertIsNone(ctrl_multi.get_status()["device"])
                # Single-flight: only one search round (3 SEARCH_TARGETS) ran
                self.assertEqual(mock_search.await_count, 3)
                self.assertGreaterEqual(len(events), 1)

        asyncio.run(_run_multi())

        # 2) Known last_device fast-probe activates immediately without waiting for SSDP, and cooldown skips repeat auto-scan
        storage.state_store.save_last_device(dev_a.to_dict())
        ctrl_fast = DLNAController()

        async def _run_fast() -> None:
            with (
                patch("backend.dlna.controller.async_search", new_callable=AsyncMock) as mock_search,
                patch.object(ctrl_fast, "_inspect_location", side_effect=fake_inspect),
                patch.object(ctrl_fast, "_schedule_background_ssdp") as mock_bg,
            ):
                found = await ctrl_fast.discover(timeout=1, auto=True)
                self.assertEqual(len(found), 1)
                self.assertEqual(ctrl_fast.get_status()["device"]["location"], loc_a)
                mock_search.assert_not_awaited()
                mock_bg.assert_called_once()

                # Immediate second auto-scan hits connected cooldown and returns cached list
                cached = await ctrl_fast.discover(timeout=1, auto=True)
                self.assertEqual(len(cached), 1)
                mock_search.assert_not_awaited()

        asyncio.run(_run_fast())

        # 3) API route accepts auto=true query flag
        with (
            patch("backend.dlna.controller.async_search", new_callable=AsyncMock),
            patch.object(self.ctrl, "_inspect_location", side_effect=fake_inspect),
            patch.object(self.ctrl, "_schedule_background_ssdp"),
        ):
            resp = self.client.post("/api/devices/scan?auto=true")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["selected"]["location"], loc_a)

    def test_disconnected_tv_recovers_on_new_port_and_manual_multi_tv_no_blind_select(self) -> None:
        old_loc = "http://192.168.31.231:16000/description.xml"
        new_loc = "http://192.168.31.231:17000/description.xml"
        other_loc = "http://192.168.31.232:49152/description.xml"
        old_dev = _make_device(name="Living Room TV", location=old_loc, udn="uuid:tv-reboot", ip="192.168.31.231")
        new_dev = _make_device(name="Living Room TV", location=new_loc, udn="uuid:tv-reboot", ip="192.168.31.231")
        other_dev = _make_device(name="Bedroom TV", location=other_loc, udn="uuid:tv-other", ip="192.168.31.232")

        ctrl = DLNAController()
        old_dmr = _make_fake_dmr("STOPPED")
        new_dmr = _make_fake_dmr("STOPPED")
        other_dmr = _make_fake_dmr("STOPPED")

        # Simulate previously connected TV that powered off (dmr stays non-None, connected=False)
        ctrl._devices[old_loc] = old_dev
        sess = ctrl._ensure_session_entry(old_dev, old_dmr)
        sess.connected = False
        ctrl._selected_location = old_loc
        storage.state_store.save_last_device(old_dev.to_dict())

        device_events: list[dict] = []

        async def _rec_dev(payload: dict) -> None:
            device_events.append(payload)

        ctrl.add_device_listener(_rec_dev)

        async def fake_ssdp(cb, **_kwargs):
            await cb({"location": new_loc})
            await cb({"location": other_loc})

        async def fake_inspect(loc: str):
            if loc == new_loc:
                return new_dev, new_dmr
            if loc == other_loc:
                return other_dev, other_dmr
            return None

        async def _run_recover() -> None:
            with (
                patch("backend.dlna.controller.async_search", side_effect=fake_ssdp),
                patch.object(ctrl, "_inspect_location", side_effect=fake_inspect),
            ):
                devices = await ctrl.discover(timeout=1, auto=True)
                self.assertEqual(len(devices), 2)
                self.assertEqual(ctrl.get_status()["device"]["location"], new_loc)
                self.assertTrue(ctrl.get_status()["connected"])
                # R10: _activate_device already broadcast once; no duplicate trailing broadcast
                self.assertEqual(len(device_events), 1)

        asyncio.run(_run_recover())

        # R5: manual scan (auto=False) with 2 unfamiliar TVs does NOT blind-select either TV
        storage.state_store.clear_last_device()
        ctrl_manual = DLNAController()
        dev_x = _make_device(name="TV X", location=new_loc, udn="uuid:x", ip="192.168.31.231")
        dev_y = _make_device(name="TV Y", location=other_loc, udn="uuid:y", ip="192.168.31.232")

        async def fake_inspect_unfamiliar(loc: str):
            if loc == new_loc:
                return dev_x, _make_fake_dmr("STOPPED")
            if loc == other_loc:
                return dev_y, _make_fake_dmr("STOPPED")
            return None

        async def _run_manual_unfamiliar() -> None:
            with (
                patch("backend.dlna.controller.async_search", side_effect=fake_ssdp),
                patch.object(ctrl_manual, "_inspect_location", side_effect=fake_inspect_unfamiliar),
            ):
                found = await ctrl_manual.discover(timeout=1, auto=False)
                self.assertEqual(len(found), 2)
                self.assertIsNone(ctrl_manual.get_status()["device"])

        asyncio.run(_run_manual_unfamiliar())

    def test_single_flight_cancellation_concurrent_manual_and_bg_ssdp_preserve_added_tv(self) -> None:
        loc_a = "http://192.168.31.241:49152/description.xml"
        loc_b = "http://192.168.31.242:49152/description.xml"
        dev_a = _make_device(name="TV A", location=loc_a, udn="uuid:sf-a", ip="192.168.31.241")
        dev_b = _make_device(name="Manual TV B", location=loc_b, udn="uuid:sf-b", ip="192.168.31.242", manual=True)

        async def _run() -> None:
            # 1) Caller disconnect/cancellation keeps single-flight intact for second caller
            ctrl = DLNAController()
            started = asyncio.Event()
            release = asyncio.Event()
            ssdp_rounds = 0

            async def gated_ssdp(cb, **_kwargs):
                nonlocal ssdp_rounds
                ssdp_rounds += 1
                started.set()
                await release.wait()
                await cb({"location": loc_a})

            async def inspect_a(loc: str):
                return (dev_a, _make_fake_dmr("STOPPED")) if loc == loc_a else None

            with (
                patch("backend.dlna.controller.async_search", side_effect=gated_ssdp),
                patch.object(ctrl, "_inspect_location", side_effect=inspect_a),
            ):
                caller1 = asyncio.create_task(ctrl.discover(timeout=1, auto=False))
                await started.wait()
                caller1.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await caller1
                # Underlying task is still alive and tracked
                self.assertIsNotNone(ctrl._discover_task)
                caller2 = asyncio.create_task(ctrl.discover(timeout=1, auto=False))
                release.set()
                res2 = await caller2
                self.assertEqual(len(res2), 1)
                # Only 1 SSDP round (3 SEARCH_TARGETS) ran across both callers
                self.assertEqual(ssdp_rounds, 3)
                self.assertIsNone(ctrl._discover_task)

            # 2) Two concurrent manual scans during an auto scan serialize into 1 auto + 1 manual
            ctrl2 = DLNAController()
            auto_started = asyncio.Event()
            auto_release = asyncio.Event()
            full_runs = 0

            async def fake_run_discover(*, timeout, auto_select, auto):
                nonlocal full_runs
                if auto:
                    auto_started.set()
                    await auto_release.wait()
                    return []
                full_runs += 1
                await asyncio.sleep(0.02)
                return [dev_a.to_dict()]

            with patch.object(ctrl2, "_run_discover", side_effect=fake_run_discover):
                t_auto = asyncio.create_task(ctrl2.discover(timeout=1, auto=True))
                await auto_started.wait()
                t_m1 = asyncio.create_task(ctrl2.discover(timeout=1, auto=False))
                t_m2 = asyncio.create_task(ctrl2.discover(timeout=1, auto=False))
                await asyncio.sleep(0)
                auto_release.set()
                r_auto, r_m1, r_m2 = await asyncio.gather(t_auto, t_m1, t_m2)
                self.assertEqual(r_auto, [])
                self.assertEqual(len(r_m1), 1)
                self.assertEqual(len(r_m2), 1)
                self.assertEqual(full_runs, 1)

            # 3) Background SSDP merges into self._devices and preserves a mid-scan /api/devices/add TV
            ctrl3 = DLNAController()
            bg_started = asyncio.Event()
            bg_release = asyncio.Event()

            async def bg_ssdp(cb, **_kwargs):
                bg_started.set()
                await bg_release.wait()
                await cb({"location": loc_a})

            async def inspect_ab(loc: str):
                if loc == loc_a:
                    return dev_a, _make_fake_dmr("STOPPED")
                if loc == loc_b:
                    return dev_b, _make_fake_dmr("STOPPED")
                return None

            with (
                patch("backend.dlna.controller.async_search", side_effect=bg_ssdp),
                patch.object(ctrl3, "_inspect_location", side_effect=inspect_ab),
            ):
                ctrl3._schedule_background_ssdp(timeout=1)
                await bg_started.wait()
                # User manually adds TV B while background SSDP is in flight
                await ctrl3.add_device(loc_b)
                bg_release.set()
                assert ctrl3._bg_ssdp_task is not None
                await ctrl3._bg_ssdp_task
                locs = {d["location"] for d in ctrl3.list_devices()}
                self.assertEqual(locs, {loc_a, loc_b})
                self.assertEqual(ctrl3.get_status()["device"]["location"], loc_b)

        asyncio.run(_run())

    def test_listener_exception_does_not_unregister_listeners(self) -> None:
        ctrl = DLNAController()
        status_calls = 0
        device_calls = 0

        async def flaky_status_listener(_payload: dict) -> None:
            nonlocal status_calls
            status_calls += 1
            if status_calls == 1:
                raise RuntimeError("transient status boom")

        async def flaky_device_listener(_payload: dict) -> None:
            nonlocal device_calls
            device_calls += 1
            if device_calls == 1:
                raise RuntimeError("transient device boom")

        ctrl.add_listener(flaky_status_listener)
        ctrl.add_device_listener(flaky_device_listener)

        async def _run() -> None:
            with self.assertLogs("sniffcast.dlna", level="WARNING") as logs:
                await ctrl._broadcast_status(force=True)
                await ctrl._broadcast_status(force=True)
                await ctrl._broadcast_devices()
                await ctrl._broadcast_devices()
            self.assertEqual(status_calls, 2)
            self.assertEqual(device_calls, 2)
            self.assertIn(flaky_status_listener, ctrl._listeners)
            self.assertIn(flaky_device_listener, ctrl._device_listeners)
            self.assertTrue(any("transient status boom" in line for line in logs.output))
            self.assertTrue(any("transient device boom" in line for line in logs.output))

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
