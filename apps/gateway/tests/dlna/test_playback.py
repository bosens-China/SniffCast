"""DLNA metadata, elapsed time, seeking and stream health."""

from __future__ import annotations

import asyncio
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from async_upnp_client.exceptions import UpnpConnectionError

from backend import main
from backend.dlna.controller import DLNAController
from backend.dlna.models import (
    DevicePlaybackSession,
    PlaybackMedia,
    inject_duration_into_didl,
    inject_subtitle_into_didl,
)
from backend.dlna.models import format_didl_duration as _format_didl_duration
from backend.dlna.session.transport import execute_session_cast, normalize_resume_position, poll_session_once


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


class TestDlnaTransportTransientRetry(unittest.TestCase):
    @staticmethod
    def _make_session() -> tuple[DevicePlaybackSession, MagicMock]:
        dmr = MagicMock()
        dmr.transport_state = "STOPPED"
        dmr.construct_play_media_metadata = AsyncMock(
            return_value=(
                '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
                '<item id="0"><res protocolInfo="http-get:*:video/mp4:*">'
                "http://192.168.31.240:8000/v.mp4</res></item></DIDL-Lite>"
            )
        )
        dmr.async_set_transport_uri = AsyncMock(return_value=None)
        dmr.async_play = AsyncMock(return_value=None)
        session = DevicePlaybackSession()
        session.dmr = dmr
        return session, dmr

    def test_set_transport_uri_retries_once_on_transient_error_and_succeeds(self) -> None:
        session, dmr = self._make_session()
        transient = UpnpConnectionError("('ClientOSError(22, \"reset\", None, 64, None)', None)")
        dmr.async_set_transport_uri = AsyncMock(side_effect=[transient, None])

        with patch("backend.dlna.session.transport.asyncio.sleep", new_callable=AsyncMock) as m_sleep:
            mime = asyncio.run(
                execute_session_cast(
                    session,
                    "http://192.168.31.240:8000/v.mp4",
                    "Test Video",
                    mime_type="video/mp4",
                )
            )

        self.assertEqual(mime, "video/mp4")
        self.assertEqual(dmr.async_set_transport_uri.await_count, 2)
        m_sleep.assert_awaited_once_with(0.25)
        dmr.async_play.assert_awaited_once()
        self.assertTrue(session.connected)

    def test_set_transport_uri_raises_friendly_error_after_retry_exhausted(self) -> None:
        session, dmr = self._make_session()
        raw_err = "ClientOSError(22, '指定的网络名不再可用。', None, 64, None)"
        dmr.async_set_transport_uri = AsyncMock(
            side_effect=[
                UpnpConnectionError(raw_err),
                UpnpConnectionError(raw_err),
            ]
        )

        with (
            patch("backend.dlna.session.transport.asyncio.sleep", new_callable=AsyncMock) as m_sleep,
            self.assertRaises(RuntimeError) as ctx,
        ):
            asyncio.run(
                execute_session_cast(
                    session,
                    "http://192.168.31.240:8000/v.mp4",
                    "Test Video",
                    mime_type="video/mp4",
                )
            )

        self.assertEqual(dmr.async_set_transport_uri.await_count, 2)
        m_sleep.assert_awaited_once_with(0.25)
        dmr.async_play.assert_not_awaited()
        self.assertIn("投屏设备", str(ctx.exception))
        self.assertNotIn("ClientOSError", str(ctx.exception))

    def test_set_transport_uri_retries_on_oserror_and_timeout(self) -> None:
        for err in (ConnectionResetError(64, "reset"), asyncio.TimeoutError()):
            session, dmr = self._make_session()
            dmr.async_set_transport_uri = AsyncMock(side_effect=[err, None])
            with patch("backend.dlna.session.transport.asyncio.sleep", new_callable=AsyncMock) as m_sleep:
                asyncio.run(
                    execute_session_cast(
                        session,
                        "http://192.168.31.240:8000/v.mp4",
                        "Test Video",
                        mime_type="video/mp4",
                    )
                )
            self.assertEqual(dmr.async_set_transport_uri.await_count, 2)
            m_sleep.assert_awaited_once_with(0.25)

    def test_poll_session_once_masks_raw_upnp_connection_error(self) -> None:
        session, dmr = self._make_session()
        dmr.async_update = AsyncMock(
            side_effect=UpnpConnectionError("ClientOSError(22, '指定的网络名不再可用。', None, 64, None)")
        )
        asyncio.run(poll_session_once(session))
        self.assertFalse(session.connected)
        self.assertIsNotNone(session.last_error)
        self.assertIn("投屏设备", session.last_error or "")
        self.assertNotIn("ClientOSError", session.last_error or "")

    def test_normalize_resume_position_and_resume_pending_guards_history(self) -> None:
        self.assertEqual(normalize_resume_position(0.0, 3600.0), 0.0)
        self.assertEqual(normalize_resume_position(4.9, 3600.0), 0.0)
        self.assertEqual(normalize_resume_position(120.0, 3600.0), 120.0)
        self.assertEqual(normalize_resume_position(3420.0, 3600.0), 0.0)
        self.assertEqual(normalize_resume_position(980.0, 1000.0), 0.0)
        self.assertEqual(normalize_resume_position(120.0, 0.0), 120.0)

        async def _run() -> None:
            session, dmr = self._make_session()
            session.media.url = "http://192.168.31.240:8000/v.mp4"
            session.dmr = dmr
            dmr.transport_state = "PLAYING"
            dmr.media_position = 3.0
            dmr.async_update = AsyncMock(return_value=None)
            blocker = asyncio.Event()
            session.resume_task = asyncio.create_task(blocker.wait())
            try:
                with patch("backend.dlna.session.transport.state_store.update_history_progress") as m_save:
                    await poll_session_once(session)
                    m_save.assert_not_called()
            finally:
                blocker.set()
                await session.resume_task

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
