"""Integration tests for Chrome auth lifecycle, WebSocket events, and YouTube cookies fallback."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from backend.main import app, ws_manager
from backend.sniff.manager import SniffManager, get_sniff_manager
from backend.sniff.models import AUTH_WINDOW_CONFLICT_MESSAGE
from backend.sniff.providers.auth import BrowserAuthManager
from backend.youtube.models import SelectedStreams, YouTubeVideoInfo


class _CountingChromeStub:
    def __init__(self) -> None:
        self.close_count = 0

    async def close_context(self) -> None:
        self.close_count += 1


class SniffAuthAndWsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.profile_dir = self.tmp_dir / "chrome-profile"
        self.cookies_file = self.tmp_dir / "browser_cookies.txt"

        async def _fake_export(_dir: Path) -> list[dict[str, Any]]:
            return [
                {
                    "domain": ".youtube.com",
                    "path": "/",
                    "secure": True,
                    "expires": 1900000000,
                    "name": "SAPISID",
                    "value": "exported_token",
                }
            ]

        self.auth_mgr = BrowserAuthManager(
            profile_dir=self.profile_dir,
            cookies_file=self.cookies_file,
            chrome_finder=lambda: "/usr/bin/fake-chrome",
            cookie_exporter=_fake_export,
        )
        self.chrome_stub = _CountingChromeStub()
        self.sniff_mgr = SniffManager(
            auth_manager=self.auth_mgr,
            chrome_provider=self.chrome_stub,  # type: ignore[arg-type]
            allow_local_urls=False,
        )
        self.sniff_mgr.set_event_broadcaster(ws_manager.broadcast_event)
        app.dependency_overrides[get_sniff_manager] = lambda: self.sniff_mgr

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self._tmp.cleanup()

    def test_youtube_inspect_route_uses_saved_cookies_fallback(self) -> None:
        fake_info = YouTubeVideoInfo(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            title="Fallback YT",
            uploader="Up",
            duration=60.0,
            thumbnail="",
            requested_quality="4k",
            streams=SelectedStreams(
                video_url="https://cdn.example/v",
                audio_url=None,
                is_adaptive=False,
                video_format_id="22",
                audio_format_id=None,
                video_codec="avc1",
                audio_codec="mp4a",
                width=1280,
                height=720,
                fps=30.0,
                tbr=2000.0,
                protocol="https",
            ),
            available_heights=[720],
        )
        fake_extract = AsyncMock(return_value=fake_info)
        client = TestClient(app)
        self.addCleanup(client.close)
        with (
            patch("backend.youtube.routes.load_saved_cookies_txt", return_value="# Netscape\ncookie_fallback"),
            patch("backend.youtube.routes.yt_extractor.extract_video_info", fake_extract),
            patch("backend.youtube.routes.yt_extractor.fetch_sponsorblock_segments", AsyncMock(return_value=[])),
        ):
            resp = client.post(
                "/api/youtube/inspect",
                json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(fake_extract.call_args.kwargs["cookies_txt"], "# Netscape\ncookie_fallback")

    def test_auth_open_conflict_complete_clear_and_ws_events(self) -> None:
        fake_proc = MagicMock()
        fake_proc.poll.return_value = None
        wait_released = False

        def _fake_wait() -> int:
            while not wait_released:
                time.sleep(0.02)
            return 0

        def _fake_terminate() -> None:
            nonlocal wait_released
            wait_released = True
            fake_proc.poll.return_value = 0

        fake_proc.wait.side_effect = _fake_wait
        fake_proc.terminate.side_effect = _fake_terminate

        with (
            patch("backend.main.dlna_controller.start", AsyncMock()),
            patch("backend.main.dlna_controller.stop", AsyncMock()),
            patch("backend.main.magnet_engine.start", AsyncMock()),
            patch("backend.main.magnet_engine.stop", AsyncMock()),
            patch("backend.main.youtube_engine.start", AsyncMock()),
            patch("backend.main.youtube_engine.stop", AsyncMock()),
            patch("backend.sniff.manager.validate_public_http_url_async", side_effect=lambda u, **_: u),
            patch("backend.sniff.providers.auth.subprocess.Popen", return_value=fake_proc) as popen_mock,
            TestClient(app) as client,
            client.websocket_connect("/ws") as ws,
        ):
            init_msg = ws.receive_json()
            self.assertEqual(init_msg["type"], "status")
            ws.send_text("ping")
            self.assertEqual(ws.receive_json(), {"type": "pong"})

            status0 = client.get("/api/sniff/auth/status").json()
            self.assertFalse(status0["window_open"])
            self.assertTrue(status0["chrome_available"])

            opened = client.post("/api/sniff/auth/open", json={"url": "https://www.youtube.com"})
            self.assertEqual(opened.status_code, 200)
            self.assertTrue(opened.json()["window_open"])
            self.assertGreaterEqual(self.chrome_stub.close_count, 1)
            launched_cmd = popen_mock.call_args[0][0]
            self.assertNotIn("--enable-automation", launched_cmd)

            ws_auth = ws.receive_json()
            self.assertEqual(ws_auth["type"], "auth_browser")
            self.assertTrue(ws_auth["data"]["window_open"])

            conflict = client.post("/api/sniff/jobs", json={"url": "https://example.com/page"})
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(conflict.json()["detail"], AUTH_WINDOW_CONFLICT_MESSAGE)

            completed = client.post("/api/sniff/auth/complete")
            self.assertEqual(completed.status_code, 200)
            self.assertFalse(completed.json()["window_open"])
            self.assertTrue(completed.json()["has_cookies_txt"])
            self.assertTrue(self.cookies_file.is_file())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(self.cookies_file.stat().st_mode), 0o600)
            self.assertIn("exported_token", self.cookies_file.read_text(encoding="utf-8"))

            ws_done = ws.receive_json()
            self.assertEqual(ws_done["type"], "auth_browser")
            self.assertFalse(ws_done["data"]["window_open"])

            # Scoped sniff_job WS broadcast: only subscribed socket receives sniff_job events
            with client.websocket_connect("/ws") as ws_other:
                self.assertEqual(ws_other.receive_json()["type"], "status")

                # Subscribe ws to a pending job id via cancel_event-held fake chrome, or direct broadcast check
                ws.send_text(json.dumps({"type": "subscribe_sniff", "job_id": "sniff_scoped_1"}))
                ws.send_text("ping")
                self.assertEqual(ws.receive_json(), {"type": "pong"})

                # Unsubscribed job is not delivered to either client; subscribed job only goes to ws
                h = "b" * 40
                client.post("/api/sniff/jobs", json={"url": f"magnet:?xt=urn:btih:{h}&dn=UnsubTest"})
                self.sniff_mgr._jobs["sniff_scoped_1"] = self.sniff_mgr._jobs[next(iter(self.sniff_mgr._jobs))]
                self.sniff_mgr._jobs["sniff_scoped_1"].job_id = "sniff_scoped_1"
                self.sniff_mgr._jobs["sniff_scoped_1"].status = "running"
                cancelled = client.post("/api/sniff/jobs/sniff_scoped_1/cancel")
                self.assertEqual(cancelled.status_code, 200)

                ws_job = ws.receive_json()
                self.assertEqual(ws_job["type"], "sniff_job")
                self.assertEqual(ws_job["data"]["job_id"], "sniff_scoped_1")

                # ws_other did NOT receive any sniff_job frames: next message after ping is pong directly
                ws_other.send_text("ping")
                self.assertEqual(ws_other.receive_json(), {"type": "pong"})

            cleared = client.post("/api/sniff/auth/clear")
            self.assertEqual(cleared.status_code, 200)
            self.assertFalse(cleared.json()["has_profile"])
            self.assertFalse(cleared.json()["has_cookies_txt"])
            self.assertFalse(self.cookies_file.exists())

    def test_complete_auth_empty_export_deletes_stale_cookies_and_error_returns_500(self) -> None:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.cookies_file.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tstale\n", encoding="utf-8")

        # Empty export removes stale cookies.txt
        self.auth_mgr._cookie_exporter = AsyncMock(return_value=[])
        client = TestClient(app)
        self.addCleanup(client.close)
        resp = client.post("/api/sniff/auth/complete")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["has_cookies_txt"])
        self.assertFalse(self.cookies_file.exists())

        # Export failure raises HTTP 500 instead of silently succeeding
        self.auth_mgr._cookie_exporter = AsyncMock(side_effect=OSError("profile locked"))
        with self.assertLogs("sniffcast.sniff", level="WARNING") as logs:
            err_resp = client.post("/api/sniff/auth/complete")
        self.assertIn("profile locked", logs.output[0])
        self.assertIn("Failed to complete Chrome login", logs.output[-1])
        self.assertEqual(err_resp.status_code, 500)
        self.assertIn("导出浏览器登录凭据失败", err_resp.json()["detail"])

        # Background watcher export failure stays safe (does not crash)
        with self.assertLogs("sniffcast.sniff.auth", level="WARNING") as logs:
            res = asyncio.run(self.auth_mgr._run_cookie_export(raise_on_error=False))
        self.assertIn("profile locked", logs.output[0])
        self.assertFalse(res)

    def test_auth_routes_reject_cross_origin_website_and_allow_extension(self) -> None:
        client = TestClient(app)
        self.addCleanup(client.close)
        evil = {"Origin": "https://evil.example.com"}
        ext_origin = "chrome-extension://cccccccccccccccccccccccccccccccc"

        self.assertEqual(client.get("/api/sniff/auth/status", headers=evil).status_code, 403)
        self.assertEqual(
            client.post("/api/sniff/auth/open", json={"url": "https://www.youtube.com"}, headers=evil).status_code,
            403,
        )
        self.assertEqual(client.post("/api/sniff/auth/complete", headers=evil).status_code, 403)
        self.assertEqual(client.post("/api/sniff/auth/clear", headers=evil).status_code, 403)

        ok = client.get("/api/sniff/auth/status", headers={"Origin": ext_origin})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.headers.get("access-control-allow-origin"), ext_origin)


if __name__ == "__main__":
    unittest.main()
