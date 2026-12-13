"""Unit tests for network_router, proxy_hls routing, magnet env stripping, DIDL duration, and elapsed fallback."""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend import main, network_router
from backend.dlna_controller import (
    DLNAController,
    PlaybackMedia,
    _format_didl_duration,
    inject_duration_into_didl,
    inject_subtitle_into_didl,
)
from backend.magnet_engine import MagnetEngine
from backend.network_router import (
    RouteDecision,
    clear_route_cache,
    normalize_proxy_server,
    select_http_route,
)
from backend.proxy_hls import ProxyManager


class TestNetworkRouterHelpers(unittest.TestCase):
    def setUp(self) -> None:
        clear_route_cache()

    def tearDown(self) -> None:
        clear_route_cache()

    def test_normalize_proxy_server_formats(self) -> None:
        self.assertEqual(normalize_proxy_server("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(normalize_proxy_server("http://127.0.0.1:12450"), "http://127.0.0.1:12450")
        self.assertEqual(
            normalize_proxy_server("http=127.0.0.1:7890;https=127.0.0.1:7891"),
            "http://127.0.0.1:7890",
        )
        self.assertEqual(
            normalize_proxy_server("https=127.0.0.1:7891"),
            "http://127.0.0.1:7891",
        )
        # IPv6 hosts are properly bracketed
        self.assertEqual(normalize_proxy_server("http://[::1]:7890"), "http://[::1]:7890")
        self.assertEqual(normalize_proxy_server("[::1]:7890"), "http://[::1]:7890")
        self.assertEqual(normalize_proxy_server("http=[::1]:7890"), "http://[::1]:7890")
        # SOCKS schemes are rejected cleanly (no socksio / FFmpeg -http_proxy incompatible)
        self.assertIsNone(normalize_proxy_server("socks=127.0.0.1:1080"))
        self.assertIsNone(normalize_proxy_server("socks5://127.0.0.1:1080"))
        self.assertIsNone(normalize_proxy_server("socks4://127.0.0.1:1080"))
        self.assertIsNone(normalize_proxy_server(""))
        self.assertIsNone(normalize_proxy_server("invalid-without-port"))

    def test_discover_system_proxy_respects_disabled_windows_proxy(self) -> None:
        with (
            patch.object(network_router, "_read_windows_system_proxy", return_value=(True, None)),
            patch("backend.network_router.sys.platform", "win32"),
        ):
            self.assertIsNone(network_router.discover_system_proxy())

        with (
            patch.object(
                network_router,
                "_read_windows_system_proxy",
                return_value=(True, "http://127.0.0.1:7890"),
            ),
            patch("backend.network_router.sys.platform", "win32"),
        ):
            self.assertEqual(network_router.discover_system_proxy(), "http://127.0.0.1:7890")


class TestSelectHttpRoute(unittest.TestCase):
    def setUp(self) -> None:
        clear_route_cache()

    def tearDown(self) -> None:
        clear_route_cache()

    def test_local_lan_instant_direct(self) -> None:
        with patch.object(network_router, "discover_system_proxy") as mock_disc:
            decision = asyncio.run(select_http_route("http://192.168.31.240:8000/media.mp4"))
            self.assertFalse(decision.use_proxy)
            self.assertIsNone(decision.proxy_url)
            self.assertEqual(decision.route, "direct")
            self.assertEqual(decision.reason, "local_or_lan")
            mock_disc.assert_not_called()

    def test_direct_only_when_no_system_proxy(self) -> None:
        with (
            patch.object(network_router, "discover_system_proxy", return_value=None),
            patch.object(network_router, "_probe_http_path", new_callable=AsyncMock) as mock_probe,
        ):
            decision = asyncio.run(select_http_route("https://cdn.example.com/v.m3u8", prefer_direct=True))
            self.assertFalse(decision.use_proxy)
            self.assertIsNone(decision.proxy_url)
            self.assertEqual(decision.route, "direct")
            self.assertEqual(decision.reason, "no_system_proxy")
            mock_probe.assert_not_called()

    def test_unreachable_system_proxy_falls_back_direct(self) -> None:
        with (
            patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:19999"),
            patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=False),
            patch.object(network_router, "_probe_http_path", new_callable=AsyncMock) as mock_probe,
        ):
            decision = asyncio.run(select_http_route("https://cdn.example.com/v.m3u8"))
            self.assertFalse(decision.use_proxy)
            self.assertEqual(decision.reason, "system_proxy_unreachable")
            mock_probe.assert_not_called()

    def test_prefer_direct_win_when_direct_fast(self) -> None:
        async def fake_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
            if proxy_url is None:
                return True, 250.0, 206
            return True, 180.0, 206

        with (
            patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
            patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
            patch.object(network_router, "_probe_http_path", side_effect=fake_probe),
        ):
            decision = asyncio.run(select_http_route("https://cn-cdn.example.com/seg.ts", prefer_direct=True))
            self.assertFalse(decision.use_proxy)
            self.assertIsNone(decision.proxy_url)
            self.assertEqual(decision.route, "direct")
            self.assertEqual(decision.direct_ms, 250.0)
            self.assertEqual(decision.proxy_ms, 180.0)

    def test_prefer_direct_403_falls_back_to_proxy(self) -> None:
        async def fake_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
            if proxy_url is None:
                return False, None, 403
            return True, 140.0, 206

        with (
            patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
            patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
            patch.object(network_router, "_probe_http_path", side_effect=fake_probe),
        ):
            decision = asyncio.run(select_http_route("https://blocked.example.com/index.m3u8", prefer_direct=True))
            self.assertTrue(decision.use_proxy)
            self.assertEqual(decision.proxy_url, "http://127.0.0.1:7890")
            self.assertEqual(decision.route, "proxy")
            self.assertIn("403", decision.reason)

    def test_prefer_direct_switches_to_proxy_when_direct_dramatically_slower(self) -> None:
        async def fake_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
            if proxy_url is None:
                return True, 1600.0, 206
            return True, 200.0, 206

        with (
            patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
            patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
            patch.object(network_router, "_probe_http_path", side_effect=fake_probe),
        ):
            decision = asyncio.run(select_http_route("https://slow.example.com/video.mp4", prefer_direct=True))
            self.assertTrue(decision.use_proxy)
            self.assertEqual(decision.route, "proxy")
            self.assertEqual(decision.reason, "proxy_significantly_faster")

    def test_youtube_race_picks_fastest_and_caches_per_host(self) -> None:
        call_count = 0

        async def fake_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
            nonlocal call_count
            call_count += 1
            if proxy_url is None:
                return True, 420.0, 204
            return True, 95.0, 204

        with (
            patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
            patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
            patch.object(network_router, "_probe_http_path", side_effect=fake_probe),
        ):
            d1 = asyncio.run(
                select_http_route("https://www.youtube.com/generate_204", prefer_direct=False)
            )
            self.assertTrue(d1.use_proxy)
            self.assertEqual(d1.proxy_url, "http://127.0.0.1:7890")
            self.assertEqual(d1.reason, "proxy_faster")
            self.assertEqual(call_count, 2)

            # Second call hits cache -> zero new probes
            d2 = asyncio.run(
                select_http_route("https://www.youtube.com/watch?v=123", prefer_direct=False)
            )
            self.assertEqual(d2, d1)
            self.assertEqual(call_count, 2)

    def test_cache_key_separates_sys_proxy_and_deduplicates_inflight(self) -> None:
        async def _run() -> None:
            probe_calls = 0

            async def slow_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
                nonlocal probe_calls
                probe_calls += 1
                if proxy_url is None:
                    await asyncio.sleep(0.08)
                    return True, 120.0, 204
                await asyncio.sleep(0.02)
                return True, 60.0, 204

            with (
                patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
                patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
                patch.object(network_router, "_probe_http_path", side_effect=slow_probe),
            ):
                results = await asyncio.gather(
                    *(select_http_route("https://dedup.example.com/v", prefer_direct=False) for _ in range(5))
                )
                self.assertEqual(len(results), 5)
                self.assertEqual(probe_calls, 2)  # Only 1 race (direct + proxy) across 5 concurrent callers

            # Changing system proxy URL produces a fresh cache key instead of returning stale decision
            with (
                patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7891"),
                patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
                patch.object(network_router, "_probe_http_path", side_effect=slow_probe),
            ):
                d_new = await select_http_route("https://dedup.example.com/v", prefer_direct=False)
                self.assertEqual(d_new.proxy_url, "http://127.0.0.1:7891")
                self.assertEqual(probe_calls, 4)

        asyncio.run(_run())

    def test_true_fastest_wins_cancels_slow_loser_immediately(self) -> None:
        async def _run() -> None:
            direct_cancelled = False
            proxy_cancelled = False

            async def yt_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
                nonlocal direct_cancelled
                if proxy_url is None:
                    try:
                        await asyncio.sleep(5.0)
                        return True, 5000.0, 204
                    except asyncio.CancelledError:
                        direct_cancelled = True
                        raise
                await asyncio.sleep(0.02)
                return True, 20.0, 204

            with (
                patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
                patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
                patch.object(network_router, "_probe_http_path", side_effect=yt_probe),
            ):
                t0 = time.monotonic()
                d_yt = await select_http_route("https://yt-fast.example.com/generate_204", prefer_direct=False)
                elapsed = time.monotonic() - t0
                self.assertTrue(d_yt.use_proxy)
                self.assertTrue(direct_cancelled)
                self.assertLess(elapsed, 0.5)

            async def web_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
                nonlocal proxy_cancelled
                if proxy_url is not None:
                    try:
                        await asyncio.sleep(5.0)
                        return True, 5000.0, 206
                    except asyncio.CancelledError:
                        proxy_cancelled = True
                        raise
                await asyncio.sleep(0.02)
                return True, 25.0, 206

            with (
                patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
                patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
                patch.object(network_router, "_probe_http_path", side_effect=web_probe),
            ):
                t0 = time.monotonic()
                d_web = await select_http_route("https://web-fast.example.com/seg.ts", prefer_direct=True)
                elapsed = time.monotonic() - t0
                self.assertFalse(d_web.use_proxy)
                self.assertTrue(proxy_cancelled)
                self.assertLess(elapsed, 0.5)

        asyncio.run(_run())


class TestProxyManagerRoutingAndMagnetEnv(unittest.TestCase):
    def test_proxy_manager_clients_disable_trust_env_and_cache_proxy_client(self) -> None:
        async def _run() -> None:
            mgr = ProxyManager()
            pub_client = mgr._get_pooled_client("https://cdn.example.com/a.ts")
            self.assertFalse(pub_client._trust_env)

            built_client = mgr._build_client("https://cdn.example.com/a.m3u8")
            self.assertFalse(built_client._trust_env)
            await built_client.aclose()

            session, _ = mgr.register_stream_session("https://cdn-a.example.com/live.m3u8", format="hls")

            async def fake_route(url: str, *, headers=None, prefer_direct=True):
                if "cdn-b.example.com" in url:
                    return RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="direct_failed_fallback_proxy",
                    )
                return RouteDecision(
                    use_proxy=False,
                    proxy_url=None,
                    route="direct",
                    reason="direct_preferred_fast",
                )

            with patch("backend.proxy_hls.select_http_route", side_effect=fake_route) as m_sel:
                p_manifest = await mgr._resolve_session_proxy(session, "https://cdn-a.example.com/live.m3u8")
                p_segment = await mgr._resolve_session_proxy(session, "https://cdn-b.example.com/seg0.ts")
                self.assertIsNone(p_manifest)
                self.assertEqual(p_segment, "http://127.0.0.1:7890")
                self.assertEqual(m_sel.await_count, 2)

            proxy_client_1 = mgr._get_pooled_client("https://cdn-b.example.com/seg1.ts", proxy_url=p_segment)
            proxy_client_2 = mgr._get_pooled_client("https://cdn-b.example.com/seg2.ts", proxy_url=p_segment)
            self.assertIs(proxy_client_1, proxy_client_2)
            self.assertFalse(proxy_client_1._trust_env)

            await mgr.aclose()
            self.assertEqual(len(mgr._proxy_clients), 0)

        asyncio.run(_run())

    def test_magnet_stream_mux_strips_proxy_env_vars(self) -> None:
        from backend.magnet_engine import MuxSession

        engine = MagnetEngine()
        sess = MuxSession(
            session_id="muxenv",
            info_hash="0" * 40,
            file_index=1,
            mode="external_soft",
            video_local_url="http://127.0.0.1:8090/stream/v.mkv",
        )
        captured_env: dict[str, str] = {}

        async def fake_exec(*args, **kwargs):
            captured_env.update(kwargs.get("env") or {})
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = MagicMock()
            proc.stdout.read = AsyncMock(side_effect=[b"MKV", b""])
            proc.stderr = MagicMock()
            proc.stderr.readline = AsyncMock(return_value=b"")
            proc.wait = AsyncMock(return_value=0)
            return proc

        async def _consume() -> bytes:
            chunks: list[bytes] = []
            async for ch in engine.stream_mux_session(sess):
                chunks.append(ch)
            return b"".join(chunks)

        with (
            patch.dict(
                os.environ,
                {
                    "HTTP_PROXY": "http://127.0.0.1:7890",
                    "HTTPS_PROXY": "http://127.0.0.1:7890",
                    "ALL_PROXY": "socks5://127.0.0.1:7891",
                    "SNIFFCAST_MUX_KEEP": "yes",
                },
                clear=False,
            ),
            patch.object(engine, "build_session_ffmpeg_cmd", return_value=["ffmpeg", "-version"]),
            patch("backend.magnet_engine.asyncio.create_subprocess_exec", side_effect=fake_exec),
        ):
            out = asyncio.run(_consume())

        self.assertEqual(out, b"MKV")
        lower_keys = {k.lower() for k in captured_env}
        self.assertNotIn("http_proxy", lower_keys)
        self.assertNotIn("https_proxy", lower_keys)
        self.assertNotIn("all_proxy", lower_keys)
        self.assertEqual(captured_env.get("SNIFFCAST_MUX_KEEP"), "yes")

    def test_magnet_torrserver_spawn_strips_proxy_env_vars(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_path = Path(tmpdir) / "TorrServer.exe"
            bin_path.write_bytes(b"MZ" + b"\x00" * 32)
            data_dir = Path(tmpdir) / "data"

            engine = MagnetEngine(torrserver_bin=bin_path, data_dir=data_dir)
            fake_proc = MagicMock()
            fake_proc.poll.return_value = None

            alive_calls = [False, True]

            async def fake_alive() -> bool:
                return alive_calls.pop(0) if alive_calls else True

            captured_env: dict[str, str] = {}

            def fake_popen(cmd, **kwargs):
                captured_env.update(kwargs.get("env") or {})
                return fake_proc

            with (
                patch.dict(
                    os.environ,
                    {
                        "HTTP_PROXY": "http://127.0.0.1:7890",
                        "HTTPS_PROXY": "http://127.0.0.1:7890",
                        "ALL_PROXY": "socks5://127.0.0.1:7891",
                        "http_proxy": "http://127.0.0.1:7890",
                        "https_proxy": "http://127.0.0.1:7890",
                        "all_proxy": "socks5://127.0.0.1:7891",
                        "SNIFFCAST_KEEP_ME": "1",
                    },
                    clear=False,
                ),
                patch.object(engine, "_is_torrserver_alive", side_effect=fake_alive),
                patch.object(engine, "configure_ram_cache", new_callable=AsyncMock),
                patch("backend.magnet_engine.subprocess.Popen", side_effect=fake_popen),
            ):
                asyncio.run(engine.start())

            lower_keys = {k.lower() for k in captured_env}
            self.assertNotIn("http_proxy", lower_keys)
            self.assertNotIn("https_proxy", lower_keys)
            self.assertNotIn("all_proxy", lower_keys)
            self.assertEqual(captured_env.get("SNIFFCAST_KEEP_ME"), "1")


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

        with patch("backend.dlna_controller.state_store.upsert_history"):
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
            patch("backend.dlna_controller.asyncio.sleep", new_callable=AsyncMock),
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
            asyncio.run(main.get_logs(fake_lan_req, lines=20))
        self.assertEqual(ctx.exception.status_code, 403)

        fake_local_req = MagicMock()
        fake_local_req.client = MagicMock(host="127.0.0.1")
        local_res = asyncio.run(main.get_logs(fake_local_req, lines=20))
        self.assertIn("lines", local_res)


if __name__ == "__main__":
    unittest.main()
