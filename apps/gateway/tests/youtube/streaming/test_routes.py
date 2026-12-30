"""YouTube API endpoints and full HLS playback with FFmpeg."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from backend.youtube.engine import youtube_engine
from backend.youtube.extract.extractor import extract_video_info, is_valid_youtube_url
from backend.youtube.models import (
    HLS_TEMP_ROOT,
    SelectedStreams,
    YouTubeStreamSession,
    YouTubeVideoInfo,
)
from backend.youtube.mux.ffmpeg import (
    compute_hls_segment_durations,
)
from backend.youtube.routes import router


class TestFastAPIEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def tearDown(self) -> None:
        asyncio.run(youtube_engine.stop())

    def test_cast_youtube_validation_errors(self) -> None:
        # Invalid quality enum -> 422
        r_bad_q = self.client.post(
            "/api/cast/youtube",
            json={"url": "https://www.youtube.com/watch?v=LXb3EKWsInQ", "quality": "480p", "sponsorblock": True},
        )
        self.assertEqual(r_bad_q.status_code, 422)

        # Non-http URL -> 400
        r_bad_url = self.client.post(
            "/api/cast/youtube",
            json={"url": "magnet:?xt=urn:btih:1234", "quality": "4k", "sponsorblock": True},
        )
        self.assertEqual(r_bad_url.status_code, 400)

        # Loopback / private / non-YouTube URLs -> 400 on both cast and inspect (without invoking yt-dlp)
        with patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL") as mock_ydl:
            for rejected in (
                "http://127.0.0.1:8090/",
                "http://192.168.1.5/watch?v=LXb3EKWsInQ",
                "https://example.com/watch?v=LXb3EKWsInQ",
                "https://evil-youtube.com/watch?v=LXb3EKWsInQ",
                "https://youtube.com.evil.com/watch?v=LXb3EKWsInQ",
            ):
                r_cast = self.client.post(
                    "/api/cast/youtube",
                    json={"url": rejected, "quality": "4k", "sponsorblock": True},
                )
                self.assertEqual(r_cast.status_code, 400, rejected)

                r_inspect = self.client.post(
                    "/api/youtube/inspect",
                    json={"url": rejected, "quality": "4k"},
                )
                self.assertEqual(r_inspect.status_code, 400, rejected)

                with self.assertRaises(ValueError):
                    asyncio.run(extract_video_info(rejected, quality="4k", proxy_url=""))
            mock_ydl.assert_not_called()

        for allowed in (
            "https://www.youtube.com/watch?v=LXb3EKWsInQ",
            "https://youtube.com/shorts/LXb3EKWsInQ",
            "https://m.youtube.com/watch?v=LXb3EKWsInQ",
            "https://music.youtube.com/watch?v=LXb3EKWsInQ",
            "https://youtu.be/LXb3EKWsInQ",
            "https://www.youtube-nocookie.com/embed/LXb3EKWsInQ",
        ):
            self.assertTrue(is_valid_youtube_url(allowed), allowed)

    def test_cast_youtube_success(self) -> None:
        fake_status = {
            "connected": True,
            "device": None,
            "transport_state": "PLAYING",
            "position": 0.0,
            "duration": 314.0,
            "volume": 30,
            "muted": False,
            "media": {"url": "http://192.168.1.5:8000/api/youtube/stream/sess1", "title": "Demo", "source_type": "youtube"},
            "lan_ip": "192.168.1.5",
            "base_url": "http://192.168.1.5:8000",
            "error": None,
        }
        with patch.object(youtube_engine, "cast_youtube", new=AsyncMock(return_value=fake_status)):
            resp = self.client.post(
                "/api/cast/youtube",
                json={
                    "url": "https://www.youtube.com/watch?v=LXb3EKWsInQ",
                    "title": "Demo",
                    "quality": "720p",
                    "sponsorblock": True,
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["media"]["source_type"], "youtube")

    def test_inspect_endpoint_no_tv_needed(self) -> None:
        fake_info = YouTubeVideoInfo(
            video_id="LXb3EKWsInQ",
            url="https://www.youtube.com/watch?v=LXb3EKWsInQ",
            title="Costa Rica 4K",
            uploader="Creator",
            duration=314.0,
            thumbnail="https://i.ytimg.com/vi/LXb3EKWsInQ/maxresdefault.jpg",
            requested_quality="4k",
            streams=SelectedStreams(
                video_url="https://rr.example/v",
                audio_url="https://rr.example/a",
                is_adaptive=True,
                video_format_id="315",
                audio_format_id="140",
                video_codec="vp9",
                audio_codec="mp4a.40.2",
                width=3840,
                height=2160,
                fps=60.0,
                tbr=24000.0,
                protocol="https",
            ),
            available_heights=[2160, 1440, 1080],
        )
        with (
            patch("backend.youtube.extract.extractor.extract_video_info", new=AsyncMock(return_value=fake_info)),
            patch("backend.youtube.extract.extractor.fetch_sponsorblock_segments", new=AsyncMock(return_value=[])),
        ):
            resp = self.client.post(
                "/api/youtube/inspect",
                json={"url": "https://www.youtube.com/watch?v=LXb3EKWsInQ", "quality": "4k"},
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["video_id"], "LXb3EKWsInQ")
        self.assertEqual(body["resolution"], "3840x2160")
        self.assertEqual(body["mime_type"], "video/x-matroska")
        self.assertEqual(body["sponsorblock_segments"], [])

    def test_stream_head_and_get_and_404(self) -> None:
        # Missing session -> 404
        self.assertEqual(self.client.head("/api/youtube/stream/missing").status_code, 404)
        self.assertEqual(self.client.get("/api/youtube/stream/missing").status_code, 404)

        session = YouTubeStreamSession(
            session_id="testsession1234",
            source_url="https://www.youtube.com/watch?v=LXb3EKWsInQ",
            video_id="LXb3EKWsInQ",
            title="Costa Rica 4K",
            quality="4k",
            duration=314.0,
            video_url="https://rr.example/v",
            audio_url="https://rr.example/a",
            is_adaptive=True,
            video_codec="vp9",
            audio_codec="mp4a.40.2",
            resolution="3840x2160",
        )
        youtube_engine._store_session(session)

        # HEAD returns 200 with DLNA headers (with or without .mkv ext) and does NOT spawn ffmpeg
        with patch("backend.core.process.asyncio.create_subprocess_exec") as mock_exec:
            head_resp = self.client.head("/api/youtube/stream/testsession1234")
            head_mkv = self.client.head("/api/youtube/stream/testsession1234.mkv")
        self.assertEqual(head_resp.status_code, 200)
        self.assertEqual(head_mkv.status_code, 200)
        self.assertTrue(head_resp.headers["content-type"].startswith("video/x-matroska"))
        self.assertEqual(head_resp.headers["transfermode.dlna.org"], "Streaming")
        mock_exec.assert_not_called()

        # GET streams bytes cleanly from subprocess and terminates it
        fake_stdout = AsyncMock()
        fake_stdout.read.side_effect = [b"\x1a\x45\xdf\xa3chunk1", b"chunk2", b""]
        fake_stderr = AsyncMock()
        fake_stderr.readline.side_effect = [b""]

        fake_proc = MagicMock()
        fake_proc.stdout = fake_stdout
        fake_proc.stderr = fake_stderr
        fake_proc.returncode = None
        fake_proc.terminate = MagicMock()
        fake_proc.kill = MagicMock()
        fake_proc.wait = AsyncMock(return_value=0)

        with patch("backend.core.process.asyncio.create_subprocess_exec", new=AsyncMock(return_value=fake_proc)):
            get_resp = self.client.get("/api/youtube/stream/testsession1234?start=12.5")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.content, b"\x1a\x45\xdf\xa3chunk1chunk2")
        fake_proc.terminate.assert_called()


class TestHlsPlayback(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg binary not installed")
    async def test_real_ffmpeg_hls_endpoints_and_seek_jump(self) -> None:
        """End-to-end test using real FFmpeg to segment synthetic H.264+AAC into Virtual VOD HLS."""
        app = FastAPI()
        app.include_router(router)
        client = await self.enterAsyncContext(AsyncClient(transport=ASGITransport(app=app), base_url="http://test"))

        with tempfile.TemporaryDirectory() as td:
            src_mp4 = Path(td) / "synthetic.mp4"
            gen = await asyncio.to_thread(
                subprocess.run,
                [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=24:size=160x90:rate=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=24",
                    "-c:v",
                    "libx264",
                    "-g",
                    "48",
                    "-keyint_min",
                    "48",
                    "-c:a",
                    "aac",
                    str(src_mp4),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(gen.returncode, 0, f"Synthetic media gen failed: {gen.stderr}")

            sid = "realhlstest00001"
            session = YouTubeStreamSession(
                session_id=sid,
                source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                video_id="dQw4w9WgXcQ",
                title="Synthetic HLS",
                quality="1080p",
                duration=24.0,
                video_url=str(src_mp4),
                audio_url=None,
                is_adaptive=False,
                video_codec="avc1.64001E",
                audio_codec="mp4a.40.2",
                resolution="160x90",
                container="hls",
                mime_type="application/vnd.apple.mpegurl",
                mode="hls",
                route="direct",
                proxy_url=None,
                height=1080,
                tbr_kbps=500.0,
                hls_segment_count=len(compute_hls_segment_durations(24.0)),
            )
            youtube_engine._store_session(session)
            youtube_engine._active_session = session
            youtube_engine._init_health(session)

            try:
                # 1) Manifest HEAD & GET
                head_m3u8 = await client.head(f"/api/youtube/hls/{sid}/index.m3u8")
                self.assertEqual(head_m3u8.status_code, 200)
                self.assertIn("application/vnd.apple.mpegurl", head_m3u8.headers["content-type"])

                get_m3u8 = await client.get(f"/api/youtube/hls/{sid}/index.m3u8")
                self.assertEqual(get_m3u8.status_code, 200)
                self.assertIn("#EXT-X-PLAYLIST-TYPE:VOD", get_m3u8.text)
                self.assertIn("seg_0.ts", get_m3u8.text)
                self.assertIn("seg_2.ts", get_m3u8.text)
                self.assertIn("#EXT-X-ENDLIST", get_m3u8.text)

                # 2) Sequential segments seg_0.ts, seg_1.ts, seg_2.ts
                r0 = await client.get(f"/api/youtube/hls/{sid}/seg_0.ts")
                self.assertEqual(r0.status_code, 200)
                self.assertEqual(r0.headers["content-type"], "video/mp2t")
                self.assertEqual(int(r0.headers["content-length"]), len(r0.content))
                self.assertGreater(len(r0.content), 188)
                self.assertEqual(r0.content[0], 0x47)  # MPEG-TS sync byte

                # Byte-range request on cached seg_0.ts
                r0_range = await client.get(f"/api/youtube/hls/{sid}/seg_0.ts", headers={"Range": "bytes=0-187"})
                self.assertEqual(r0_range.status_code, 206)
                self.assertEqual(len(r0_range.content), 188)
                self.assertEqual(r0_range.content[0], 0x47)

                # HEAD on seg_1.ts
                h1 = await client.head(f"/api/youtube/hls/{sid}/seg_1.ts")
                self.assertEqual(h1.status_code, 200)
                self.assertEqual(h1.headers["content-type"], "video/mp2t")
                self.assertGreater(int(h1.headers["content-length"]), 188)

                # Out-of-range segment -> 404
                r_oob = await client.get(f"/api/youtube/hls/{sid}/seg_99.ts")
                self.assertEqual(r_oob.status_code, 404)

                # Health telemetry reports HLS mode & direct route
                health = youtube_engine.get_stream_health()
                self.assertIsNotNone(health)
                assert health is not None
                self.assertEqual(health["mode"], "hls")
                self.assertEqual(health["route"], "direct")

                # 3) Seek jump simulation: clear work dir and jump directly to seg_2.ts
                work_dir = HLS_TEMP_ROOT / sid
                await youtube_engine._stop_hls_segmenter(remove_dir=False)
                youtube_engine._clear_hls_files(work_dir)
                r2 = await client.get(f"/api/youtube/hls/{sid}/seg_2.ts")
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.content[0], 0x47)

                # 4) stop_current_stream cleanly deletes temp dir
                await youtube_engine.stop_current_stream()
                self.assertFalse(work_dir.exists())
                self.assertIsNone(youtube_engine.get_stream_health())
            finally:
                await youtube_engine.stop()


if __name__ == "__main__":
    unittest.main()
