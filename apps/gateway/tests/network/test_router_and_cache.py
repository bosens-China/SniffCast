"""Unit tests for dual-path network router, system proxy discovery, and 24h persistent route cache."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend.network import cache as route_cache, router as network_router, system_proxy
from backend.network.cache import RouteDecision, clear_route_cache
from backend.network.router import select_http_route
from backend.network.system_proxy import normalize_proxy_server
from backend.proxy.manager import ProxyManager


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
            patch.object(system_proxy, "_read_configured_proxy", return_value=None),
            patch.object(system_proxy, "_read_windows_system_proxy", return_value=(True, None)),
            patch("backend.network.system_proxy.sys.platform", "win32"),
        ):
            self.assertIsNone(system_proxy.discover_system_proxy())

        with (
            patch.object(system_proxy, "_read_configured_proxy", return_value=None),
            patch.object(
                system_proxy,
                "_read_windows_system_proxy",
                return_value=(True, "http://127.0.0.1:7890"),
            ),
            patch("backend.network.system_proxy.sys.platform", "win32"),
        ):
            self.assertEqual(system_proxy.discover_system_proxy(), "http://127.0.0.1:7890")

    def test_discover_system_proxy_prefers_configured_proxy_url(self) -> None:
        from backend.core.config import AppConfig, config_manager

        with (
            patch.object(config_manager, "_config", AppConfig(proxy_url="127.0.0.1:10809")),
            patch.object(system_proxy, "_read_windows_system_proxy", return_value=(True, None)) as m_win,
        ):
            self.assertEqual(system_proxy.discover_system_proxy(), "http://127.0.0.1:10809")
            m_win.assert_not_called()

        # Unsupported or blank proxy_url falls through to OS system proxy
        with (
            patch.object(config_manager, "_config", AppConfig(proxy_url="socks5://127.0.0.1:1080")),
            patch.object(
                system_proxy,
                "_read_windows_system_proxy",
                return_value=(True, "http://127.0.0.1:7890"),
            ),
            patch("backend.network.system_proxy.sys.platform", "win32"),
        ):
            self.assertEqual(system_proxy.discover_system_proxy(), "http://127.0.0.1:7890")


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

    def test_persistent_24h_disk_cache_and_invalidation(self) -> None:
        self.assertEqual(network_router.DEFAULT_CACHE_TTL_SEC, 86400.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "route_cache.json"
            route_cache.configure_route_cache_file(cache_file)
            try:
                probe_calls = 0
                direct_healthy = True

                async def fake_probe(url: str, *, headers=None, proxy_url=None, timeout=2.5):
                    nonlocal probe_calls
                    probe_calls += 1
                    if proxy_url is None:
                        if direct_healthy:
                            return True, 120.0, 206
                        return False, None, 403
                    return True, 180.0, 206

                with (
                    patch.object(network_router, "discover_system_proxy", return_value="http://127.0.0.1:7890"),
                    patch.object(network_router, "is_proxy_reachable", new_callable=AsyncMock, return_value=True),
                    patch.object(network_router, "_probe_http_path", side_effect=fake_probe),
                ):
                    d1 = asyncio.run(
                        select_http_route("https://oss.douyinbit.com/m3u8/ep1.m3u8", prefer_direct=True)
                    )
                    self.assertEqual(d1.route, "direct")
                    self.assertTrue(cache_file.exists())
                    first_race_calls = probe_calls
                    self.assertGreaterEqual(first_race_calls, 1)

                    # Simulate gateway restart: clear memory and re-point at persisted JSON file
                    clear_route_cache()
                    route_cache.configure_route_cache_file(cache_file)

                    d_restored = asyncio.run(
                        select_http_route("https://oss.douyinbit.com/m3u8/ep2.m3u8", prefer_direct=True)
                    )
                    self.assertEqual(d_restored.route, "direct")
                    # Zero new probes because 24h persisted disk cache hit!
                    self.assertEqual(probe_calls, first_race_calls)

                    # Now upstream starts failing on direct route -> invalidate forces immediate re-probe
                    direct_healthy = False
                    removed = route_cache.invalidate_http_route("https://oss.douyinbit.com/m3u8/ep2.m3u8")
                    self.assertEqual(removed, 1)

                    d_reprobed = asyncio.run(
                        select_http_route("https://oss.douyinbit.com/m3u8/ep2.m3u8", prefer_direct=True)
                    )
                    self.assertEqual(d_reprobed.route, "proxy")
                    self.assertEqual(d_reprobed.proxy_url, "http://127.0.0.1:7890")
                    self.assertGreater(probe_calls, first_race_calls)
            finally:
                route_cache.configure_route_cache_file(route_cache.DEFAULT_ROUTE_CACHE_FILE)
                clear_route_cache()

    def test_proxy_m3u8_auto_invalidates_cached_route_and_retries_on_403(self) -> None:
        async def _run() -> None:
            mgr = ProxyManager()
            try:
                session, _ = mgr.register_stream_session(
                    "https://v.gsuus.com/play/av28vDXa/index.m3u8",
                    format="hls",
                )
                fetch_proxies: list[str | None] = []

                async def fake_fetch_text(url: str, headers: dict[str, str], *, timeout=None, proxy_url=None):
                    fetch_proxies.append(proxy_url)
                    if proxy_url is None:
                        req = MagicMock()
                        resp = MagicMock()
                        resp.status_code = 403
                        resp.text = "Forbidden direct"
                        import httpx as _httpx

                        raise _httpx.HTTPStatusError("403", request=req, response=resp)
                    return "#EXTM3U\n#EXTINF:2.0,\nplist0.ts\n#EXT-X-ENDLIST\n", url, 200

                route_decisions = [
                    RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="cached_direct"),
                    RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="direct_failed_http_403_fallback_proxy",
                    ),
                ]

                with (
                    patch.object(mgr, "fetch_text", side_effect=fake_fetch_text),
                    patch("backend.proxy.manager.select_http_route", new_callable=AsyncMock, side_effect=route_decisions),
                    patch("backend.proxy.handlers.m3u8.invalidate_http_route", return_value=1) as m_inv,
                ):
                    rewritten, _ = await mgr.fetch_and_rewrite_m3u8(
                        session,
                        session.upstream_url,
                        proxy_base_url="http://192.168.31.240:8000",
                    )
                    self.assertEqual(fetch_proxies, [None, "http://127.0.0.1:7890"])
                    m_inv.assert_called_once_with(session.upstream_url, prefer_direct=True)
                    self.assertIn("/proxy/", rewritten)
            finally:
                await mgr.aclose()

        asyncio.run(_run())



if __name__ == "__main__":
    unittest.main()
