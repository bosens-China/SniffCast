"""Unit and API tests for multi-device DLNA management and persistence."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from backend import main
from backend.api.gateway import read_local_logs
from backend.core import storage
from backend.dlna.controller import DLNAController
from backend.dlna.models import (
    DiscoveredDevice,
    PlaybackMedia,
    format_didl_duration as _format_didl_duration,
    inject_duration_into_didl,
    inject_subtitle_into_didl,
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




class TestDlnaDidlDurationAndElapsedFallback(unittest.TestCase):
    def test_format_and_inject_didl_duration(self) -> None:
        self.assertEqual(_format_didl_duration(0), "0:00:00")
        self.assertEqual(_format_didl_duration(5.2), "0:00:05")
        self.assertEqual(_format_didl_duration(314.0), "0:05:14")
        self.assertEqual(_format_didl_duration(8241.0), "2:17:21")

        didl = (
            '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
            '<item id="0"><dc:title>Test</dc:title>'
            '<res protocolInfo="http-get:*:video/x-matroska:*">http://192.168.31.240:8000/v.mkv</res>'
            "</item></DIDL-Lite>"
        )
        with_dur = inject_duration_into_didl(didl, 8241.0)
        self.assertIn('<res duration="2:17:21" protocolInfo="http-get:*:video/x-matroska:*">', with_dur)

        # Replacing an existing duration attribute
        replaced = inject_duration_into_didl(with_dur, 314.0)
        self.assertIn('duration="0:05:14"', replaced)
        self.assertNotIn('duration="2:17:21"', replaced)

        # Combined with subtitle injection leaves subtitle <res> untouched
        with_sub = inject_subtitle_into_didl(with_dur, "http://192.168.31.240:8000/sub.srt")
        self.assertEqual(with_sub.count('duration="2:17:21"'), 1)
        self.assertIn("<sec:CaptionInfoEx", with_sub)

    def test_cast_url_injects_duration_into_didl_metadata(self) -> None:
        ctrl = DLNAController()
        dmr = MagicMock()
        dmr.transport_state = "STOPPED"
        dmr.media_position = 0.0
        dmr.media_duration = 0.0
        dmr.volume_level = 0.25
        dmr.is_volume_muted = False
        dmr.construct_play_media_metadata = AsyncMock(
            return_value=(
                '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
                '<item id="0"><res protocolInfo="http-get:*:application/vnd.apple.mpegurl:*">'
                "http://192.168.31.240:8000/api/youtube/hls/abc/index.m3u8</res></item></DIDL-Lite>"
            )
        )
        dmr.async_set_transport_uri = AsyncMock(return_value=None)
        dmr.async_play = AsyncMock(return_value=None)
        dmr.async_update = AsyncMock(return_value=None)
        ctrl._dmr = dmr

        with patch("backend.dlna.session.playback.state_store.upsert_history"):
            asyncio.run(
                ctrl.cast_url(
                    "http://192.168.31.240:8000/api/youtube/hls/abc/index.m3u8",
                    title="4K Video",
                    mime_type="application/vnd.apple.mpegurl",
                    source_type="youtube",
                    virtual_duration=314.0,
                )
            )

        meta_data = dmr.async_set_transport_uri.call_args.kwargs["meta_data"]
        self.assertIn('duration="0:05:14"', meta_data)

    def test_virtual_elapsed_position_fallback_and_real_tv_trust(self) -> None:
        ctrl = DLNAController()
        dmr = MagicMock()
        dmr.transport_state = "PLAYING"
        dmr.media_position = 0.0
        dmr.media_duration = 0.0
        dmr.volume_level = 0.3
        dmr.is_volume_muted = False
        dmr.async_pause = AsyncMock(return_value=None)
        dmr.async_stop = AsyncMock(return_value=None)
        dmr.async_seek_rel_time = AsyncMock(return_value=None)
        dmr.async_update = AsyncMock(return_value=None)
        ctrl._dmr = dmr
        ctrl._media = PlaybackMedia(
            url="http://192.168.31.240:8000/v.mkv",
            title="YT",
            source_type="youtube",
            virtual_offset=0.0,
            virtual_duration=300.0,
        )

        # Within 2s -> stays at anchor 0.0
        ctrl._play_anchor_pos = 0.0
        ctrl._play_anchor_monotonic = time.monotonic() - 1.0
        self.assertEqual(ctrl._effective_position(), 0.0)

        # After >2s (e.g. 15s) -> smoothly estimates 15s
        ctrl._play_anchor_monotonic = time.monotonic() - 15.0
        est = ctrl._effective_position()
        self.assertGreaterEqual(est, 14.5)
        self.assertLessEqual(est, 16.0)

        # Clamped to virtual_duration (300s)
        ctrl._play_anchor_monotonic = time.monotonic() - 500.0
        self.assertEqual(ctrl._effective_position(), 300.0)

        # Real TV media_position > 0 is ALWAYS trusted over fallback
        dmr.media_position = 42.5
        ctrl._media.virtual_offset = 10.0
        self.assertEqual(ctrl._effective_position(), 52.5)

        # Reset & pause freezes anchor; stop resets to 0; seek resets anchor
        dmr.media_position = 0.0
        ctrl._media.virtual_offset = 0.0
        ctrl._play_anchor_pos = 0.0
        ctrl._play_anchor_monotonic = time.monotonic() - 20.0
        dmr.transport_state = "PLAYING"
        asyncio.run(ctrl.pause())
        dmr.transport_state = "PAUSED_PLAYBACK"
        paused_pos = ctrl._effective_position()
        self.assertGreaterEqual(paused_pos, 19.5)
        self.assertIsNone(ctrl._play_anchor_monotonic)

        asyncio.run(ctrl.seek(120.0))
        self.assertEqual(ctrl._play_anchor_pos, 120.0)

        asyncio.run(ctrl.stop_playback())
        dmr.transport_state = "STOPPED"
        self.assertEqual(ctrl._play_anchor_pos, 0.0)
        self.assertIsNone(ctrl._play_anchor_monotonic)
        self.assertEqual(ctrl._effective_position(), 0.0)

    def test_main_enrich_status_stream_health_only_for_youtube(self) -> None:
        fake_health = {
            "status": "healthy",
            "buffer_pct": 88,
            "buffer_sec": 30.0,
            "speed_bps": 4_200_000.0,
            "target_bps": 2_000_000.0,
            "reconnects": 0,
            "route": "proxy",
            "mode": "hls",
            "hint": None,
        }
        with patch.object(main.youtube_engine, "get_stream_health", return_value=fake_health, create=True):
            yt_res = main._enrich_status({"media": {"source_type": "youtube"}})
            self.assertEqual(yt_res["stream_health"], fake_health)
            self.assertIsNone(yt_res["magnet_stats"])

            proxy_res = main._enrich_status({"media": {"source_type": "proxy"}})
            self.assertIsNone(proxy_res["stream_health"])

    def test_seek_guard_deferred_seek_abort_and_health_broadcast(self) -> None:
        ctrl = DLNAController()
        dmr = MagicMock()
        dmr.transport_state = "PLAYING"
        dmr.media_position = 15.0
        dmr.media_duration = 300.0
        dmr.volume_level = 0.3
        dmr.is_volume_muted = False
        dmr.async_seek_rel_time = AsyncMock(return_value=None)
        dmr.async_update = AsyncMock(return_value=None)
        ctrl._dmr = dmr
        ctrl._media = PlaybackMedia(
            url="http://192.168.31.240:8000/v1.m3u8",
            title="Video 1",
            source_type="youtube",
            virtual_duration=300.0,
        )

        # Seek to 120s while TV still reports stale 15s -> guarded position stays ~120s
        asyncio.run(ctrl.seek(120.0))
        self.assertGreaterEqual(ctrl._effective_position(), 119.5)
        self.assertLessEqual(ctrl._effective_position(), 122.0)

        # Once TV catches up within 5s of target (121s), guard releases and adopts TV pos
        dmr.media_position = 121.0
        asyncio.run(ctrl._safe_poll_once())
        self.assertEqual(ctrl._seek_guard_until, 0.0)
        self.assertEqual(ctrl._effective_position(), 121.0)

        # _deferred_seek aborts immediately if media URL changed before TV enters PLAYING
        ctrl._media.url = "http://192.168.31.240:8000/v2.m3u8"
        with (
            patch("backend.dlna.controller.asyncio.sleep", new_callable=AsyncMock),
            patch.object(ctrl, "seek", new_callable=AsyncMock) as m_seek,
        ):
            asyncio.run(ctrl._deferred_seek(60.0, expected_url="http://192.168.31.240:8000/v1.m3u8"))
            m_seek.assert_not_awaited()

        # _broadcast_status triggers when stream_health changes even if position is unchanged
        received: list[dict] = []

        async def _listener(st: dict) -> None:
            received.append(st)

        health_state = {"status": "healthy", "buffer_pct": 90, "speed_bps": 2_000_000.0, "reconnects": 0, "hint": None}
        ctrl.add_listener(_listener)
        ctrl.set_status_enricher(lambda st: {**st, "stream_health": dict(health_state)})
        asyncio.run(ctrl._broadcast_status(force=False))
        asyncio.run(ctrl._broadcast_status(force=False))  # duplicate suppressed
        self.assertEqual(len(received), 1)

        health_state["status"] = "slow"
        health_state["hint"] = "当前线路拉流偏慢"
        asyncio.run(ctrl._broadcast_status(force=False))
        self.assertEqual(len(received), 2)
        self.assertEqual(received[-1]["stream_health"]["status"], "slow")

        health_state.update(buffer_pct=100, buffer_sec=120, speed_bps=32000)
        asyncio.run(ctrl._broadcast_status())
        health_state.update(buffer_sec=130)
        asyncio.run(ctrl._broadcast_status())
        health_state.update(speed_bps=0)
        asyncio.run(ctrl._broadcast_status())
        self.assertEqual(len(received), 5)

    def test_logs_endpoint_loopback_only(self) -> None:
        from fastapi import HTTPException

        fake_lan_req = MagicMock()
        fake_lan_req.client = MagicMock(host="192.168.31.99")
        with self.assertRaises(HTTPException) as ctx:
            read_local_logs(fake_lan_req, main.LOG_FILE, lines=20)
        self.assertEqual(ctx.exception.status_code, 403)

        fake_local_req = MagicMock()
        fake_local_req.client = MagicMock(host="127.0.0.1")
        local_res = read_local_logs(fake_local_req, main.LOG_FILE, lines=20)
        self.assertIn("lines", local_res)


class TestGatewayContractsAndStaticGuard(unittest.TestCase):
    def test_post_config_returns_network_candidates(self) -> None:
        from backend.core import config as core_config

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(core_config, "CONFIG_FILE", Path(tmpdir) / "config.json"),
            patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
            patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
            TestClient(main.app) as client,
        ):
            r_get = client.get("/api/config")
            self.assertEqual(r_get.status_code, 200)
            self.assertIn("network_candidates", r_get.json())

            r_post = client.post("/api/config", json={"ssdp_timeout": 5})
            self.assertEqual(r_post.status_code, 200)
            body = r_post.json()
            self.assertEqual(body["config"]["ssdp_timeout"], 5)
            self.assertIn("network_candidates", body)
            self.assertIsInstance(body["network_candidates"], list)

    def test_serve_test_media_starlette_range_and_404_and_static_503(self) -> None:
        from backend.api import control as api_control

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(api_control, "TEST_MEDIA_DIR", Path(tmpdir)),
            patch.object(main, "STATIC_DIR", Path(tmpdir) / "missing_static"),
            patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
            patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
            TestClient(main.app) as client,
        ):
            # Missing test media -> explicit 404 (not Starlette RuntimeError)
            self.assertEqual(client.get("/media/test/does_not_exist.mp4").status_code, 404)

            # Present media -> 206 Range + DLNA headers preserved by Starlette FileResponse
            sample = Path(tmpdir) / "clip.mp4"
            sample.write_bytes(b"0123456789ABCDEF")
            r_range = client.get("/media/test/clip.mp4", headers={"Range": "bytes=4-7"})
            self.assertEqual(r_range.status_code, 206)
            self.assertEqual(r_range.content, b"4567")
            self.assertEqual(r_range.headers.get("content-range"), "bytes 4-7/16")
            self.assertEqual(r_range.headers.get("transfermode.dlna.org"), "Streaming")
            self.assertIn("DLNA.ORG_OP=01", r_range.headers.get("contentfeatures.dlna.org", ""))

            # Missing static build -> friendly 503 on / and /manifest.json
            self.assertEqual(client.get("/").status_code, 503)
            self.assertEqual(client.get("/manifest.json").status_code, 503)


if __name__ == "__main__":
    unittest.main()
