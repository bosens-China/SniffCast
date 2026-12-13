"""Unit tests for YouTube video ID parsing, format selection, SponsorBlock, and yt-dlp extraction."""

from __future__ import annotations

import asyncio
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

from backend.network.cache import RouteDecision
from backend.youtube.engine import youtube_engine
from backend.youtube.extract.extractor import (
    clear_extract_info_cache,
    extract_video_info,
    fetch_sponsorblock_segments,
)
from backend.youtube.extract.formats import (
    _normalized_tier_height,
    extract_youtube_video_id,
    select_best_streams,
)
from backend.youtube.extract.sponsorblock import (
    find_matching_sponsor_segment,
    parse_sponsorblock_segments,
)
from backend.youtube.models import (
    HLS_TEMP_ROOT,
    SponsorSegment,
    YouTubeStreamSession,
)
from backend.youtube.routes import router


def _sample_yt_info() -> dict[str, Any]:
    return {
        "id": "LXb3EKWsInQ",
        "title": "COSTA RICA IN 4K 60fps HDR",
        "uploader": "Jacob + Katie Schwarz",
        "duration": 314,
        "formats": [
            # Progressive fallback
            {
                "format_id": "18",
                "url": "https://cdn.example/prog_360.mp4",
                "height": 360,
                "width": 640,
                "fps": 30,
                "vcodec": "avc1.42001E",
                "acodec": "mp4a.40.2",
                "protocol": "https",
                "tbr": 500,
            },
            # 1080p HLS vs direct H264 vs VP9 vs AV1
            {
                "format_id": "312",
                "url": "https://cdn.example/1080_h264.m3u8",
                "height": 1080,
                "width": 1920,
                "fps": 60,
                "vcodec": "avc1.64002A",
                "acodec": "none",
                "protocol": "m3u8_native",
                "tbr": 6300,
            },
            {
                "format_id": "299",
                "url": "https://cdn.example/1080_h264.mp4",
                "height": 1080,
                "width": 1920,
                "fps": 60,
                "vcodec": "avc1.64002A",
                "acodec": "none",
                "protocol": "https",
                "tbr": 4200,
            },
            {
                "format_id": "303",
                "url": "https://cdn.example/1080_vp9.webm",
                "height": 1080,
                "width": 1920,
                "fps": 60,
                "vcodec": "vp9",
                "acodec": "none",
                "protocol": "https",
                "tbr": 4500,
            },
            # 1440p VP9 vs AV1
            {
                "format_id": "308",
                "url": "https://cdn.example/1440_vp9.webm",
                "height": 1440,
                "width": 2560,
                "fps": 60,
                "vcodec": "vp9",
                "acodec": "none",
                "protocol": "https",
                "tbr": 9400,
            },
            {
                "format_id": "700",
                "url": "https://cdn.example/1440_av1.mp4",
                "height": 1440,
                "width": 2560,
                "fps": 60,
                "vcodec": "av01.0.12M.10",
                "acodec": "none",
                "protocol": "https",
                "tbr": 13900,
            },
            # 4K (2160p) HLS vs direct VP9 vs AV1
            {
                "format_id": "642",
                "url": "https://cdn.example/2160_vp9.m3u8",
                "height": 2160,
                "width": 3840,
                "fps": 60,
                "vcodec": "vp09.02.51.10",
                "acodec": "none",
                "protocol": "m3u8_native",
                "tbr": 32500,
            },
            {
                "format_id": "315",
                "url": "https://cdn.example/2160_vp9.webm",
                "height": 2160,
                "width": 3840,
                "fps": 60,
                "vcodec": "vp9",
                "acodec": "none",
                "protocol": "https",
                "tbr": 24000,
            },
            {
                "format_id": "701",
                "url": "https://cdn.example/2160_av1.mp4",
                "height": 2160,
                "width": 3840,
                "fps": 60,
                "vcodec": "av01.0.13M.10",
                "acodec": "none",
                "protocol": "https",
                "tbr": 24600,
            },
            # Audio tracks: DRC AAC, normal AAC, Opus
            {
                "format_id": "140-drc",
                "url": "https://cdn.example/audio_140_drc.m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "protocol": "https",
                "abr": 129.5,
                "asr": 44100,
            },
            {
                "format_id": "140",
                "url": "https://cdn.example/audio_140.m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "protocol": "https",
                "abr": 129.4,
                "asr": 44100,
            },
            {
                "format_id": "251",
                "url": "https://cdn.example/audio_251.webm",
                "vcodec": "none",
                "acodec": "opus",
                "protocol": "https",
                "abr": 133.0,
                "asr": 48000,
            },
        ],
    }


class TestQualitySelector(unittest.TestCase):
    def test_quality_tier_selection_and_caps(self) -> None:
        info = _sample_yt_info()
        info["formats"].extend(
            [
                {
                    "format_id": "571",
                    "url": "https://cdn.example/4320_av1.mp4",
                    "height": 4320,
                    "width": 7680,
                    "fps": 60,
                    "vcodec": "av01.0.16M.10",
                    "acodec": "none",
                    "protocol": "https",
                    "tbr": 50000,
                },
                {
                    "format_id": "298",
                    "url": "https://cdn.example/720_h264.mp4",
                    "height": 720,
                    "width": 1280,
                    "fps": 60,
                    "vcodec": "avc1.4d4020",
                    "acodec": "none",
                    "protocol": "https",
                    "tbr": 2200,
                },
            ]
        )

        sel_4k = select_best_streams(info, "4k")
        self.assertTrue(sel_4k.is_adaptive)
        self.assertEqual((sel_4k.video_format_id, sel_4k.height, sel_4k.audio_format_id), ("315", 2160, "140"))
        self.assertEqual((sel_4k.container, sel_4k.mime_type), ("matroska", "video/x-matroska"))

        self.assertEqual(select_best_streams(info, "best").height, 4320)
        self.assertEqual(select_best_streams(info, "1440p").video_format_id, "308")
        sel_1080 = select_best_streams(info, "1080p")
        self.assertEqual(sel_1080.video_format_id, "299")
        self.assertTrue(sel_1080.video_codec.startswith("avc1"))
        self.assertEqual(select_best_streams(info, "720p").video_format_id, "298")

        with self.assertRaises(ValueError):
            select_best_streams(info, "480p")

    def test_progressive_and_fmp4_selection(self) -> None:
        sel_fmp4 = select_best_streams(_sample_yt_info(), "1080p", prefer_fmp4=True)
        self.assertEqual((sel_fmp4.container, sel_fmp4.mime_type), ("mp4", "video/mp4"))
        sel_4k = select_best_streams(_sample_yt_info(), "4k", prefer_fmp4=True)
        self.assertEqual((sel_4k.container, sel_4k.mime_type), ("matroska", "video/x-matroska"))

        prog_info = {
            "id": "prog1234567",
            "formats": [
                {
                    "format_id": "22",
                    "url": "https://cdn.example/720_prog.mp4",
                    "height": 720,
                    "width": 1280,
                    "fps": 30,
                    "vcodec": "avc1.64001F",
                    "acodec": "mp4a.40.2",
                    "protocol": "https",
                    "tbr": 2200,
                }
            ],
        }
        prog = select_best_streams(prog_info, "4k")
        self.assertFalse(prog.is_adaptive)
        self.assertIsNone(prog.audio_url)
        self.assertEqual(prog.height, 720)

    def test_extract_video_id_variants(self) -> None:
        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/watch?v=LXb3EKWsInQ&t=12s"), "LXb3EKWsInQ")
        self.assertEqual(extract_youtube_video_id("https://youtu.be/LXb3EKWsInQ"), "LXb3EKWsInQ")
        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/shorts/LXb3EKWsInQ"), "LXb3EKWsInQ")
        self.assertEqual(extract_youtube_video_id("https://m.youtube.com/live/LXb3EKWsInQ?feature=share"), "LXb3EKWsInQ")
        self.assertIsNone(extract_youtube_video_id("https://example.com/video.mp4"))


class TestSponsorBlock(unittest.IsolatedAsyncioTestCase):
    def test_parse_and_sort_segments(self) -> None:
        raw = [
            {"category": "selfpromo", "actionType": "skip", "segment": [120.5, 145.0], "UUID": "u2"},
            {"category": "sponsor", "actionType": "skip", "segment": [15.0, 42.25], "UUID": "u1"},
            {"category": "sponsor", "actionType": "mute", "segment": [50.0, 60.0], "UUID": "u-mute"},
            {"category": "intro", "actionType": "skip", "segment": [10.0, 10.0], "UUID": "u-empty"},
            {"category": "intro", "actionType": "skip", "segment": [-2.0, 5.0], "UUID": "u-neg"},
        ]
        segs = parse_sponsorblock_segments(raw)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0].uuid, "u1")
        self.assertEqual(segs[0].start, 15.0)
        self.assertEqual(segs[0].end, 42.25)
        self.assertEqual(segs[1].uuid, "u2")

    def test_find_matching_segment_respects_margin_and_skipped(self) -> None:
        segs = [
            SponsorSegment(start=15.0, end=42.0, category="sponsor", uuid="u1"),
            SponsorSegment(start=100.0, end=120.0, category="interaction", uuid="u2"),
        ]
        self.assertIsNone(find_matching_sponsor_segment(14.9, segs))
        hit = find_matching_sponsor_segment(20.0, segs)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit.uuid, "u1")

        # Within margin of end -> do not re-trigger
        self.assertIsNone(find_matching_sponsor_segment(41.9, segs, margin=0.25))
        # Already skipped -> ignored
        self.assertIsNone(find_matching_sponsor_segment(20.0, segs, skipped_keys={"u1"}))

    async def test_fetch_sponsorblock_404_and_timeout_tolerant(self) -> None:
        mock_resp_404 = MagicMock(status_code=404)
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = mock_resp_404

        with patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client):
            segs = await fetch_sponsorblock_segments("LXb3EKWsInQ", proxy_url="http://172.19.0.1:12450")
        self.assertEqual(segs, [])

        mock_client_err = AsyncMock()
        mock_client_err.__aenter__.return_value = mock_client_err
        mock_client_err.get.side_effect = httpx.TimeoutException("timed out")

        with patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client_err):
            segs_timeout = await fetch_sponsorblock_segments("LXb3EKWsInQ", proxy_url="http://172.19.0.1:12450")
        self.assertEqual(segs_timeout, [])


class TestAutoRouteAndHealth(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        clear_extract_info_cache()

    def tearDown(self) -> None:
        clear_extract_info_cache()

    async def test_extract_and_sponsorblock_follow_network_router(self) -> None:
        fake_yt_dict = _sample_yt_info()
        captured_ydl_opts: list[dict[str, Any]] = []

        class _DummyYDL:
            def __init__(self, opts: dict[str, Any]) -> None:
                captured_ydl_opts.append(dict(opts))

            def __enter__(self) -> "_DummyYDL":
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict[str, Any]:
                return fake_yt_dict

        # Direct route -> yt-dlp gets proxy="" and SponsorBlock gets proxy=None, trust_env=False
        direct_decision = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="no_system_proxy")
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = MagicMock(status_code=404)

        with (
            patch("backend.youtube.extract.extractor.select_http_route", new=AsyncMock(return_value=direct_decision)),
            patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_DummyYDL),
            patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client) as mock_httpx,
        ):
            await extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="720p")
            await fetch_sponsorblock_segments("LXb3EKWsInQ")

        self.assertEqual(captured_ydl_opts[-1]["proxy"], "")
        self.assertIsNone(mock_httpx.call_args.kwargs["proxy"])
        self.assertIs(mock_httpx.call_args.kwargs["trust_env"], False)

        # Proxy route -> yt-dlp & SponsorBlock receive decision.proxy_url
        proxy_decision = RouteDecision(
            use_proxy=True,
            proxy_url="http://127.0.0.1:7890",
            route="proxy",
            reason="proxy_faster",
        )
        with (
            patch("backend.youtube.extract.extractor.select_http_route", new=AsyncMock(return_value=proxy_decision)),
            patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_DummyYDL),
            patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client) as mock_httpx,
        ):
            await extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="1080p")
            await fetch_sponsorblock_segments("LXb3EKWsInQ")

        self.assertEqual(captured_ydl_opts[-1]["proxy"], "http://127.0.0.1:7890")
        self.assertEqual(mock_httpx.call_args.kwargs["proxy"], "http://127.0.0.1:7890")
        self.assertIs(mock_httpx.call_args.kwargs["trust_env"], False)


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
