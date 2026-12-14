"""Integration tests for SniffManager job endpoints, cookie redaction, casting, and cancellation."""

from __future__ import annotations

import asyncio
import http.server
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.dlna.controller import get_dlna_controller
from backend.main import app, ws_manager
from backend.proxy.manager import ProxyManager, get_proxy_manager
from backend.sniff.manager import SniffManager, get_sniff_manager
from backend.sniff.models import SSRF_ERROR_MESSAGE
from backend.sniff.providers.auth import BrowserAuthManager
from backend.youtube.models import SelectedStreams, SponsorSegment, YouTubeVideoInfo
from tests.helpers import start_loopback_server


class _FakeChromeProvider:
    def __init__(self, *, hold_forever: bool = False) -> None:
        self.hold_forever = hold_forever
        self.close_count = 0

    async def close_context(self) -> None:
        self.close_count += 1

    async def sniff_page(
        self,
        url: str,
        *,
        on_progress: Any,
        on_media: Any,
        on_dom_context: Any,
        cancel_event: asyncio.Event,
        allow_local_urls: bool = False,
    ) -> dict[str, Any]:
        await on_progress("正在扫描测试网页...")
        if self.hold_forever:
            await cancel_event.wait()
            return {"cancelled": True}

        await on_media(
            {
                "id": "pw_test_1",
                "url": "https://cdn.example.com/video/master.m3u8",
                "title": "",
                "format": "hls",
                "sourceKind": "direct",
                "mimeType": "application/vnd.apple.mpegurl",
                "sizeBytes": None,
                "durationSec": 120,
                "resolution": "1920x1080",
                "variants": [
                    {"url": "https://cdn.example.com/video/1080p.m3u8", "resolution": "1920x1080", "height": 1080, "bandwidth": 4000000},
                    {"url": "https://cdn.example.com/video/720p.m3u8", "resolution": "1280x720", "height": 720, "bandwidth": 2000000},
                    {"url": "https://alt-cdn.example.net/video/480p.m3u8", "resolution": "854x480", "height": 480, "bandwidth": 1000000},
                ],
                "hasAntiLeech": True,
                "headers": {"referer": url, "userAgent": "FakeChrome"},
                "isBlobBacked": False,
                "blobHint": "HLS 主列表 · 3 档画质 (最高 1920x1080)",
                "fingerprint": "master:1920x1080@4000000",
                "manifestText": "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=4000000\n1080p.m3u8\n",
                "pageUrl": url,
                "tabId": 0,
                "detectedAt": 1700000000000,
            },
            {
                "Cookie": "SESSION=top_secret_cookie",
                "Referer": url,
                "Origin": "https://example.com",
                "User-Agent": "FakeChrome",
            },
            "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=4000000\n1080p.m3u8\n",
        )
        # Child variant playlist arrives AFTER master -> must NOT clobber master manifest in private_media
        await on_media(
            {
                "id": "pw_test_child",
                "url": "https://cdn.example.com/video/1080p.m3u8",
                "title": "",
                "format": "hls",
                "sourceKind": "direct",
                "mimeType": "application/vnd.apple.mpegurl",
                "sizeBytes": None,
                "durationSec": 120,
                "resolution": "1920x1080",
                "variants": None,
                "hasAntiLeech": True,
                "headers": {"referer": url},
                "isBlobBacked": False,
                "blobHint": None,
                "fingerprint": "media:/1080p/seg1.ts|2|120",
                "manifestText": "#EXTM3U\n#EXTINF:60.0,\nseg1.ts\n#EXTINF:60.0,\nseg2.ts\n#EXT-X-ENDLIST\n",
                "pageUrl": url,
                "tabId": 0,
                "detectedAt": 1700000001000,
            },
            {"Referer": url},
            "#EXTM3U\n#EXTINF:60.0,\nseg1.ts\n#EXTINF:60.0,\nseg2.ts\n#EXT-X-ENDLIST\n",
        )
        dom_ctx = {
            "page_title": "Sample Drama Ep 01",
            "video_summary": {
                "hasVideoTag": True,
                "hasBlobVideo": True,
                "videoCount": 1,
                "durationSec": 120,
                "resolution": "1920x1080",
                "posterUrl": None,
                "isDrmSuspected": False,
            },
            "magnets": [],
            "discovered_media": [],
            "auth_suspected": False,
        }
        await on_dom_context(dom_ctx)
        return dom_ctx


class _FakeDlna:
    def __init__(self) -> None:
        self.cast_calls: list[dict[str, Any]] = []

    def is_resume_failed(self, _loc: str | None = None) -> bool:
        return False

    async def cast_url(self, **kwargs: Any) -> dict[str, Any]:
        self.cast_calls.append(kwargs)
        return {
            "connected": True,
            "device": {"udn": "uuid:tv", "name": "智能电视", "location": "http://192.168.1.20:1400/desc.xml"},
            "transport_state": "PLAYING",
            "position": 0.0,
            "duration": float(kwargs.get("virtual_duration") or 0.0),
            "volume": 30,
            "muted": False,
            "media": {
                "url": kwargs["url"],
                "upstream_url": (kwargs.get("extra") or {}).get("upstream_url"),
                "title": kwargs["title"],
                "source_type": kwargs.get("source_type", "direct"),
                "mime_type": kwargs.get("mime_type"),
            },
            "lan_ip": "192.168.1.10",
            "base_url": "http://192.168.1.10:8000",
            "error": None,
        }


class SniffJobsRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.profile_dir = self.tmp_dir / "chrome-profile"
        self.cookies_file = self.tmp_dir / "browser_cookies.txt"

        self.auth_mgr = BrowserAuthManager(
            profile_dir=self.profile_dir,
            cookies_file=self.cookies_file,
            chrome_finder=lambda: "/usr/bin/fake-chrome",
        )
        self.fake_chrome = _FakeChromeProvider()
        self.sniff_mgr = SniffManager(
            auth_manager=self.auth_mgr,
            chrome_provider=self.fake_chrome,  # type: ignore[arg-type]
            allow_local_urls=False,
        )
        self.sniff_mgr.set_event_broadcaster(ws_manager.broadcast_event)
        self.proxy_mgr = ProxyManager()
        self.fake_dlna = _FakeDlna()

        app.dependency_overrides[get_sniff_manager] = lambda: self.sniff_mgr
        app.dependency_overrides[get_proxy_manager] = lambda: self.proxy_mgr
        app.dependency_overrides[get_dlna_controller] = lambda: self.fake_dlna
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self._tmp.cleanup()

    def test_ssrf_rejected_with_http_400(self) -> None:
        resp = self.client.post("/api/sniff/jobs", json={"url": "http://192.168.1.1/admin"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["detail"], SSRF_ERROR_MESSAGE)

        resp2 = self.client.post("/api/sniff/auth/open", json={"url": "http://127.0.0.1:8000/"})
        self.assertEqual(resp2.status_code, 400)
        self.assertEqual(resp2.json()["detail"], SSRF_ERROR_MESSAGE)

    def test_magnet_job_classification_and_invalid_magnet(self) -> None:
        h = "a" * 40
        resp = self.client.post("/api/sniff/jobs", json={"url": f"magnet:?xt=urn:btih:{h}&dn=DemoMovie"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["input_kind"], "magnet")
        self.assertEqual(data["status"], "completed")
        self.assertEqual(len(data["magnets"]), 1)
        self.assertEqual(data["magnets"][0]["id"], f"mag_{h.upper()}")

        bad = self.client.post("/api/sniff/jobs", json={"url": "magnet:?dn=missing_hash"})
        self.assertEqual(bad.status_code, 400)

    def test_youtube_job_success_cookies_fallback_and_auth_required(self) -> None:
        self.cookies_file.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n", encoding="utf-8")
        fake_info = YouTubeVideoInfo(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            title="Test YT Video",
            uploader="Channel",
            duration=212.0,
            thumbnail="https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
            requested_quality="4k",
            streams=SelectedStreams(
                video_url="https://cdn.example/v",
                audio_url="https://cdn.example/a",
                is_adaptive=True,
                video_format_id="137",
                audio_format_id="140",
                video_codec="avc1",
                audio_codec="mp4a",
                width=1920,
                height=1080,
                fps=30.0,
                tbr=3500.0,
                protocol="https",
            ),
            available_heights=[1080, 720],
        )
        fake_extract = AsyncMock(return_value=fake_info)
        fake_sb = AsyncMock(return_value=[SponsorSegment(start=5.0, end=15.0, category="sponsor")])
        with (
            patch("backend.sniff.manager.validate_public_http_url_async", side_effect=lambda u, **_: u),
            patch("backend.sniff.providers.helpers.dispatch.yt_extractor.extract_video_info", fake_extract),
            patch("backend.sniff.providers.helpers.dispatch.yt_extractor.fetch_sponsorblock_segments", fake_sb),
        ):
            resp = self.client.post("/api/sniff/jobs", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["input_kind"], "youtube")
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["youtube"]["video_id"], "dQw4w9WgXcQ")
        self.assertEqual(len(body["youtube"]["sponsorblock_segments"]), 1)
        self.assertIn("SID", fake_extract.call_args.kwargs["cookies_txt"])

        with (
            patch("backend.sniff.manager.validate_public_http_url_async", side_effect=lambda u, **_: u),
            patch(
                "backend.sniff.providers.helpers.dispatch.yt_extractor.extract_video_info",
                AsyncMock(side_effect=RuntimeError("Sign in to confirm you're not a bot")),
            ),
            patch(
                "backend.sniff.providers.helpers.dispatch.yt_extractor.fetch_sponsorblock_segments",
                AsyncMock(return_value=[]),
            ),
        ):
            auth_resp = self.client.post("/api/sniff/jobs", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"})
        self.assertEqual(auth_resp.status_code, 200)
        ab = auth_resp.json()
        self.assertEqual(ab["status"], "auth_required")
        self.assertTrue(ab["auth_suspected"])
        self.assertIsNotNone(ab["auth_hint"])

    def test_direct_hls_job_populates_variants_and_manifest_text(self) -> None:
        master_m3u8 = (
            "#EXTM3U\n"
            '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Main",URI="audio.m3u8"\n'
            "#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080\n"
            "variant.m3u8\n"
        )
        media_m3u8 = "#EXTM3U\n#EXTINF:20.0,\nseg1.ts\n#EXTINF:25.0,\nseg2.ts\n#EXT-X-ENDLIST\n"

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = master_m3u8 if self.path.endswith("master.m3u8") else media_m3u8
                raw = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args: Any) -> None:
                return

        server, base = start_loopback_server(Handler)
        try:
            self.sniff_mgr.allow_local_urls = True
            resp = self.client.post("/api/sniff/jobs", json={"url": f"{base}/master.m3u8"})
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["input_kind"], "direct_media")
            self.assertEqual(body["status"], "completed")
            self.assertEqual(body["media"][0]["durationSec"], 45)
            self.assertEqual(body["media"][0]["variants"][0]["height"], 1080)
            self.assertIn("TYPE=AUDIO", body["media"][0]["manifestText"])
        finally:
            server.shutdown()
            server.server_close()

    def test_webpage_sniff_master_preserved_and_variant_allowlist_and_cookie_scoping(self) -> None:
        with (
            patch.object(self.proxy_mgr, "probe_hls_duration", return_value=45.0),
            patch("backend.sniff.manager.validate_public_http_url_async", side_effect=lambda u, **_: u),
            patch("backend.sniff.providers.helpers.dispatch.validate_public_http_url_async", side_effect=lambda u, **_: u),
        ):
            created = self.client.post("/api/sniff/jobs", json={"url": "https://example.com/watch/1"})
            self.assertEqual(created.status_code, 200)
            job_id = created.json()["job_id"]

            final = None
            for _ in range(20):
                res = self.client.get(f"/api/sniff/jobs/{job_id}")
                self.assertEqual(res.status_code, 200)
                final = res.json()
                if final["status"] == "completed":
                    break
            assert final is not None
            self.assertEqual(final["status"], "completed")
            self.assertEqual(final["page_title"], "Sample Drama Ep 01")
            media = final["media"][0]
            self.assertEqual(media["sourceKind"], "blob_resolved")
            self.assertNotIn("cookie", media["headers"])
            self.assertNotIn("Cookie", media["headers"])

            # Cast master -> child playlist must NOT have clobbered master manifest in private_media
            cast_resp = self.client.post(
                "/api/sniff/cast",
                json={"job_id": job_id, "media_id": media["id"], "title": "My Drama"},
            )
            self.assertEqual(cast_resp.status_code, 200)
            session = self.proxy_mgr.get_session(self.fake_dlna.cast_calls[-1]["extra"]["stream_id"])
            assert session is not None
            self.assertEqual(session.headers.get("Cookie"), "SESSION=top_secret_cookie")
            self.assertIn("#EXT-X-STREAM-INF:", session.cached_manifest or "")

            # Arbitrary unparsed variant_url -> rejected with HTTP 400
            bad_var = self.client.post(
                "/api/sniff/cast",
                json={"job_id": job_id, "media_id": media["id"], "variant_url": "https://evil.example/steal.m3u8"},
            )
            self.assertEqual(bad_var.status_code, 400)

            # Same-host variant -> keeps Cookie, clears cached manifest
            v_url = "https://cdn.example.com/video/720p.m3u8"
            cast_var = self.client.post(
                "/api/sniff/cast",
                json={"job_id": job_id, "media_id": media["id"], "variant_url": v_url},
            )
            self.assertEqual(cast_var.status_code, 200)
            v_session = self.proxy_mgr.get_session(self.fake_dlna.cast_calls[-1]["extra"]["stream_id"])
            assert v_session is not None
            self.assertEqual(v_session.upstream_url, v_url)
            self.assertIsNone(v_session.cached_manifest)
            self.assertEqual(v_session.headers.get("Cookie"), "SESSION=top_secret_cookie")

            # Cross-host allowed variant -> strips Cookie so cookies never leak cross-domain
            cross_url = "https://alt-cdn.example.net/video/480p.m3u8"
            cast_cross = self.client.post(
                "/api/sniff/cast",
                json={"job_id": job_id, "media_id": media["id"], "variant_url": cross_url},
            )
            self.assertEqual(cast_cross.status_code, 200)
            c_session = self.proxy_mgr.get_session(self.fake_dlna.cast_calls[-1]["extra"]["stream_id"])
            assert c_session is not None
            self.assertEqual(c_session.upstream_url, cross_url)
            self.assertNotIn("Cookie", c_session.headers)
            self.assertEqual(c_session.headers.get("Referer"), "https://example.com/watch/1")

    def test_cancel_running_job_and_unknown_job_404(self) -> None:
        self.assertEqual(self.client.get("/api/sniff/jobs/missing").status_code, 404)
        self.sniff_mgr.chrome = _FakeChromeProvider(hold_forever=True)  # type: ignore[assignment]
        with patch("backend.sniff.manager.validate_public_http_url_async", side_effect=lambda u, **_: u):
            created = self.client.post("/api/sniff/jobs", json={"url": "https://example.com/slow"})
            self.assertEqual(created.status_code, 200)
            job_id = created.json()["job_id"]
            cancelled = self.client.post(f"/api/sniff/jobs/{job_id}/cancel")
            self.assertEqual(cancelled.status_code, 200)
            self.assertEqual(cancelled.json()["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
