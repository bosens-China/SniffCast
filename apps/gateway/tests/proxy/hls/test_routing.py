"""Proxy client selection and HLS route failover."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from backend.network.cache import RouteDecision
from backend.proxy.manager import ProxyManager
from tests.proxy.hls.upstream import (
    MASTER_M3U8,
    VARIANT_M3U8,
)


class TestProxyManagerRouting(unittest.TestCase):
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

            with patch("backend.proxy.manager.select_http_route", side_effect=fake_route) as m_sel:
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

    def test_inspect_hls_route_failover_and_manifest_text(self) -> None:
        async def _run() -> None:
            import httpx

            mgr = ProxyManager()
            routes = iter(
                [
                    RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="direct_cached"),
                    RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="proxy_fallback",
                    ),
                ]
            )
            calls: list[str | None] = []

            async def fake_fetch_text(
                url: str,
                headers: dict[str, str],
                *,
                timeout: float | None = None,
                proxy_url: str | None = None,
            ) -> tuple[str, str, int]:
                calls.append(proxy_url)
                if proxy_url is None:
                    req = httpx.Request("GET", url)
                    resp = httpx.Response(403, request=req)
                    raise httpx.HTTPStatusError("403 Forbidden", request=req, response=resp)
                if url.endswith("master.m3u8"):
                    return MASTER_M3U8, url, 200
                return VARIANT_M3U8, url, 200

            with (
                patch("backend.proxy.handlers.m3u8.select_http_route", side_effect=lambda *a, **kw: next(routes)),
                patch("backend.proxy.handlers.m3u8.invalidate_http_route", return_value=1) as m_inv,
                patch.object(mgr, "fetch_text", side_effect=fake_fetch_text),
            ):
                info = await mgr.inspect_hls("https://cdn.example.com/hls/master.m3u8")

            m_inv.assert_called_once()
            self.assertEqual(calls[0], None)
            self.assertEqual(calls[1], "http://127.0.0.1:7890")
            self.assertTrue(info["is_master"])
            self.assertTrue(info["has_separate_audio"])
            self.assertIn("#EXT-X-MEDIA:TYPE=AUDIO", info["manifest_text"])

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
