"""Unit tests for backend.youtube_engine (stdlib unittest)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.network_router import RouteDecision
from backend.youtube_engine import (
    HLS_MAX_AHEAD_SEGMENTS,
    HLS_TEMP_ROOT,
    MPEGTS_NULL_PACKET,
    SelectedStreams,
    SponsorSegment,
    YouTubeEngine,
    YouTubeStreamSession,
    YouTubeVideoInfo,
    _normalized_tier_height,
    build_ffmpeg_command,
    build_ffmpeg_hls_command,
    build_hls_vod_manifest,
    clear_extract_info_cache,
    compute_hls_segment_durations,
    extract_video_info,
    extract_youtube_video_id,
    fetch_sponsorblock_segments,
    find_matching_sponsor_segment,
    is_hls_mpegts_compatible,
    parse_sponsorblock_segments,
    router,
    select_best_streams,
    youtube_engine,
)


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

        with patch("backend.youtube_engine.httpx.AsyncClient", return_value=mock_client):
            segs = await fetch_sponsorblock_segments("LXb3EKWsInQ", proxy_url="http://172.19.0.1:12450")
        self.assertEqual(segs, [])

        mock_client_err = AsyncMock()
        mock_client_err.__aenter__.return_value = mock_client_err
        mock_client_err.get.side_effect = httpx.TimeoutException("timed out")

        with patch("backend.youtube_engine.httpx.AsyncClient", return_value=mock_client_err):
            segs_timeout = await fetch_sponsorblock_segments("LXb3EKWsInQ", proxy_url="http://172.19.0.1:12450")
        self.assertEqual(segs_timeout, [])


class TestFfmpegCommandBuilder(unittest.TestCase):
    def test_adaptive_command_flags_and_virtual_seek(self) -> None:
        cmd = build_ffmpeg_command(
            "https://rr.example/v",
            audio_url="https://rr.example/a",
            start_sec=0.0,
            proxy_url="http://172.19.0.1:12450",
            ffmpeg_bin="ffmpeg",
        )
        self.assertEqual(cmd[0], "ffmpeg")
        for flag in (
            "-http_proxy",
            "-reconnect",
            "-reconnect_streamed",
            "-reconnect_on_network_error",
            "-rw_timeout",
            "-multiple_requests",
            "-thread_queue_size",
        ):
            self.assertEqual(cmd.count(flag), 2)
        self.assertNotIn("-ss", cmd)
        self.assertEqual(cmd[cmd.index("-c") + 1], "copy")
        self.assertEqual(cmd[cmd.index("-f") + 1], "matroska")
        self.assertEqual(cmd[-1], "pipe:1")

        seek_cmd = build_ffmpeg_command(
            "https://rr.example/v",
            audio_url="https://rr.example/a",
            start_sec=125.5,
            proxy_url="http://172.19.0.1:12450",
            ffmpeg_bin="ffmpeg",
        )
        self.assertEqual(seek_cmd.count("-ss"), 2)
        first_i = seek_cmd.index("-i")
        second_i = seek_cmd.index("-i", first_i + 1)
        self.assertEqual(seek_cmd[first_i - 2 : first_i], ["-ss", "125.500"])
        self.assertEqual(seek_cmd[second_i - 2 : second_i], ["-ss", "125.500"])
        self.assertEqual(seek_cmd[first_i - 4 : first_i - 2], ["-http_proxy", "http://172.19.0.1:12450"])
        self.assertEqual(seek_cmd[second_i - 4 : second_i - 2], ["-http_proxy", "http://172.19.0.1:12450"])

    def test_progressive_without_proxy_and_fmp4(self) -> None:
        cmd = build_ffmpeg_command(
            "https://rr.example/prog.mp4",
            audio_url=None,
            start_sec=10.0,
            proxy_url="",
            container="mp4",
            ffmpeg_bin="ffmpeg",
        )
        self.assertNotIn("-http_proxy", cmd)
        self.assertEqual(cmd.count("-i"), 1)
        self.assertEqual(cmd.count("-ss"), 1)
        self.assertIn("0:a:0?", cmd)
        self.assertEqual(cmd[cmd.index("-f") + 1], "mp4")
        self.assertIn("-movflags", cmd)


class TestEngineVirtualSeekAndLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_cast_and_virtual_seek_flow(self) -> None:
        engine = YouTubeEngine()
        await engine.start()

        fake_info = YouTubeVideoInfo(
            video_id="LXb3EKWsInQ",
            url="https://www.youtube.com/watch?v=LXb3EKWsInQ",
            title="Costa Rica 4K",
            uploader="Creator",
            duration=314.0,
            thumbnail="https://i.ytimg.com/vi/LXb3EKWsInQ/maxresdefault.jpg",
            requested_quality="4k",
            streams=SelectedStreams(
                video_url="https://rr.example/video",
                audio_url="https://rr.example/audio",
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
        fake_segments = [
            SponsorSegment(start=0.0, end=8.5, category="intro", uuid="intro-1"),
            SponsorSegment(start=60.0, end=90.0, category="sponsor", uuid="sp-1"),
        ]
        fake_status = {
            "connected": True,
            "transport_state": "PLAYING",
            "position": 8.5,
            "duration": 314.0,
            "media": {"source_type": "youtube", "title": "Costa Rica 4K", "url": "http://192.168.1.10:8000/api/youtube/stream/abc"},
        }

        with (
            patch(
                "backend.youtube_engine.select_http_route",
                new=AsyncMock(
                    return_value=RouteDecision(
                        use_proxy=False,
                        proxy_url=None,
                        route="direct",
                        reason="no_system_proxy",
                    )
                ),
            ),
            patch("backend.youtube_engine.extract_video_info", new=AsyncMock(return_value=fake_info)),
            patch("backend.youtube_engine.fetch_sponsorblock_segments", new=AsyncMock(return_value=fake_segments)),
            patch("backend.youtube_engine.dlna_controller.cast_url", new=AsyncMock(return_value=fake_status)) as mock_cast,
            patch("backend.youtube_engine.dlna_controller.get_status", return_value=fake_status),
        ):
            status = await engine.cast_youtube(
                "https://www.youtube.com/watch?v=LXb3EKWsInQ",
                quality="4k",
                sponsorblock=True,
            )
            self.assertEqual(status["transport_state"], "PLAYING")
            self.assertEqual(mock_cast.await_count, 1)
            cast_args, cast_kwargs = mock_cast.call_args
            self.assertIn("/api/youtube/stream/", cast_args[0])
            self.assertIn("start=8.50", cast_args[0])
            self.assertEqual(cast_kwargs["mime_type"], "video/x-matroska")
            self.assertEqual(cast_kwargs["source_type"], "youtube")
            self.assertEqual(cast_kwargs["virtual_offset"], 8.5)
            self.assertEqual(cast_kwargs["virtual_duration"], 314.0)

            # Virtual seek to 95.0s should re-cut stream with virtual_offset=95.0 & rev=1
            seek_status = await engine.handle_virtual_seek(95.0)
            self.assertIsNotNone(seek_status)
            self.assertEqual(mock_cast.await_count, 2)
            seek_args, seek_kwargs = mock_cast.call_args
            self.assertIn("start=95.00", seek_args[0])
            self.assertIn("rev=1", seek_args[0])
            self.assertEqual(seek_kwargs["virtual_offset"], 95.0)

        await engine.stop()
        self.assertIsNone(await engine.handle_virtual_seek(42.0))

    async def test_sponsorblock_watcher_triggers_virtual_seek(self) -> None:
        engine = YouTubeEngine()
        session = YouTubeStreamSession(
            session_id="watchsess1234567",
            source_url="https://www.youtube.com/watch?v=LXb3EKWsInQ",
            video_id="LXb3EKWsInQ",
            title="Test",
            quality="4k",
            duration=300.0,
            video_url="https://rr.example/v",
            audio_url="https://rr.example/a",
            is_adaptive=True,
            video_codec="vp9",
            audio_codec="mp4a.40.2",
            resolution="3840x2160",
            sponsorblock_enabled=True,
            sponsor_segments=[SponsorSegment(start=60.0, end=88.5, category="sponsor", uuid="sp-99")],
        )
        engine._active_session = session
        triggered = asyncio.Event()

        async def _fake_seek(target: float) -> dict[str, Any]:
            triggered.set()
            return {"position": target}

        status_in_sponsor = {
            "transport_state": "PLAYING",
            "position": 65.0,
            "media": {"source_type": "youtube"},
        }
        orig_sleep = asyncio.sleep

        async def _fast_sleep(_sec: float) -> None:
            await orig_sleep(0.01)

        with (
            patch("backend.youtube_engine.asyncio.sleep", side_effect=_fast_sleep),
            patch("backend.youtube_engine.dlna_controller.get_status", return_value=status_in_sponsor),
            patch.object(engine, "handle_virtual_seek", side_effect=_fake_seek) as mock_seek,
        ):
            engine._start_watcher(session)
            await asyncio.wait_for(triggered.wait(), timeout=1.0)
            mock_seek.assert_awaited_once_with(88.5)
            self.assertIn("sp-99", session.skipped_segments)

        await engine.stop()

    async def test_new_stream_terminates_previous_ffmpeg_process(self) -> None:
        engine = YouTubeEngine()
        old_proc = MagicMock()
        old_proc.returncode = None
        old_proc.terminate = MagicMock()
        old_proc.kill = MagicMock()
        old_proc.wait = AsyncMock(return_value=0)
        old_proc.stdout = AsyncMock()
        async def wait_for_data(_size):
            await asyncio.Event().wait()
        old_proc.stdout.read.side_effect = wait_for_data
        old_proc.stderr = None

        session = YouTubeStreamSession(
            session_id="procsess12345678",
            source_url="https://www.youtube.com/watch?v=LXb3EKWsInQ",
            video_id="LXb3EKWsInQ",
            title="Test",
            quality="4k",
            duration=300.0,
            video_url="https://rr.example/v",
            audio_url="https://rr.example/a",
            is_adaptive=True,
            video_codec="vp9",
            audio_codec="mp4a.40.2",
            resolution="3840x2160",
        )
        engine._store_session(session)

        new_stdout = AsyncMock()
        new_stdout.read.side_effect = [b"bytes", b""]
        new_stderr = AsyncMock()
        new_stderr.readline.side_effect = [b""]
        new_proc = MagicMock()
        new_proc.stdout = new_stdout
        new_proc.stderr = new_stderr
        new_proc.returncode = None
        new_proc.terminate = MagicMock()
        new_proc.kill = MagicMock()
        new_proc.wait = AsyncMock(return_value=0)

        with patch("backend.youtube_engine.asyncio.create_subprocess_exec", new=AsyncMock(side_effect=[old_proc, new_proc])):
            await engine._open_mux(session, 0, claim=True)
            await asyncio.sleep(0)
            chunks = [chunk async for chunk in engine.stream_session("procsess12345678")]

        self.assertEqual(chunks, [b"bytes"])
        old_proc.terminate.assert_called_once()
        new_proc.terminate.assert_called_once()
        await engine.stop()


class TestFastAPIEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)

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
            patch("backend.youtube_engine.extract_video_info", new=AsyncMock(return_value=fake_info)),
            patch("backend.youtube_engine.fetch_sponsorblock_segments", new=AsyncMock(return_value=[])),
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
        with patch("backend.youtube_engine.asyncio.create_subprocess_exec") as mock_exec:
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

        with patch("backend.youtube_engine.asyncio.create_subprocess_exec", new=AsyncMock(return_value=fake_proc)):
            get_resp = self.client.get("/api/youtube/stream/testsession1234?start=12.5")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.content, b"\x1a\x45\xdf\xa3chunk1chunk2")
        fake_proc.terminate.assert_called()


class TestVirtualVodHls(unittest.IsolatedAsyncioTestCase):
    def test_hls_mpegts_compatibility_matrix(self) -> None:
        self.assertTrue(is_hls_mpegts_compatible("avc1.64002A", "mp4a.40.2", 314.0))
        self.assertTrue(is_hls_mpegts_compatible("hvc1.1.6.L150", "mp4a.40.2", 120.0))
        self.assertTrue(is_hls_mpegts_compatible("hev1.1.6.L120", "aac", 60.0))
        self.assertFalse(is_hls_mpegts_compatible("vp9", "mp4a.40.2", 314.0))
        self.assertFalse(is_hls_mpegts_compatible("av01.0.13M.10", "mp4a.40.2", 314.0))
        self.assertFalse(is_hls_mpegts_compatible("avc1.64002A", "opus", 314.0))
        self.assertFalse(is_hls_mpegts_compatible("avc1.64002A", "mp4a.40.2", 0.0))
        self.assertFalse(is_hls_mpegts_compatible("avc1.64002A", "mp4a.40.2", 314.0, is_live=True))

    def test_build_hls_vod_manifest_exact_durations(self) -> None:
        durs = compute_hls_segment_durations(314.0)
        self.assertEqual(len(durs), 79)
        self.assertEqual(durs[0], 4.0)
        self.assertEqual(durs[-1], 2.0)
        self.assertAlmostEqual(sum(durs), 314.0, places=3)

        manifest = build_hls_vod_manifest(314.0)
        self.assertIn("#EXT-X-PLAYLIST-TYPE:VOD", manifest)
        self.assertIn("#EXT-X-TARGETDURATION:10", manifest)
        self.assertIn("#EXTINF:4.000,\nseg_0.ts", manifest)
        self.assertIn("#EXTINF:2.000,\nseg_78.ts", manifest)
        self.assertTrue(manifest.strip().endswith("#EXT-X-ENDLIST"))

        exact_mult = compute_hls_segment_durations(30.0, seg_duration=10)
        self.assertEqual(exact_mult, [10.0, 10.0, 10.0])

        long_vod = compute_hls_segment_durations(8241.0)  # 02:17:21
        self.assertEqual(len(long_vod), 2061)
        self.assertEqual(long_vod[-1], 1.0)

    def test_build_ffmpeg_hls_command_flags(self) -> None:
        cmd = build_ffmpeg_hls_command(
            "https://rr.example/v.mp4",
            Path("/tmp/hls_sess"),
            audio_url="https://rr.example/a.m4a",
            start_index=12,
            proxy_url="http://127.0.0.1:7890",
            ffmpeg_bin="ffmpeg",
        )
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertEqual(cmd.count("-ss"), 2)
        self.assertEqual(cmd.count("-http_proxy"), 2)
        self.assertIn("48.000", cmd)
        self.assertEqual(cmd[cmd.index("-c") + 1], "copy")
        self.assertEqual(cmd[cmd.index("-avoid_negative_ts") + 1], "disabled")
        self.assertEqual(cmd[cmd.index("-f") + 1], "hls")
        self.assertEqual(cmd[cmd.index("-hls_time") + 1], "4")
        self.assertEqual(cmd[cmd.index("-hls_list_size") + 1], "0")
        self.assertEqual(cmd[cmd.index("-hls_segment_type") + 1], "mpegts")
        self.assertEqual(cmd[cmd.index("-hls_flags") + 1], "independent_segments+temp_file")
        self.assertEqual(cmd[cmd.index("-start_number") + 1], "12")
        self.assertEqual(cmd[cmd.index("-output_ts_offset") + 1], "48.000")
        self.assertTrue(cmd[cmd.index("-hls_segment_filename") + 1].endswith("seg_%d.ts"))
        self.assertTrue(any(arg.endswith("live.m3u8") for arg in cmd))
        self.assertEqual(cmd[-5:], ["-f", "framecrc", "-flush_packets", "1", "pipe:1"])

        cmd_direct = build_ffmpeg_hls_command(
            "https://rr.example/v.mp4",
            Path("/tmp/hls_sess"),
            start_index=0,
            proxy_url=None,
            ffmpeg_bin="ffmpeg",
        )
        self.assertNotIn("-http_proxy", cmd_direct)
        self.assertNotIn("-ss", cmd_direct)
        self.assertEqual(cmd_direct[cmd_direct.index("-hls_segment_options") + 1], "avoid_negative_ts=disabled")
        self.assertEqual(cmd_direct[cmd_direct.index("-start_number") + 1], "0")
        self.assertEqual(cmd_direct[cmd_direct.index("-output_ts_offset") + 1], "0.000")

    async def test_cast_1080p_h264_uses_virtual_vod_hls_and_native_seek(self) -> None:
        engine = YouTubeEngine()
        await engine.start()

        fake_info = YouTubeVideoInfo(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            title="1080p H264 Video",
            uploader="Creator",
            duration=314.0,
            thumbnail="",
            requested_quality="1080p",
            streams=SelectedStreams(
                video_url="https://rr.example/1080_h264.mp4",
                audio_url="https://rr.example/audio_aac.m4a",
                is_adaptive=True,
                video_format_id="299",
                audio_format_id="140",
                video_codec="avc1.64002A",
                audio_codec="mp4a.40.2",
                width=1920,
                height=1080,
                fps=60.0,
                tbr=4200.0,
                protocol="https",
            ),
            available_heights=[1080, 720],
        )
        fake_status = {
            "connected": True,
            "transport_state": "PLAYING",
            "position": 0.0,
            "duration": 314.0,
            "media": {"source_type": "youtube", "title": "1080p H264 Video"},
        }

        with (
            patch(
                "backend.youtube_engine.select_http_route",
                new=AsyncMock(
                    return_value=RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="proxy_faster",
                    )
                ),
            ),
            patch("backend.youtube_engine.extract_video_info", new=AsyncMock(return_value=fake_info)),
            patch("backend.youtube_engine.fetch_sponsorblock_segments", new=AsyncMock(return_value=[])),
            patch("backend.youtube_engine.dlna_controller.cast_url", new=AsyncMock(return_value=fake_status)) as mock_cast,
            patch("backend.youtube_engine.dlna_controller.seek", new=AsyncMock(return_value={**fake_status, "position": 120.0})) as mock_seek,
            patch("backend.youtube_engine.dlna_controller.get_status", return_value=fake_status),
        ):
            cast_res = await engine.cast_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ", quality="1080p")
            cast_args, cast_kwargs = mock_cast.call_args
            self.assertRegex(cast_args[0], r"/api/youtube/hls/[0-9a-f]+/index\.m3u8$")
            self.assertEqual(cast_kwargs["mime_type"], "application/vnd.apple.mpegurl")
            self.assertEqual(cast_kwargs["virtual_offset"], 0.0)
            self.assertEqual(cast_kwargs["virtual_duration"], 314.0)
            self.assertEqual(cast_kwargs["extra"]["upstream_url"], "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertIsNotNone(cast_res.get("stream_health"))
            self.assertEqual(cast_res["stream_health"]["mode"], "hls")
            self.assertEqual(cast_res["stream_health"]["route"], "proxy")

            sess = engine.get_active_session()
            self.assertIsNotNone(sess)
            assert sess is not None
            self.assertEqual(sess.mode, "hls")
            self.assertEqual(sess.route, "proxy")
            self.assertEqual(sess.proxy_url, "http://127.0.0.1:7890")
            self.assertEqual(sess.hls_segment_count, 79)

            # Native DLNA seek is attempted first in HLS mode
            res = await engine.handle_virtual_seek(120.0)
            self.assertIsNotNone(res)
            mock_seek.assert_awaited_once_with(120.0)
            self.assertEqual(mock_cast.await_count, 1)

            # If native DLNA seek fails, gracefully fall back to re-cast with start_position
            mock_seek.side_effect = RuntimeError("TV rejected Seek")
            res2 = await engine.handle_virtual_seek(200.0)
            self.assertIsNotNone(res2)
            self.assertEqual(mock_cast.await_count, 2)
            _, fb_kwargs = mock_cast.call_args
            self.assertEqual(fb_kwargs["start_position"], 200.0)
            self.assertEqual(fb_kwargs["virtual_offset"], 0.0)

        await engine.stop()

    def test_hls_disk_hygiene_prunes_old_segments(self) -> None:
        engine = YouTubeEngine()
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            for i in range(10):
                (work / f"seg_{i}.ts").write_bytes(b"\x47" * 188)
            engine._prune_hls_segments(work, keep_center=7, session_id="s1")
            remaining = sorted(p.name for p in work.glob("seg_*.ts"))
            # Segments < 7 - 3 (i.e., 0, 1, 2, 3) must be deleted; 4..9 kept
            self.assertEqual(remaining, [f"seg_{i}.ts" for i in range(4, 10)])

    async def test_packet_speed_before_first_segment_and_after_stall(self) -> None:
        engine = YouTubeEngine()
        session = YouTubeStreamSession(
            session_id="packet-speed", source_url="test", video_id="test", title="test",
            quality="720p", duration=60, video_url="test", audio_url=None, is_adaptive=False,
            video_codec="avc1", audio_codec="mp4a", resolution="1280x720", mode="hls",
        )
        engine._active_session = session
        health = engine._init_health(session)
        health.started_at = time.monotonic() - 5
        proc = MagicMock()
        proc.stdout = AsyncMock()
        proc.stdout.read.side_effect = [
            b"#format: frame checksums\n0, 0, 0, 32, 60",
            b"0000, 0x01\n1, 0, 0, 512, 30000, 0x02, F=0x0\n", b"",
        ]
        await engine._track_hls_packets(proc, health)
        self.assertEqual(engine.get_stream_health()["speed_bps"], 210000)
        with patch("backend.youtube_engine.time.monotonic", return_value=time.monotonic() + 4):
            self.assertEqual(engine.get_stream_health()["speed_bps"], 0)

    async def test_hls_jump_seek_restarts_ffmpeg_and_popen_fallback(self) -> None:
        """Jumping outside [start, written+4] terminates old FFmpeg, clears stale segs, and supports Popen fallback."""
        engine = YouTubeEngine()
        sid = "jumpseektest0001"
        session = YouTubeStreamSession(
            session_id=sid,
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            video_id="dQw4w9WgXcQ",
            title="Jump Test",
            quality="1080p",
            duration=300.0,
            video_url="https://rr.example/v.mp4",
            audio_url="https://rr.example/a.m4a",
            is_adaptive=True,
            video_codec="avc1.64002A",
            audio_codec="mp4a.40.2",
            resolution="1920x1080",
            container="hls",
            mime_type="application/vnd.apple.mpegurl",
            mode="hls",
            route="direct",
            hls_segment_count=30,
        )
        engine._store_session(session)
        engine._active_session = session
        engine._init_health(session)

        work_dir = HLS_TEMP_ROOT / sid
        spawned_cmds: list[list[str]] = []
        real_popen_cls = subprocess.Popen

        def _fake_popen(cmd: list[str], **_kwargs: Any) -> MagicMock:
            spawned_cmds.append(list(cmd))
            start_num = int(cmd[cmd.index("-start_number") + 1])
            work_dir.mkdir(parents=True, exist_ok=True)
            # Only the first segment has been atomically published.
            (work_dir / f"seg_{start_num}.ts").write_bytes(b"\x47" * 376)
            (work_dir / f"seg_{start_num + 1}.ts.tmp").write_bytes(b"\x47" * 376)

            proc = MagicMock(spec=real_popen_cls)
            proc.stdout = None
            proc.poll.return_value = None  # still running
            proc.returncode = None
            proc.stderr = MagicMock()
            proc.stderr.readline.return_value = b""
            proc.stderr.close = MagicMock()
            proc.terminate = MagicMock()
            proc.kill = MagicMock()
            proc.wait = MagicMock(return_value=0)
            return proc

        try:
            with (
                patch(
                    "backend.youtube_engine.asyncio.create_subprocess_exec",
                    new=AsyncMock(side_effect=NotImplementedError("SelectorEventLoop")),
                ),
                patch("backend.youtube_engine.subprocess.Popen", side_effect=_fake_popen) as mock_popen,
            ):
                # First request seg_0 -> spawns FFmpeg at start_number=0 via Popen fallback
                p0 = await engine.ensure_hls_segment(sid, 0, timeout=2.0)
                self.assertEqual(p0.name, "seg_0.ts")
                self.assertEqual(mock_popen.call_count, 1)
                with self.assertRaises(TimeoutError):
                    await engine.ensure_hls_segment(sid, 1, timeout=0)
                self.assertEqual(engine.get_stream_health()["buffer_sec"], 0)
                first_proc = engine._hls_state.proc  # type: ignore[union-attr]

                # Jump outside [0, 1 + 4] to seg_20 -> must terminate first_proc, clear stale segs, restart at 20
                p20 = await engine.ensure_hls_segment(sid, 20, timeout=2.0)
                self.assertEqual(p20.name, "seg_20.ts")
                self.assertEqual(mock_popen.call_count, 2)
                first_proc.terminate.assert_called_once()  # type: ignore[union-attr]
                self.assertFalse((work_dir / "seg_0.ts").exists())
                self.assertEqual(spawned_cmds[1][spawned_cmds[1].index("-start_number") + 1], "20")
                self.assertEqual(spawned_cmds[1][spawned_cmds[1].index("-output_ts_offset") + 1], "80.000")
                self.assertIn("80.000", spawned_cmds[1])
        finally:
            await engine.stop()

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg binary not installed")
    async def test_real_ffmpeg_hls_endpoints_and_seek_jump(self) -> None:
        """End-to-end test using real FFmpeg to segment synthetic H.264+AAC into Virtual VOD HLS."""
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        with tempfile.TemporaryDirectory() as td:
            src_mp4 = Path(td) / "synthetic.mp4"
            gen = subprocess.run(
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
                head_m3u8 = client.head(f"/api/youtube/hls/{sid}/index.m3u8")
                self.assertEqual(head_m3u8.status_code, 200)
                self.assertIn("application/vnd.apple.mpegurl", head_m3u8.headers["content-type"])

                get_m3u8 = client.get(f"/api/youtube/hls/{sid}/index.m3u8")
                self.assertEqual(get_m3u8.status_code, 200)
                self.assertIn("#EXT-X-PLAYLIST-TYPE:VOD", get_m3u8.text)
                self.assertIn("seg_0.ts", get_m3u8.text)
                self.assertIn("seg_2.ts", get_m3u8.text)
                self.assertIn("#EXT-X-ENDLIST", get_m3u8.text)

                # 2) Sequential segments seg_0.ts, seg_1.ts, seg_2.ts
                r0 = client.get(f"/api/youtube/hls/{sid}/seg_0.ts")
                self.assertEqual(r0.status_code, 200)
                self.assertEqual(r0.headers["content-type"], "video/mp2t")
                self.assertEqual(int(r0.headers["content-length"]), len(r0.content))
                self.assertGreater(len(r0.content), 188)
                self.assertEqual(r0.content[0], 0x47)  # MPEG-TS sync byte

                # Byte-range request on cached seg_0.ts
                r0_range = client.get(f"/api/youtube/hls/{sid}/seg_0.ts", headers={"Range": "bytes=0-187"})
                self.assertEqual(r0_range.status_code, 206)
                self.assertEqual(len(r0_range.content), 188)
                self.assertEqual(r0_range.content[0], 0x47)

                # HEAD on seg_1.ts
                h1 = client.head(f"/api/youtube/hls/{sid}/seg_1.ts")
                self.assertEqual(h1.status_code, 200)
                self.assertEqual(h1.headers["content-type"], "video/mp2t")
                self.assertGreater(int(h1.headers["content-length"]), 188)

                # Out-of-range segment -> 404
                r_oob = client.get(f"/api/youtube/hls/{sid}/seg_99.ts")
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
                r2 = client.get(f"/api/youtube/hls/{sid}/seg_2.ts")
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.content[0], 0x47)

                # 4) stop_current_stream cleanly deletes temp dir
                await youtube_engine.stop_current_stream()
                self.assertFalse(work_dir.exists())
                self.assertIsNone(youtube_engine.get_stream_health())
            finally:
                await youtube_engine.stop()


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
            patch("backend.youtube_engine.select_http_route", new=AsyncMock(return_value=direct_decision)),
            patch("backend.youtube_engine.yt_dlp.YoutubeDL", side_effect=_DummyYDL),
            patch("backend.youtube_engine.httpx.AsyncClient", return_value=mock_client) as mock_httpx,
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
            patch("backend.youtube_engine.select_http_route", new=AsyncMock(return_value=proxy_decision)),
            patch("backend.youtube_engine.yt_dlp.YoutubeDL", side_effect=_DummyYDL),
            patch("backend.youtube_engine.httpx.AsyncClient", return_value=mock_client) as mock_httpx,
        ):
            await extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="1080p")
            await fetch_sponsorblock_segments("LXb3EKWsInQ")

        self.assertEqual(captured_ydl_opts[-1]["proxy"], "http://127.0.0.1:7890")
        self.assertEqual(mock_httpx.call_args.kwargs["proxy"], "http://127.0.0.1:7890")
        self.assertIs(mock_httpx.call_args.kwargs["trust_env"], False)

    async def test_stream_health_states_and_calm_hints(self) -> None:
        engine = YouTubeEngine()
        self.assertIsNone(engine.get_stream_health())

        session = YouTubeStreamSession(
            session_id="healthsess000001",
            source_url="https://www.youtube.com/watch?v=LXb3EKWsInQ",
            video_id="LXb3EKWsInQ",
            title="4K Test",
            quality="4k",
            duration=300.0,
            video_url="https://rr.example/v",
            audio_url="https://rr.example/a",
            is_adaptive=True,
            video_codec="vp9",
            audio_codec="mp4a.40.2",
            resolution="3840x2160",
            mode="mkv",
            route="direct",
            height=2160,
            tbr_kbps=16000.0,  # ~2.0 MB/s target
        )
        engine._active_session = session
        health = engine._init_health(session)

        # 1) Initial startup with empty buffer -> buffering, no hint
        h_buf = engine.get_stream_health()
        self.assertIsNotNone(h_buf)
        assert h_buf is not None
        self.assertEqual(h_buf["status"], "buffering")
        self.assertIsNone(h_buf["hint"])
        self.assertEqual(h_buf["route"], "direct")
        self.assertEqual(h_buf["mode"], "mkv")

        # 2) Healthy high buffer + good throughput
        health.buffered_bytes = 128 * 1024 * 1024
        engine._record_speed_sample(health, 9 * 1024 * 1024)
        h_ok = engine.get_stream_health()
        assert h_ok is not None
        self.assertEqual(h_ok["status"], "healthy")
        self.assertEqual(h_ok["buffer_pct"], 50)
        self.assertIsNone(h_ok["hint"])

        # 3) Slow ingest after >4s with low buffer -> slow + calm hint without proxy/梯子 jargon
        health.started_at = time.monotonic() - 10.0
        health.buffered_bytes = 512 * 1024
        health.samples.clear()
        engine._record_speed_sample(health, 400 * 1024)  # ~0.13 MB/s << 2.0 MB/s
        h_slow = engine.get_stream_health()
        assert h_slow is not None
        self.assertEqual(h_slow["status"], "slow")
        self.assertIsNotNone(h_slow["hint"])
        assert h_slow["hint"] is not None
        self.assertIn("偏慢", h_slow["hint"])
        self.assertNotIn("代理", h_slow["hint"])
        self.assertNotIn("梯子", h_slow["hint"])

        # 4) FFmpeg stderr reconnect warning -> reconnecting + counter incremented
        fake_stderr = AsyncMock()
        fake_stderr.readline.side_effect = [
            b"[https @ 0x1] Will reconnect at 12345 in 1 second(s).\n",
            b"",
        ]
        fake_proc = MagicMock()
        fake_proc.stderr = fake_stderr
        await engine._drain_stderr(fake_proc, session.session_id)

        h_reconn = engine.get_stream_health()
        assert h_reconn is not None
        self.assertEqual(h_reconn["status"], "reconnecting")
        self.assertEqual(h_reconn["reconnects"], 1)
        self.assertIsNotNone(h_reconn["hint"])
        assert h_reconn["hint"] is not None
        self.assertNotIn("代理", h_reconn["hint"])
        self.assertNotIn("梯子", h_reconn["hint"])

        await engine.stop_current_stream()
        self.assertIsNone(engine.get_stream_health())


class TestSprintFixes(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        clear_extract_info_cache()

    def tearDown(self) -> None:
        clear_extract_info_cache()

    async def test_hls_concurrent_ensure_serialized_under_lock(self) -> None:
        """Carbon #1: concurrent ensure_hls_segment calls never spawn overlapping FFmpeg processes."""
        engine = YouTubeEngine()
        sid = "concurrent000001"
        session = YouTubeStreamSession(
            session_id=sid,
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            video_id="dQw4w9WgXcQ",
            title="Concurrent HLS",
            quality="1080p",
            duration=300.0,
            video_url="https://rr.example/v.mp4",
            audio_url="https://rr.example/a.m4a",
            is_adaptive=True,
            video_codec="avc1.64002A",
            audio_codec="mp4a.40.2",
            resolution="1920x1080",
            container="hls",
            mime_type="application/vnd.apple.mpegurl",
            mode="hls",
            route="direct",
            hls_segment_count=30,
        )
        engine._store_session(session)
        engine._active_session = session
        engine._init_health(session)

        work_dir = HLS_TEMP_ROOT / sid
        active_procs = 0
        max_concurrent_procs = 0
        spawn_count = 0

        async def _fake_exec(*cmd: str, **_kwargs: Any) -> MagicMock:
            nonlocal active_procs, max_concurrent_procs, spawn_count
            spawn_count += 1
            active_procs += 1
            max_concurrent_procs = max(max_concurrent_procs, active_procs)
            await asyncio.sleep(0.03)  # yield while inside _hls_lock to expose any race

            start_num = int(cmd[cmd.index("-start_number") + 1])
            work_dir.mkdir(parents=True, exist_ok=True)
            for idx in range(start_num, start_num + 3):
                (work_dir / f"seg_{idx}.ts").write_bytes(b"\x47" * 376)

            proc = MagicMock()
            proc.stdout = None
            proc.returncode = None
            proc.stderr = AsyncMock()
            proc.stderr.readline.side_effect = [b""]

            def _term() -> None:
                nonlocal active_procs
                if proc.returncode is None:
                    proc.returncode = 0
                    active_procs = max(0, active_procs - 1)

            proc.terminate = MagicMock(side_effect=_term)
            proc.kill = MagicMock(side_effect=_term)
            proc.wait = AsyncMock(return_value=0)
            return proc

        try:
            with patch("backend.youtube_engine.asyncio.create_subprocess_exec", side_effect=_fake_exec):
                # 1) Concurrent sequential requests share a single FFmpeg spawn
                p0, p1 = await asyncio.gather(
                    engine.ensure_hls_segment(sid, 0, timeout=2.0),
                    engine.ensure_hls_segment(sid, 1, timeout=2.0),
                )
                self.assertEqual(p0.name, "seg_0.ts")
                self.assertEqual(p1.name, "seg_1.ts")
                self.assertEqual(spawn_count, 1)
                self.assertEqual(max_concurrent_procs, 1)

                # 2) Concurrent jump-seek strictly terminates old FFmpeg before spawning new one
                p20 = await engine.ensure_hls_segment(sid, 20, timeout=2.0)
                self.assertEqual(p20.name, "seg_20.ts")
                self.assertEqual(spawn_count, 2)
                self.assertEqual(max_concurrent_procs, 1)
        finally:
            await engine.stop()

    async def test_hls_eof_tail_serves_null_mpegts_packet(self) -> None:
        """Carbon #2: requesting a trailing segment past clean EOF returns 188B MPEG-TS null packet without respawning."""
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        sid = "eoftailtest00001"
        session = YouTubeStreamSession(
            session_id=sid,
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            video_id="dQw4w9WgXcQ",
            title="EOF Tail",
            quality="1080p",
            duration=34.0,  # manifest has seg_0..seg_3 (4 segments)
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
            hls_segment_count=4,
        )
        youtube_engine._store_session(session)
        youtube_engine._active_session = session
        youtube_engine._init_health(session)

        work_dir = HLS_TEMP_ROOT / sid
        spawn_count = 0

        async def _fake_exec(*cmd: str, **_kwargs: Any) -> MagicMock:
            nonlocal spawn_count
            spawn_count += 1
            work_dir.mkdir(parents=True, exist_ok=True)
            # GOP drift: FFmpeg exits cleanly (rc=0) after writing only seg_0, seg_1, seg_2 (no seg_3)
            for idx in (0, 1, 2):
                (work_dir / f"seg_{idx}.ts").write_bytes(b"\x47" * 376)
            proc = MagicMock()
            proc.stdout = None
            proc.returncode = 0  # Clean EOF
            proc.stderr = AsyncMock()
            proc.stderr.readline.side_effect = [b""]
            proc.terminate = MagicMock()
            proc.kill = MagicMock()
            proc.wait = AsyncMock(return_value=0)
            return proc

        try:
            with patch("backend.youtube_engine.asyncio.create_subprocess_exec", side_effect=_fake_exec):
                r2 = client.get(f"/api/youtube/hls/{sid}/seg_2.ts")
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(spawn_count, 1)

                # Now TV requests seg_3.ts (> eof_max_index=2): must return 188B null TS packet without respawning
                r3 = client.get(f"/api/youtube/hls/{sid}/seg_3.ts")
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(r3.headers["content-type"], "video/mp2t")
                self.assertEqual(int(r3.headers["content-length"]), 188)
                self.assertEqual(r3.content, MPEGTS_NULL_PACKET)
                self.assertEqual(spawn_count, 1)
        finally:
            await youtube_engine.stop()

    async def test_hls_paused_ahead_cap_and_no_premature_slow(self) -> None:
        """Carbon #6: cap paused HLS disk growth at HLS_MAX_AHEAD_SEGMENTS & avoid false slow before FFmpeg starts."""
        engine = YouTubeEngine()
        sid = "pausedcap0000001"
        session = YouTubeStreamSession(
            session_id=sid,
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            video_id="dQw4w9WgXcQ",
            title="Paused Cap",
            quality="1080p",
            duration=600.0,
            video_url="https://rr.example/v.mp4",
            audio_url="https://rr.example/a.m4a",
            is_adaptive=True,
            video_codec="avc1.64002A",
            audio_codec="mp4a.40.2",
            resolution="1920x1080",
            container="hls",
            mime_type="application/vnd.apple.mpegurl",
            mode="hls",
            route="direct",
            height=1080,
            tbr_kbps=4000.0,
            hls_segment_count=60,
        )
        engine._store_session(session)
        engine._active_session = session
        health = engine._init_health(session)

        # 1) Before FFmpeg starts (even if cast happened 10s ago), HLS health must stay "buffering" (never false "slow")
        health.started_at = time.monotonic() - 10.0
        h_init = engine.get_stream_health()
        assert h_init is not None
        self.assertEqual(h_init["status"], "buffering")
        self.assertIsNone(h_init["hint"])

        work_dir = HLS_TEMP_ROOT / sid
        spawned_starts: list[int] = []

        async def _fake_exec(*cmd: str, **_kwargs: Any) -> MagicMock:
            start_num = int(cmd[cmd.index("-start_number") + 1])
            spawned_starts.append(start_num)
            work_dir.mkdir(parents=True, exist_ok=True)
            if start_num == 0:
                # Simulate fast download up to the prefetch cap.
                for idx in range(0, HLS_MAX_AHEAD_SEGMENTS + 1):
                    (work_dir / f"seg_{idx}.ts").write_bytes(b"\x47" * 376)
            else:
                (work_dir / f"seg_{start_num}.ts").write_bytes(b"\x47" * 376)
                (work_dir / f"seg_{start_num + 1}.ts").write_bytes(b"\x47" * 376)

            proc = MagicMock()
            proc.stdout = None
            proc.returncode = None
            proc.stderr = AsyncMock()
            proc.stderr.readline.side_effect = [b""]

            def _term() -> None:
                proc.returncode = 0

            proc.terminate = MagicMock(side_effect=_term)
            proc.kill = MagicMock(side_effect=_term)
            proc.wait = AsyncMock(return_value=0)
            return proc

        try:
            with patch("backend.youtube_engine.asyncio.create_subprocess_exec", side_effect=_fake_exec):
                await engine.ensure_hls_segment(sid, 0, timeout=2.0)
                state = engine._hls_state
                assert state is not None
                first_proc = state.proc
                assert first_proc is not None

                paused = await engine._pause_hls_if_ahead(sid, state.generation)
                self.assertTrue(paused)
                self.assertTrue(state.paused_ahead)
                self.assertIsNone(state.eof_max_index)
                first_proc.terminate.assert_called_once()
                # The last .ts is also finalized and must stay available.
                self.assertTrue((work_dir / f"seg_{HLS_MAX_AHEAD_SEGMENTS}.ts").exists())

                # Health remains healthy while paused_ahead with full buffer
                h_paused = engine.get_stream_health()
                assert h_paused is not None
                self.assertEqual(h_paused["status"], "healthy")
                self.assertEqual(h_paused["buffer_pct"], 100)

                self.assertTrue(h_paused["prefetch_paused"])
                self.assertEqual(h_paused["speed_bps"], 0)
                self.assertEqual(h_paused["buffer_sec"], 180)
                # Restart early and keep the remaining ten unplayed segments.
                await engine.ensure_hls_segment(sid, HLS_MAX_AHEAD_SEGMENTS - 11, timeout=2.0)
                self.assertEqual(spawned_starts, [0])
                await engine.ensure_hls_segment(sid, HLS_MAX_AHEAD_SEGMENTS - 10, timeout=2.0)
                await engine._warm_task
                self.assertEqual(spawned_starts, [0, HLS_MAX_AHEAD_SEGMENTS + 1])
                self.assertEqual(state.last_served_index, HLS_MAX_AHEAD_SEGMENTS - 10)

                for index in range(HLS_MAX_AHEAD_SEGMENTS - 9, HLS_MAX_AHEAD_SEGMENTS + 2):
                    segment = await engine.ensure_hls_segment(sid, index, timeout=2.0)
                    self.assertEqual(segment.name, f"seg_{index}.ts")
                self.assertEqual(spawned_starts, [0, HLS_MAX_AHEAD_SEGMENTS + 1])
                self.assertFalse(state.paused_ahead)
        finally:
            await engine.stop()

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

        with patch("backend.youtube_engine.yt_dlp.YoutubeDL", side_effect=_DummyYDL):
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
        with patch("backend.youtube_engine.yt_dlp.YoutubeDL", side_effect=_CookieYDL):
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

        with patch("backend.youtube_engine.yt_dlp.YoutubeDL", side_effect=_SlowOnceYDL):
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

        with patch("backend.youtube_engine.yt_dlp.YoutubeDL", side_effect=_HangingYDL):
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
            "backend.youtube_engine.extract_video_info",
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
