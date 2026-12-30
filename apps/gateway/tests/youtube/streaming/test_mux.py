"""FFmpeg muxing, virtual seeks and stream health."""

from __future__ import annotations

import asyncio
import time
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from backend.network.cache import RouteDecision
from backend.youtube.engine import YouTubeEngine
from backend.youtube.extract.extractor import clear_extract_info_cache
from backend.youtube.models import (
    SelectedStreams,
    SponsorSegment,
    YouTubeStreamSession,
    YouTubeVideoInfo,
)
from backend.youtube.mux.ffmpeg import (
    build_ffmpeg_command,
)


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
                "backend.youtube.extract.extractor.select_http_route",
                new=AsyncMock(
                    return_value=RouteDecision(
                        use_proxy=False,
                        proxy_url=None,
                        route="direct",
                        reason="no_system_proxy",
                    )
                ),
            ),
            patch("backend.youtube.extract.extractor.extract_video_info", new=AsyncMock(return_value=fake_info)),
            patch("backend.youtube.extract.extractor.fetch_sponsorblock_segments", new=AsyncMock(return_value=fake_segments)),
            patch("backend.dlna.controller.dlna_controller.cast_url", new=AsyncMock(return_value=fake_status)) as mock_cast,
            patch("backend.dlna.controller.dlna_controller.get_status", return_value=fake_status),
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
            patch("backend.youtube.control.asyncio.sleep", side_effect=_fast_sleep),
            patch("backend.dlna.controller.dlna_controller.get_status", return_value=status_in_sponsor),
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

        with patch("backend.core.process.asyncio.create_subprocess_exec", new=AsyncMock(side_effect=[old_proc, new_proc])):
            await engine._open_mux(session, 0, claim=True)
            await asyncio.sleep(0)
            chunks = [chunk async for chunk in engine.stream_session("procsess12345678")]

        self.assertEqual(chunks, [b"bytes"])
        old_proc.terminate.assert_called_once()
        new_proc.terminate.assert_called_once()
        await engine.stop()

    async def test_concurrent_cast_youtube_serializes_handoff_and_drops_stale_cast(self) -> None:
        engine = YouTubeEngine()
        await engine.start()

        def _make_info(vid: str, title: str) -> YouTubeVideoInfo:
            return YouTubeVideoInfo(
                video_id=vid,
                url=f"https://www.youtube.com/watch?v={vid}",
                title=title,
                uploader="Creator",
                duration=120.0,
                thumbnail="",
                requested_quality="1080p",
                streams=SelectedStreams(
                    video_url=f"https://rr.example/{vid}.mp4",
                    audio_url=None,
                    is_adaptive=False,
                    video_format_id="137",
                    audio_format_id=None,
                    video_codec="avc1.640028",
                    audio_codec="mp4a.40.2",
                    width=1920,
                    height=1080,
                    fps=30.0,
                    tbr=4000.0,
                    protocol="https",
                ),
                available_heights=[1080],
            )

        # Scenario 1: older cast A finishes extraction AFTER newer cast B already cast -> A must be rejected
        release_a = asyncio.Event()
        cast_urls_seen: list[str] = []

        async def _extract(url: str, **_kw: Any) -> YouTubeVideoInfo:
            if "vidAAAAAAA1" in url:
                await release_a.wait()
                return _make_info("vidAAAAAAA1", "Video A")
            return _make_info("vidBBBBBBB2", "Video B")

        async def _cast_url(lan_url: str, **kwargs: Any) -> dict[str, Any]:
            # Session referenced by lan_url MUST exist in engine._sessions during cast_url
            sid = lan_url.split("/api/youtube/hls/")[1].split("/")[0]
            self.assertIsNotNone(engine.get_session(sid))
            cast_urls_seen.append(kwargs["title"])
            return {"connected": True, "transport_state": "PLAYING", "media": {"url": lan_url, "source_type": "youtube"}}

        direct_route = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="test")
        with (
            patch("backend.youtube.extract.extractor.select_http_route", new=AsyncMock(return_value=direct_route)),
            patch("backend.youtube.extract.extractor.extract_video_info", side_effect=_extract),
            patch("backend.youtube.extract.extractor.fetch_sponsorblock_segments", new=AsyncMock(return_value=[])),
            patch.object(engine, "_warm_hls", new=AsyncMock()),
            patch("backend.dlna.controller.dlna_controller.cast_url", side_effect=_cast_url),
        ):
            task_a = asyncio.create_task(
                engine.cast_youtube("https://www.youtube.com/watch?v=vidAAAAAAA1", quality="1080p", sponsorblock=False)
            )
            await asyncio.sleep(0.01)
            res_b = await engine.cast_youtube(
                "https://www.youtube.com/watch?v=vidBBBBBBB2", quality="1080p", sponsorblock=False
            )
            self.assertEqual(res_b["transport_state"], "PLAYING")
            release_a.set()
            with self.assertRaises(ValueError):
                await task_a

        self.assertEqual(cast_urls_seen, ["Video B"])
        active = engine.get_active_session()
        self.assertIsNotNone(active)
        assert active is not None
        self.assertEqual(active.video_id, "vidBBBBBBB2")

        # Scenario 2: cast C is mid-DLNA cast_url while cast D arrives -> lock prevents D deleting C before C returns
        c_in_dlna = asyncio.Event()
        release_c_dlna = asyncio.Event()
        session_alive_at_dlna_return: list[bool] = []
        dlna_order: list[str] = []

        async def _slow_dlna(lan_url: str, **kwargs: Any) -> dict[str, Any]:
            sid = lan_url.split("/api/youtube/hls/")[1].split("/")[0]
            if kwargs["title"] == "Video C":
                c_in_dlna.set()
                await release_c_dlna.wait()
            session_alive_at_dlna_return.append(engine.get_session(sid) is not None)
            dlna_order.append(kwargs["title"])
            return {"connected": True, "transport_state": "PLAYING", "media": {"url": lan_url, "source_type": "youtube"}}

        async def _extract_cd(url: str, **_kw: Any) -> YouTubeVideoInfo:
            if "vidCCCCCCC3" in url:
                return _make_info("vidCCCCCCC3", "Video C")
            return _make_info("vidDDDDDDD4", "Video D")

        with (
            patch("backend.youtube.extract.extractor.select_http_route", new=AsyncMock(return_value=direct_route)),
            patch("backend.youtube.extract.extractor.extract_video_info", side_effect=_extract_cd),
            patch("backend.youtube.extract.extractor.fetch_sponsorblock_segments", new=AsyncMock(return_value=[])),
            patch.object(engine, "_warm_hls", new=AsyncMock()),
            patch("backend.dlna.controller.dlna_controller.cast_url", side_effect=_slow_dlna),
        ):
            task_c = asyncio.create_task(
                engine.cast_youtube("https://www.youtube.com/watch?v=vidCCCCCCC3", quality="1080p", sponsorblock=False)
            )
            await asyncio.wait_for(c_in_dlna.wait(), timeout=2.0)
            task_d = asyncio.create_task(
                engine.cast_youtube("https://www.youtube.com/watch?v=vidDDDDDDD4", quality="1080p", sponsorblock=False)
            )
            await asyncio.sleep(0.02)
            # While C is inside _cast_lock, D must wait and C's session must remain alive
            self.assertEqual(dlna_order, [])
            release_c_dlna.set()
            await asyncio.gather(task_c, task_d)

        self.assertEqual(session_alive_at_dlna_return, [True, True])
        self.assertEqual(dlna_order, ["Video C", "Video D"])
        final_active = engine.get_active_session()
        self.assertIsNotNone(final_active)
        assert final_active is not None
        self.assertEqual(final_active.video_id, "vidDDDDDDD4")
        await engine.stop()


class TestYouTubeStreamHealth(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        clear_extract_info_cache()

    def tearDown(self) -> None:
        clear_extract_info_cache()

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
        with self.assertLogs("sniffcast.youtube", level="WARNING") as logs:
            await engine._drain_stderr(fake_proc, session.session_id)
        self.assertIn("Will reconnect", logs.output[0])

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


if __name__ == "__main__":
    unittest.main()
