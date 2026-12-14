"""YouTube metadata cache, aspect ratios and temporary cookie files."""

from __future__ import annotations

import asyncio
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.youtube.engine import youtube_engine
from backend.youtube.extract.extractor import (
    clear_extract_info_cache,
    extract_video_info,
)
from backend.youtube.extract.formats import (
    _normalized_tier_height,
    select_best_streams,
)
from backend.youtube.models import (
    HLS_TEMP_ROOT,
    YouTubeStreamSession,
)
from backend.youtube.routes import router
from tests.youtube.extract.samples import _sample_yt_info


class TestExtractionCachingAndCookies(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        clear_extract_info_cache()

    def tearDown(self) -> None:
        clear_extract_info_cache()

    async def test_aspect_ratio_normalization_shorts_and_ultrawide(self) -> None:
        """Carbon #7: Shorts 9:16 (1080x1920) -> 1080p tier; Ultrawide 21:9 (3840x1606) -> 2160p (4K) tier."""
        self.assertEqual(_normalized_tier_height(1080, 1920), 1080)
        self.assertEqual(_normalized_tier_height(720, 1280), 720)
        self.assertEqual(_normalized_tier_height(3840, 1606), 2160)
        self.assertEqual(_normalized_tier_height(2560, 1080), 1440)
        self.assertEqual(_normalized_tier_height(1920, 800), 1080)
        self.assertEqual(_normalized_tier_height(None, 1080), 1080)

        # Shorts 9:16: 1080x1920 must NOT be dropped when quality="1080p"
        shorts_info = {
            "id": "shorts12345",
            "title": "Vertical Short",
            "duration": 45,
            "formats": [
                {
                    "format_id": "v720",
                    "url": "https://cdn.example/s720.mp4",
                    "width": 720,
                    "height": 1280,
                    "vcodec": "avc1.640020",
                    "acodec": "none",
                    "protocol": "https",
                },
                {
                    "format_id": "v1080",
                    "url": "https://cdn.example/s1080.mp4",
                    "width": 1080,
                    "height": 1920,
                    "vcodec": "avc1.64002A",
                    "acodec": "none",
                    "protocol": "https",
                },
                {
                    "format_id": "140",
                    "url": "https://cdn.example/a.m4a",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    "protocol": "https",
                },
            ],
        }
        sel_short = select_best_streams(shorts_info, "1080p")
        self.assertEqual(sel_short.video_format_id, "v1080")

        # Ultrawide 21:9 4K (3840x1606) must be treated as 2160p (4K) tier, NOT 1440p
        ultrawide_info = {
            "id": "ultra123456",
            "title": "Cinema 21:9 4K",
            "duration": 180,
            "formats": [
                {
                    "format_id": "uw1080",
                    "url": "https://cdn.example/uw1080.mp4",
                    "width": 1920,
                    "height": 800,
                    "vcodec": "avc1.640028",
                    "acodec": "none",
                    "protocol": "https",
                },
                {
                    "format_id": "uw1440",
                    "url": "https://cdn.example/uw1440.webm",
                    "width": 2560,
                    "height": 1080,
                    "vcodec": "vp9",
                    "acodec": "none",
                    "protocol": "https",
                },
                {
                    "format_id": "uw4k",
                    "url": "https://cdn.example/uw4k.webm",
                    "width": 3840,
                    "height": 1606,
                    "vcodec": "vp9",
                    "acodec": "none",
                    "protocol": "https",
                },
                {
                    "format_id": "140",
                    "url": "https://cdn.example/a.m4a",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    "protocol": "https",
                },
            ],
        }
        self.assertEqual(select_best_streams(ultrawide_info, "4k").video_format_id, "uw4k")
        self.assertEqual(select_best_streams(ultrawide_info, "1440p").video_format_id, "uw1440")
        self.assertEqual(select_best_streams(ultrawide_info, "1080p").video_format_id, "uw1080")

        class _DummyYDL:
            def __init__(self, _opts: dict[str, Any]) -> None:
                pass

            def __enter__(self) -> "_DummyYDL":
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict[str, Any]:
                return ultrawide_info

        with patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_DummyYDL):
            extracted = await extract_video_info(
                "https://www.youtube.com/watch?v=ultra123456",
                quality="4k",
                proxy_url="",
            )
        self.assertEqual(extracted.available_heights, [2160, 1440, 1080])

    async def test_temp_cookiefile_cleanup_and_fast_head_endpoint(self) -> None:
        """Carbon #12: cookies use per-call temp file deleted in finally; HEAD on .ts avoids read_bytes()."""
        seen_cookie_paths: list[str] = []
        seen_cookie_contents: list[str] = []

        class _CookieYDL:
            def __init__(self, opts: dict[str, Any]) -> None:
                cpath = opts.get("cookiefile")
                if cpath:
                    seen_cookie_paths.append(cpath)
                    seen_cookie_contents.append(Path(cpath).read_text(encoding="utf-8"))

            def __enter__(self) -> "_CookieYDL":
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict[str, Any]:
                return _sample_yt_info()

        sample_cookies = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tsecret_val\n"
        with patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_CookieYDL):
            await extract_video_info(
                "https://www.youtube.com/watch?v=LXb3EKWsInQ",
                quality="1080p",
                proxy_url="",
                cookies_txt=sample_cookies,
            )

        self.assertEqual(len(seen_cookie_paths), 1)
        self.assertIn("secret_val", seen_cookie_contents[0])
        # Temp cookie file MUST be deleted in finally
        self.assertFalse(Path(seen_cookie_paths[0]).exists())

        # Fast HEAD on .ts must NOT call Path.read_bytes()
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        sid = "fastheadtest0001"
        session = YouTubeStreamSession(
            session_id=sid,
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            video_id="dQw4w9WgXcQ",
            title="Fast Head",
            quality="1080p",
            duration=30.0,
            video_url="https://rr.example/v.mp4",
            audio_url=None,
            is_adaptive=False,
            video_codec="avc1.64001E",
            audio_codec="mp4a.40.2",
            resolution="1920x1080",
            container="hls",
            mime_type="application/vnd.apple.mpegurl",
            mode="hls",
            route="direct",
            hls_segment_count=3,
        )
        youtube_engine._store_session(session)
        work_dir = HLS_TEMP_ROOT / sid
        work_dir.mkdir(parents=True, exist_ok=True)
        seg0 = work_dir / "seg_0.ts"
        seg1 = work_dir / "seg_1.ts"
        seg0.write_bytes(b"\x47" * 564)
        seg1.write_bytes(b"\x47" * 188)

        try:
            with patch.object(Path, "read_bytes", side_effect=AssertionError("HEAD must not read_bytes")):
                resp = client.head(f"/api/youtube/hls/{sid}/seg_0.ts")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers["content-type"], "video/mp2t")
            self.assertEqual(int(resp.headers["content-length"]), 564)
        finally:
            await youtube_engine.stop()

    async def test_extract_info_cache_inflight_dedup_and_timeout(self) -> None:
        """User Bug #1: socket_timeout/retries, in-flight dedup, 5-min TTL cache, and crisp timeout error."""
        call_count = 0
        captured_opts: list[dict[str, Any]] = []

        class _SlowOnceYDL:
            def __init__(self, opts: dict[str, Any]) -> None:
                captured_opts.append(dict(opts))

            def __enter__(self) -> "_SlowOnceYDL":
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict[str, Any]:
                nonlocal call_count
                call_count += 1
                time.sleep(0.08)
                return _sample_yt_info()

        with patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_SlowOnceYDL):
            # Two concurrent calls (e.g. inspect + cast) share ONE in-flight yt-dlp extraction
            res_a, res_b = await asyncio.gather(
                extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="1080p", proxy_url=""),
                extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="4k", proxy_url=""),
            )
            self.assertEqual(call_count, 1)
            self.assertEqual(res_a.streams.height, 1080)
            self.assertEqual(res_b.streams.height, 2160)
            self.assertEqual(captured_opts[0]["socket_timeout"], 15)
            self.assertEqual(captured_opts[0]["retries"], 2)

            # Immediate third call hits the 5-minute TTL cache (still only 1 yt-dlp call)
            res_c = await extract_video_info(
                "https://www.youtube.com/watch?v=LXb3EKWsInQ",
                quality="1440p",
                proxy_url="",
            )
            self.assertEqual(call_count, 1)
            self.assertEqual(res_c.streams.height, 1440)

            # bypass_cache=True forces a fresh extraction
            await extract_video_info(
                "https://www.youtube.com/watch?v=LXb3EKWsInQ",
                quality="1080p",
                proxy_url="",
                bypass_cache=True,
            )
            self.assertEqual(call_count, 2)

        # Timeout produces crisp Chinese TimeoutError & HTTP 504 on inspect endpoint
        clear_extract_info_cache()

        class _HangingYDL:
            def __init__(self, _opts: dict[str, Any]) -> None:
                pass

            def __enter__(self) -> "_HangingYDL":
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict[str, Any]:
                time.sleep(0.3)
                return _sample_yt_info()

        with patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_HangingYDL):
            with self.assertRaises(TimeoutError) as ctx:
                await extract_video_info(
                    "https://www.youtube.com/watch?v=LXb3EKWsInQ",
                    quality="1080p",
                    proxy_url="",
                    extract_timeout=0.04,
                )
        self.assertIn("超时", str(ctx.exception))

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        with patch(
            "backend.youtube.extract.extractor.extract_video_info",
            new=AsyncMock(side_effect=TimeoutError("YouTube 视频解析超时，请检查网络连接或稍后重试")),
        ):
            r_504 = client.post(
                "/api/youtube/inspect",
                json={"url": "https://www.youtube.com/watch?v=LXb3EKWsInQ", "quality": "1080p", "sponsorblock": False},
            )
        self.assertEqual(r_504.status_code, 504)
        self.assertIn("超时", r_504.json()["detail"])


if __name__ == "__main__":
    unittest.main()
