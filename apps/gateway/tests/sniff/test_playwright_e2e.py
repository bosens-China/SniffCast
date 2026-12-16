"""Real Playwright headless end-to-end test against a local loopback server."""

from __future__ import annotations

import asyncio
import http.server
import tempfile
import unittest
from pathlib import Path
from typing import Any

from backend.sniff.manager import SniffManager
from backend.sniff.providers.auth import BrowserAuthManager, find_chrome_executable
from backend.sniff.providers.chrome import PlaywrightChromeProvider
from tests.helpers import start_loopback_server

_TEST_HASH = "0123456789ABCDEF0123456789ABCDEF01234567"


class _MockStreamingSiteHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/watch":
            html = f"""<!doctype html>
<html>
<head><title>E2E Sniff Test Page</title></head>
<body>
  <a href="magnet:?xt=urn:btih:{_TEST_HASH}&dn=E2E.Movie.2025.1080p&xl=1073741824">Download Magnet</a>
  <iframe src="/player.html"></iframe>
</body>
</html>"""
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Set-Cookie", "snifftoken=e2e_secret_123; Path=/")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if self.path == "/player.html":
            html = """<!doctype html>
<html>
<body>
  <video muted playsinline></video>
  <script>
    fetch('/hls/ad.m3u8');
    fetch('/hls/master.m3u8');
    fetch('/hls/1080p.m3u8');
  </script>
</body>
</html>"""
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if self.path == "/hls/ad.m3u8":
            body = "#EXTM3U\n#EXTINF:8.0,\nad1.ts\n#EXTINF:6.0,\nad2.ts\n#EXT-X-ENDLIST\n"
        elif self.path == "/hls/master.m3u8":
            body = (
                "#EXTM3U\n"
                "#EXT-X-STREAM-INF:BANDWIDTH=4500000,RESOLUTION=1920x1080\n"
                "/hls/1080p.m3u8\n"
                "#EXT-X-STREAM-INF:BANDWIDTH=1800000,RESOLUTION=1280x720\n"
                "/hls/720p.m3u8\n"
            )
        elif self.path == "/hls/1080p.m3u8":
            body = "#EXTM3U\n#EXTINF:20.0,\nseg1.ts\n#EXTINF:25.0,\nseg2.ts\n#EXT-X-ENDLIST\n"
        else:
            self.send_response(404)
            self.end_headers()
            return

        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:
        return


class PlaywrightE2ESniffTests(unittest.TestCase):
    def test_headless_chrome_sniffs_iframe_hls_magnet_and_redacts_cookie(self) -> None:
        if find_chrome_executable() is None:
            self.skipTest("Google Chrome not installed on this host")

        async def _run() -> None:
            server, base = start_loopback_server(_MockStreamingSiteHandler)
            with tempfile.TemporaryDirectory() as tmp:
                auth = BrowserAuthManager(
                    profile_dir=Path(tmp) / "profile",
                    cookies_file=Path(tmp) / "cookies.txt",
                )
                chrome = PlaywrightChromeProvider(auth, settle_timeout_sec=2.0, idle_timeout_sec=30.0)
                mgr = SniffManager(auth_manager=auth, chrome_provider=chrome, allow_local_urls=True)
                try:
                    snap = await mgr.create_job(f"{base}/watch")
                    job_id = snap["job_id"]
                    for _ in range(250):
                        cur = mgr.get_job(job_id)
                        if cur and cur["status"] in ("completed", "failed", "auth_required", "cancelled"):
                            break
                        await asyncio.sleep(0.1)
                    final = mgr.get_job(job_id)
                    assert final is not None
                    self.assertEqual(final["status"], "completed", final)
                    self.assertEqual(final["page_title"], "E2E Sniff Test Page")
                    self.assertTrue(final["video_summary"]["hasVideoTag"])
                    self.assertEqual(len(final["magnets"]), 1)
                    self.assertEqual(final["magnets"][0]["infoHash"], _TEST_HASH)

                    # Ad playlist (<30s) dropped, master HLS captured with variants and redacted Cookie
                    urls = [m["url"] for m in final["media"]]
                    self.assertFalse(any("ad.m3u8" in u for u in urls), urls)
                    self.assertTrue(any("master.m3u8" in u for u in urls), urls)
                    master = next(m for m in final["media"] if "master.m3u8" in m["url"])
                    self.assertEqual(len(master["variants"]), 2)
                    self.assertNotIn("cookie", master["headers"])
                    self.assertNotIn("Cookie", master["headers"])

                    # Private header store retained real Cookie from Set-Cookie
                    job_rec = mgr._jobs[job_id]
                    priv = job_rec.private_media.get(master["id"])
                    assert priv is not None
                    self.assertIn("snifftoken=e2e_secret_123", priv.headers.get("Cookie", ""))
                finally:
                    await mgr.aclose()
                    server.shutdown()
                    server.server_close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
