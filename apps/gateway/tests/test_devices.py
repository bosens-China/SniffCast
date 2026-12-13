"""Unit and API tests for multi-device DLNA management and persistence."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from backend import main, storage
from backend.dlna_controller import DLNAController, DiscoveredDevice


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
        model_name="75R69A",
        manufacturer="FFALCON",
        location=location,
        ip=ip,
        has_av_transport=True,
        has_rendering_control=True,
        preferred=preferred,
        manual=manual,
    )


class TestSavedDevicesStorage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self._tmp.name) / "state.json"
        self._patcher = patch.object(storage, "STATE_FILE", self.state_file)
        self._patcher.start()

    def tearDown(self) -> None:
        self._patcher.stop()
        self._tmp.cleanup()

    def test_saved_device_upsert_list_and_remove(self) -> None:
        store = storage.StateStore()
        self.assertEqual(store.list_saved_devices(), [])

        dev1 = {
            "udn": "uuid:tv-1",
            "name": "Living Room TV",
            "location": "http://192.168.31.207:16034",
            "ip": "192.168.31.207",
        }
        dev2 = {
            "udn": "uuid:tv-2",
            "name": "Bedroom TV",
            "location": "http://192.168.31.208:49152/description.xml",
            "ip": "192.168.31.208",
        }

        saved1 = store.upsert_saved_device(dev1)
        self.assertTrue(saved1["manual"])
        store.upsert_saved_device(dev2)
        self.assertEqual(len(store.list_saved_devices()), 2)

        # Updating same location deduplicates cleanly
        store.upsert_saved_device({**dev1, "name": "Living Room TV Updated"})
        listed = store.list_saved_devices()
        self.assertEqual(len(listed), 2)
        self.assertEqual(listed[0]["name"], "Living Room TV Updated")

        # Remove by location
        self.assertTrue(store.remove_saved_device(dev1["location"]))
        self.assertEqual(len(store.list_saved_devices()), 1)
        self.assertFalse(store.remove_saved_device("http://nonexistent"))

        # Remove by UDN
        self.assertTrue(store.remove_saved_device(dev2["udn"]))
        self.assertEqual(store.list_saved_devices(), [])


class TestMultiDeviceControllerAndApi(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self._tmp.name) / "state.json"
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
                        name="FFALCON 75R69A",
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
            patch("backend.dlna_controller.async_search", new_callable=AsyncMock, return_value=None),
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


if __name__ == "__main__":
    unittest.main()
