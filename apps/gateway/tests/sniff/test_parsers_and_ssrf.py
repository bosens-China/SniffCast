"""Unit tests for SSRF validation, URL classification, magnet/HLS parsers, redaction, and cookies.txt."""

from __future__ import annotations

import asyncio
import socket
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from backend.sniff.models import (
    SSRF_ERROR_MESSAGE,
    SsrfBlockedError,
    classify_input_url,
    is_private_or_local_ip,
    is_youtube_auth_error,
    validate_public_http_url,
)
from backend.sniff.providers.auth import BrowserAuthManager, format_netscape_cookies
from backend.sniff.providers.chrome import PlaywrightChromeProvider
from backend.sniff.providers.dom import PRIVATE_LITERAL_URL_RE, PageSsrfGuard, collect_page_frames_context
from backend.sniff.providers.helpers import (
    dedupe_magnets,
    extract_magnets_from_text,
    merge_sniffed_media,
    parse_m3u8_manifest,
    parse_magnet_uri,
    redact_public_headers,
    should_capture_media_request,
)


class SsrfAndClassificationTests(unittest.TestCase):
    def test_private_and_local_ips_blocked(self) -> None:
        for ip in ("127.0.0.1", "10.0.0.5", "172.16.1.2", "192.168.1.1", "169.254.169.254", "::1", "fe80::1", "fc00::1"):
            self.assertTrue(is_private_or_local_ip(ip), ip)
        for ip in ("8.8.8.8", "1.1.1.1", "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"):
            self.assertFalse(is_private_or_local_ip(ip), ip)

    def test_validate_public_http_url_blocks_literal_private_hosts(self) -> None:
        for bad in (
            "http://127.0.0.1:8000/",
            "http://localhost/admin",
            "http://192.168.1.1/login",
            "http://10.0.0.1/status",
            "http://172.20.0.1/",
            "http://169.254.169.254/latest/meta-data/",
            "http://198.18.0.83/fake-ip-literal",
            "http://[::1]:8000/",
        ):
            with self.assertRaises(SsrfBlockedError) as ctx:
                validate_public_http_url(bad)
            self.assertEqual(str(ctx.exception), SSRF_ERROR_MESSAGE)

        # allow_local_urls escape hatch for local test servers
        self.assertEqual(
            validate_public_http_url("http://127.0.0.1:9999/test.html", allow_local_urls=True),
            "http://127.0.0.1:9999/test.html",
        )

    def test_validate_public_http_url_blocks_dns_resolving_to_private_ip(self) -> None:
        fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.10", 80))]
        with patch("backend.sniff.models.socket.getaddrinfo", return_value=fake_addrinfo):
            with self.assertRaises(SsrfBlockedError):
                validate_public_http_url("http://rebind.example.com/video")

        public_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with patch("backend.sniff.models.socket.getaddrinfo", return_value=public_addrinfo):
            self.assertEqual(
                validate_public_http_url("https://example.com/watch"),
                "https://example.com/watch",
            )

        # Clash/Surge/Mihomo TUN Fake-IP (198.18.0.0/15) allowed for DNS-resolved public hostnames
        fake_ip_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.83", 443))]
        with patch("backend.sniff.models.socket.getaddrinfo", return_value=fake_ip_addrinfo):
            self.assertEqual(
                validate_public_http_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            )
        # Literal 198.18.x.x IP remains blocked
        self.assertTrue(is_private_or_local_ip("198.18.0.83", allow_fake_ip_tun=False))
        self.assertFalse(is_private_or_local_ip("198.18.0.83", allow_fake_ip_tun=True))

    def test_classify_input_url(self) -> None:
        self.assertEqual(classify_input_url("magnet:?xt=urn:btih:" + "a" * 40), "magnet")
        self.assertEqual(classify_input_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "youtube")
        self.assertEqual(classify_input_url("https://youtu.be/dQw4w9WgXcQ"), "youtube")
        self.assertEqual(classify_input_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ", force_browser=True), "webpage")
        self.assertEqual(classify_input_url("https://cdn.example.com/live/master.m3u8?token=1"), "direct_media")
        self.assertEqual(classify_input_url("https://cdn.example.com/movie.mp4"), "direct_media")
        self.assertEqual(classify_input_url("https://cdn.example.com/movie.mp4", force_browser=True), "webpage")
        self.assertEqual(classify_input_url("https://example.com/video/123"), "webpage")

    def test_youtube_auth_error_detection(self) -> None:
        self.assertTrue(is_youtube_auth_error("Sign in to confirm you’re not a bot"))
        self.assertTrue(is_youtube_auth_error("Sign in to confirm your age"))
        self.assertFalse(is_youtube_auth_error("HTTP Error 500: Internal Server Error"))


class ParserAndRedactionTests(unittest.TestCase):
    def test_parse_and_dedupe_magnets(self) -> None:
        h40 = "0123456789abcdef0123456789abcdef01234567"
        m1 = parse_magnet_uri(f"magnet:?xt=urn:btih:{h40}", source="page")
        m2 = parse_magnet_uri(
            f"magnet:?xt=urn:btih:{h40}&dn=Sample.Movie.2025.1080p&xl=2147483648&tr=udp://t.example:80",
            source="manual",
        )
        assert m1 is not None and m2 is not None
        self.assertEqual(m2["id"], f"mag_{h40.upper()}")
        self.assertEqual(m2["displayName"], "Sample.Movie.2025.1080p")
        self.assertEqual(m2["sizeText"], "2.0 GB")
        merged = dedupe_magnets([m1, m2])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["displayName"], "Sample.Movie.2025.1080p")
        self.assertEqual(merged[0]["sizeText"], "2.0 GB")

        h32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
        found = extract_magnets_from_text(f"Check magnet:?xt=urn:btih:{h32}&dn=Clip%20%5B4.5GB%5D.")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["infoHash"], h32)
        self.assertEqual(found[0]["sizeText"], "4.5 GB")

    def test_parse_m3u8_master_and_ad_media(self) -> None:
        master = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=1200000,RESOLUTION=1280x720
720p/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4500000,RESOLUTION=1920x1080
1080p/index.m3u8
"""
        parsed = parse_m3u8_manifest(master, "https://cdn.example.com/video/master.m3u8")
        self.assertEqual(parsed["kind"], "master")
        self.assertEqual(len(parsed["variants"]), 2)
        self.assertEqual(parsed["variants"][0]["height"], 1080)
        self.assertEqual(parsed["variants"][0]["url"], "https://cdn.example.com/video/1080p/index.m3u8")

        short_ad = "#EXTM3U\n#EXTINF:10.0,\nad1.ts\n#EXTINF:5.0,\nad2.ts\n#EXT-X-ENDLIST\n"
        ad_info = parse_m3u8_manifest(short_ad, "https://cdn.example.com/ad.m3u8")
        self.assertTrue(ad_info["isLikelyAd"])

        short_live = "#EXTM3U\n#EXTINF:6.0,\nlive1.ts\n#EXTINF:6.0,\nlive2.ts\n#EXTINF:6.0,\nlive3.ts\n"
        live_info = parse_m3u8_manifest(short_live, "https://cdn.example.com/live.m3u8")
        self.assertTrue(live_info["isLive"])
        self.assertFalse(live_info["isLikelyAd"])

        feature = "#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"k.key\"\n#EXTINF:20.0,\ns1.ts\n#EXTINF:25.0,\ns2.ts\n#EXT-X-ENDLIST\n"
        feat_info = parse_m3u8_manifest(feature, "https://cdn.example.com/movie.m3u8")
        self.assertFalse(feat_info["isLikelyAd"])
        self.assertTrue(feat_info["isEncrypted"])
        self.assertEqual(feat_info["durationSec"], 45)

    def test_should_capture_media_filters_ads_tiny_videos_and_yt_chunks(self) -> None:
        ok, _, _, reason = should_capture_media_request(
            "https://pubads.g.doubleclick.net/video.m3u8", status_code=200
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "ad_host")

        ok, _, _, reason = should_capture_media_request(
            "https://rr1.googlevideo.com/videoplayback?id=1", content_type="video/mp4", status_code=200
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "youtube_chunk")

        ok, _, _, reason = should_capture_media_request(
            "https://cdn.example.com/bg.mp4", content_type="video/mp4", content_length=200_000, status_code=200
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "below_min_size")

        ok, fmt, size, _ = should_capture_media_request(
            "https://cdn.example.com/movie.mp4",
            content_type="video/mp4",
            content_range="bytes 0-65535/15000000",
            status_code=206,
        )
        self.assertTrue(ok)
        self.assertEqual(fmt, "mp4")
        self.assertEqual(size, 15_000_000)

    def test_redact_public_headers_and_merge_media(self) -> None:
        pub = redact_public_headers(
            {
                "Cookie": "SID=secret_value",
                "Referer": "https://site.example.com/watch",
                "Origin": "https://site.example.com",
                "User-Agent": "TestUA/1.0",
            }
        )
        self.assertNotIn("cookie", pub)
        self.assertNotIn("Cookie", pub)
        self.assertEqual(pub["referer"], "https://site.example.com/watch")
        self.assertEqual(pub["userAgent"], "TestUA/1.0")

        variant_item = {
            "id": "m1",
            "url": "https://cdn.example.com/720p.m3u8",
            "title": "Movie",
            "format": "hls",
            "sourceKind": "direct",
            "hasAntiLeech": False,
            "headers": {},
            "isBlobBacked": False,
            "pageUrl": "https://site.example.com",
            "tabId": 0,
            "detectedAt": 1000,
        }
        master_item = {
            **variant_item,
            "id": "m2",
            "url": "https://cdn.example.com/master.m3u8",
            "variants": [
                {"url": "https://cdn.example.com/1080p.m3u8", "height": 1080},
                {"url": "https://cdn.example.com/720p.m3u8", "height": 720},
            ],
            "detectedAt": 2000,
        }
        merged, kept_id = merge_sniffed_media([variant_item], master_item)
        self.assertEqual(len(merged), 1)
        self.assertEqual(kept_id, "m1")
        self.assertEqual(merged[0]["url"], "https://cdn.example.com/master.m3u8")

    def test_format_netscape_cookies(self) -> None:
        out = format_netscape_cookies(
            [
                {
                    "domain": ".youtube.com",
                    "path": "/",
                    "secure": True,
                    "expires": 1800000000.9,
                    "name": "SID",
                    "value": "abc123",
                },
                {
                    "domain": "example.com",
                    "path": "/app",
                    "secure": False,
                    "expires": -1,
                    "name": "sess",
                    "value": "val\nwith\tchars",
                },
            ]
        )
        self.assertIn("# Netscape HTTP Cookie File", out)
        self.assertIn(".youtube.com\tTRUE\t/\tTRUE\t1800000000\tSID\tabc123", out)
        self.assertIn("example.com\tFALSE\t/app\tFALSE\t0\tsess\tvalwith chars", out)


class PageSsrfGuardTests(unittest.TestCase):
    def test_aborts_all_private_subresources_and_catches_dns_rebinding_and_server_addr(self) -> None:
        async def _run() -> None:
            handlers: dict[str, Any] = {}
            routes: list[tuple[Any, Any]] = []
            page = MagicMock()

            async def _route(pattern: Any, handler: Any) -> None:
                routes.append((pattern, handler))

            page.route = AsyncMock(side_effect=_route)
            page.on = MagicMock(side_effect=lambda ev, fn: handlers.__setitem__(ev, fn))
            page.goto = AsyncMock()

            pending: set[asyncio.Task[Any]] = set()
            guard = PageSsrfGuard(page, pending)
            await guard.install()

            # 1) Literal private route unconditionally aborts any resource type (e.g. fetch/image)
            self.assertEqual(routes[0][0], PRIVATE_LITERAL_URL_RE)
            fake_route = MagicMock()
            fake_route.abort = AsyncMock()
            await routes[0][1](fake_route)
            fake_route.abort.assert_awaited_once_with("blockedbyclient")

            # 2) DNS rebinding on a subresource request triggers guard, routes host, and aborts page
            fake_req = MagicMock(url="https://rebind.example/pixel.png")
            with patch(
                "backend.sniff.providers.dom.validate_public_http_url_async",
                AsyncMock(side_effect=SsrfBlockedError(SSRF_ERROR_MESSAGE)),
            ):
                handlers["request"](fake_req)
                if pending:
                    await asyncio.gather(*list(pending))
            self.assertIsInstance(guard.error, SsrfBlockedError)
            patterns = [p for p, _ in routes]
            self.assertIn("**://rebind.example/**", patterns)
            self.assertIn("**://rebind.example:*/**", patterns)
            page.goto.assert_awaited_with("about:blank", timeout=2000)

            # 3) Response server_addr private IP detection (while allowing TUN Fake-IP 198.18.x.x)
            self.assertIsNotNone(PRIVATE_LITERAL_URL_RE.match("http://198.18.0.83/internal"))
            guard2 = PageSsrfGuard(page, set())
            pub_resp = MagicMock(url="https://cdn.example/video.m3u8")
            pub_resp.server_addr = AsyncMock(return_value={"ipAddress": "93.184.216.34", "port": 443})
            self.assertFalse(await guard2.check_response_server_addr(pub_resp))
            self.assertIsNone(guard2.error)

            tun_resp = MagicMock(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            tun_resp.server_addr = AsyncMock(return_value={"ipAddress": "198.18.0.83", "port": 443})
            self.assertFalse(await guard2.check_response_server_addr(tun_resp))
            self.assertIsNone(guard2.error)

            priv_resp = MagicMock(url="https://rebind2.example/secret")
            priv_resp.server_addr = AsyncMock(return_value={"ipAddress": "10.0.0.8", "port": 80})
            self.assertTrue(await guard2.check_response_server_addr(priv_resp))
            self.assertIsInstance(guard2.error, SsrfBlockedError)

        asyncio.run(_run())


class AuthAndSettleHeuristicTests(unittest.TestCase):
    def test_video_page_with_hidden_password_input_not_flagged_as_auth_required(self) -> None:
        async def _run() -> None:
            def _make_page(url: str, *, video_count: int, has_password: bool) -> MagicMock:
                frame = MagicMock()
                frame.evaluate = AsyncMock(
                    return_value={
                        "frameUrl": url,
                        "title": "Watch",
                        "noReferrer": False,
                        "videoCount": video_count,
                        "hasBlobVideo": video_count > 0,
                        "durationSec": None,
                        "resolution": None,
                        "posterUrl": None,
                        "isDrmSuspected": False,
                        "discovered": [],
                        "perfUrls": [],
                        "magnetHrefs": [],
                        "bodyText": "请登录",
                        "hasPasswordInput": has_password,
                    }
                )
                page = MagicMock(url=url, frames=[frame])
                page.title = AsyncMock(return_value="Watch")
                return page

            video_ctx = await collect_page_frames_context(
                _make_page("https://site.example/play/abc", video_count=1, has_password=True),
                "https://site.example/play/abc",
            )
            self.assertFalse(video_ctx["auth_suspected"])

            login_ctx = await collect_page_frames_context(
                _make_page("https://site.example/login", video_count=1, has_password=True),
                "https://site.example/login",
            )
            self.assertTrue(login_ctx["auth_suspected"])

            no_video_ctx = await collect_page_frames_context(
                _make_page("https://site.example/watch/123", video_count=0, has_password=True),
                "https://site.example/watch/123",
            )
            self.assertTrue(no_video_ctx["auth_suspected"])

        asyncio.run(_run())

    def test_chrome_provider_blob_settle_timeout_default_and_override(self) -> None:
        auth = BrowserAuthManager()
        default_provider = PlaywrightChromeProvider(auth, settle_timeout_sec=4.5)
        self.assertEqual(default_provider._blob_settle_timeout_sec, 9.0)
        custom_provider = PlaywrightChromeProvider(auth, settle_timeout_sec=4.5, blob_settle_timeout_sec=12.0)
        self.assertEqual(custom_provider._blob_settle_timeout_sec, 12.0)


if __name__ == "__main__":
    unittest.main()
