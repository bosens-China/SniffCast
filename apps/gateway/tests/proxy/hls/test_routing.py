"""Proxy client selection and HLS route failover."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from backend.network.cache import RouteDecision
from backend.proxy.manager import ProxyManager
from backend.sniff.models import SsrfBlockedError
from tests.proxy.client import proxy_test_client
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

    def test_ssrf_blocks_loopback_private_and_302_redirect_by_default(self) -> None:
        mgr = ProxyManager()
        with proxy_test_client(mgr) as client:
            for blocked_url in (
                "http://127.0.0.1:8000/api/logs",
                "http://localhost:8090/stream",
                "http://192.168.1.1/index.m3u8",
            ):
                r_cast = client.post("/api/cast/proxy", json={"url": blocked_url, "format": "hls"})
                self.assertEqual(r_cast.status_code, 400, blocked_url)

                r_get = client.get("/api/proxy/inspect-hls", params={"url": blocked_url})
                self.assertEqual(r_get.status_code, 400, blocked_url)

                r_post = client.post("/api/proxy/inspect-hls", json={"url": blocked_url})
                self.assertEqual(r_post.status_code, 400, blocked_url)

            # 302 redirect from a public URL to 127.0.0.1 must be blocked with 400
            seen_urls: list[str] = []

            def redirect_handler(request: httpx.Request) -> httpx.Response:
                seen_urls.append(str(request.url))
                if str(request.url) == "https://public.example.com/start.m3u8":
                    return httpx.Response(302, headers={"Location": "http://127.0.0.1:8000/api/logs"})
                return httpx.Response(200, text="SECRET_LOG")

            def _mock_client(*_a, **_kw) -> httpx.AsyncClient:
                return httpx.AsyncClient(transport=httpx.MockTransport(redirect_handler), follow_redirects=False)

            direct_route = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="test")
            with (
                patch("backend.proxy.routes.validate_public_http_url_async", new=AsyncMock(return_value="https://public.example.com/start.m3u8")),
                patch("backend.proxy.handlers.m3u8.select_http_route", new=AsyncMock(return_value=direct_route)),
                patch.object(mgr, "_build_client", side_effect=_mock_client),
            ):
                r_redir = client.get("/api/proxy/inspect-hls", params={"url": "https://public.example.com/start.m3u8"})
            self.assertEqual(r_redir.status_code, 400)
            self.assertEqual(seen_urls, ["https://public.example.com/start.m3u8"])

        async def _verify_direct_redirect_ssrf() -> None:
            mgr2 = ProxyManager()
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda _req: httpx.Response(302, headers={"Location": "http://127.0.0.1:8000/api/logs"})
                ),
                follow_redirects=False,
            ) as http_client:
                with self.assertRaises(SsrfBlockedError):
                    await mgr2._send_with_redirects(http_client, "GET", "https://public.example.com/a.m3u8", {})

        asyncio.run(_verify_direct_redirect_ssrf())

    def test_redirect_strips_cookie_and_authorization_on_origin_change_or_downgrade(self) -> None:
        async def _run() -> None:
            mgr = ProxyManager()

            async def _trace(start_url: str, target_url: str, headers: dict[str, str]) -> dict[str, str]:
                captured: list[dict[str, str]] = []

                def handler(request: httpx.Request) -> httpx.Response:
                    captured.append({k.lower(): v for k, v in request.headers.items()})
                    if len(captured) == 1:
                        return httpx.Response(302, headers={"Location": target_url})
                    return httpx.Response(200, text="ok")

                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(handler), follow_redirects=False
                ) as http_client:
                    with patch(
                        "backend.proxy.manager.validate_public_http_url_async",
                        new=AsyncMock(side_effect=lambda u, **_: u),
                    ):
                        resp = await mgr._send_with_redirects(http_client, "GET", start_url, headers)
                        self.assertEqual(resp.status_code, 200)
                return captured[1]

            orig_headers = {
                "Cookie": "sid=secret",
                "Authorization": "Bearer topsecret",
                "Referer": "https://origin.example.com/watch",
                "User-Agent": "TestAgent/1.0",
            }

            # 1) Same origin (explicit :443 matches default https) -> retains Cookie & Authorization
            same = await _trace(
                "https://origin.example.com/a.m3u8",
                "https://origin.example.com:443/b.m3u8",
                orig_headers,
            )
            self.assertEqual(same.get("cookie"), "sid=secret")
            self.assertEqual(same.get("authorization"), "Bearer topsecret")

            # 2) Cross-host redirect -> strips Cookie & Authorization (case-insensitively), keeps Referer/UA
            mixed_case = {
                "cookie": "sid=secret",
                "aUtHoRiZaTiOn": "Bearer topsecret",
                "Referer": "https://origin.example.com/watch",
                "User-Agent": "TestAgent/1.0",
            }
            cross_host = await _trace(
                "https://origin.example.com/a.m3u8",
                "https://cdn.other.example/b.m3u8",
                mixed_case,
            )
            self.assertNotIn("cookie", cross_host)
            self.assertNotIn("authorization", cross_host)
            self.assertEqual(cross_host.get("referer"), "https://origin.example.com/watch")
            self.assertEqual(cross_host.get("user-agent"), "TestAgent/1.0")
            # Caller headers dict must not be mutated
            self.assertIn("cookie", mixed_case)

            # 3) HTTPS -> HTTP downgrade on same host -> strips Cookie & Authorization
            downgrade = await _trace(
                "https://origin.example.com/a.m3u8",
                "http://origin.example.com/b.m3u8",
                orig_headers,
            )
            self.assertNotIn("cookie", downgrade)
            self.assertNotIn("authorization", downgrade)

            # 4) Port change -> strips Cookie & Authorization
            diff_port = await _trace(
                "https://origin.example.com:8443/a.m3u8",
                "https://origin.example.com:9443/b.m3u8",
                orig_headers,
            )
            self.assertNotIn("cookie", diff_port)
            self.assertNotIn("authorization", diff_port)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
