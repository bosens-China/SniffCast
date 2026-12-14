"""YouTube quality policy and cross-container playback lifecycle."""

import asyncio
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from backend.youtube.engine import YouTubeEngine
from backend.youtube.extract.formats import select_best_streams
from backend.youtube.models import HLS_TEMP_ROOT, SelectedStreams, YouTubeVideoInfo
from backend.youtube.mux.playback import HlsTimeline, MIB, MuxBuffer, StreamMetrics, mux_capacity, target_rate


class PlaybackPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_uses_one_windows_interface_refresh(self):
        from backend.core import config
        import os
        with (
            patch.dict(os.environ, {"SNIFFCAST_LAN_IP": ""}),
            patch.object(config, "_lan_cache", None),
            patch.object(config, "_lan_refresh", None),
            patch("backend.core.config.platform.system", return_value="Windows"),
            patch("backend.core.config.detect_lan_ip", side_effect=["192.168.1.2", "192.168.1.3"]) as detect,
        ):
            cfg = config.AppConfig()
            self.assertEqual(cfg.resolved_lan_ip(), "192.168.1.2")
            self.assertIn("192.168.1.2", cfg.base_url())
            self.assertEqual(detect.call_count, 1)
            config._lan_cache = ("192.168.1.2", -100)
            cfg.base_url()
            cfg.resolved_lan_ip()
            await config._lan_refresh
            self.assertEqual(cfg.resolved_lan_ip(), "192.168.1.3")
            self.assertEqual(detect.call_count, 2)
            cfg.lan_ip = "192.168.1.4"
            self.assertIn("192.168.1.4", cfg.base_url())

    def test_variable_keyframes_across_refills(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            d = Path(root)
            timeline = HlsTimeline()
            for first, seconds in [(0, 5), (3, 8)]:
                playlist = "".join(f"#EXTINF:{seconds}.0,\nseg_{i}.ts\n" for i in range(first, first + 3))
                (d / "live.m3u8").write_text(playlist)
                timeline.update(d)
                self.assertEqual(timeline.restart(first + 3, 4, True), 15 if first == 0 else 39)
            self.assertEqual(timeline.restart(1, 4, False), 4)
            self.assertFalse(timeline.durations)

    async def test_resume_stops_on_rejection_or_manual_seek(self):
        from backend.dlna.controller import DLNAController
        ctrl = DLNAController()
        ctrl._media.url = URL
        ctrl._media.source_type = "youtube"
        ctrl._dmr = AsyncMock()
        ctrl._dmr.async_seek_rel_time.side_effect = RuntimeError("rejected")
        with (
            patch.object(ctrl, "_normalized_transport_state", return_value="PLAYING"),
            patch.object(ctrl, "_effective_duration", return_value=500),
            patch.object(ctrl, "_safe_poll_once", new=AsyncMock()),
            patch.object(ctrl, "_broadcast_status", new=AsyncMock()),
            patch.object(ctrl, "get_status", return_value={}),
            patch("backend.dlna.controller.asyncio.sleep", new=AsyncMock()),
        ):
            with self.assertLogs("sniffcast.dlna", level="WARNING") as logs:
                await ctrl._deferred_seek(21, URL)
            self.assertIn("YouTube resume failed", logs.output[0])
            self.assertTrue(ctrl.resume_failed)
            self.assertEqual(ctrl._dmr.async_seek_rel_time.await_count, 3)
            ctrl._dmr.async_seek_rel_time.side_effect = None
            task = ctrl._resume_task = asyncio.create_task(ctrl._deferred_seek(21, URL))
            await ctrl.seek(55)
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertFalse(ctrl.resume_failed)
            self.assertEqual(ctrl._seek_guard_target, 55)

    def test_actual_rate_and_tier_limits(self):
        for height, cap, fallback in [(720, 32, 350000), (1080, 64, 650000),
                                      (1440, 128, 1200000), (2160, 256, 2500000)]:
            self.assertEqual(mux_capacity(height), cap * MIB)
            self.assertEqual(target_rate(None, height, True, None), fallback)
            self.assertEqual(target_rate(2000, height, True, 192), 274000)
            self.assertEqual(target_rate(2000, height, False, 192), 250000)

    def test_lower_combined_stream_can_beat_adaptive_over_the_limit(self):
        info = {"formats": [
            dict(url="https://test/4k", vcodec="vp9", height=2160, acodec="none", tbr=7200),
            dict(url="https://test/audio", acodec="opus", vcodec="none", abr=192),
            dict(url="https://test/full", vcodec="avc1", acodec="aac", height=1080, tbr=2000),
        ]}
        self.assertEqual(select_best_streams(info, "1080p").height, 1080)
        self.assertEqual(select_best_streams(info, "4k").audio_kbps, 192)

    def test_unpaired_video_does_not_hide_playable_combined_track(self):
        data = {"formats": [
            dict(url="https://test/720", vcodec="avc1", acodec="none", height=720),
            dict(url="https://test/full", vcodec="avc1", acodec="aac", height=1080),
        ]}
        self.assertEqual(select_best_streams(data, "720p").height, 1080)

    def test_ratio_short_dip_sustained_shortage_and_full_buffer(self):
        for mode in ("hls", "mkv"):
            m = StreamMetrics("a", mode, "direct", 1000, 1080, started_at=1)
            m.add(12000, 5)
            m.add(1200, 10)
            now = m.report(10, 0, 1, False, True)
            self.assertEqual(now["speed_ratio"], 0.4)
            self.assertNotEqual(now["status"], "slow")
            self.assertEqual(m.report(14, 0, 1, False, True)["status"], "slow")
            idle = m.report(14, 100, 180, True, True)
            self.assertIsNone(idle["speed_ratio"])
            self.assertEqual(idle["status"], "healthy")
            m.eof_reached = True
            self.assertIsNone(m.report(14, 0, 0, False, True)["speed_ratio"])

    async def test_mux_short_reads_backpressure_and_resume(self):
        m = StreamMetrics("a", "mkv", "direct", 1000, 1440)
        buf = MuxBuffer("a", 0, m)
        buf.limit = 10
        buf.push(b"123")
        self.assertEqual(await buf.writable(), 7)
        buf.push(b"4567890")
        pending = asyncio.create_task(buf.writable())
        await asyncio.sleep(0)
        self.assertTrue(m.blocked)
        self.assertFalse(pending.done())
        self.assertEqual(await buf.read(), b"123")
        self.assertEqual(await asyncio.wait_for(pending, 1), 3)
        self.assertFalse(m.blocked)
        self.assertFalse(m.samples)
        buf.close(discard=True)
        self.assertIsNone(await buf.read())


URL = "https://www.youtube.com/watch?v=abcdefghijk"


def info(height):
    streams = SelectedStreams(
        video_url="https://test/video", audio_url="https://test/audio", is_adaptive=True,
        video_format_id="v", audio_format_id="a", video_codec="avc1" if height == 1080 else "vp9",
        audio_codec="mp4a.40.2", width=height * 16 // 9, height=height, fps=30, tbr=5000,
        protocol="https", audio_kbps=160,
    )
    return YouTubeVideoInfo("abcdefghijk", URL, "Video", "Test", 300, "", "best",
                            streams, [2160, 1440, 1080])


class PlaybackLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = YouTubeEngine()
        self.status = {}
        self.procs = []
        self.cast_args = []
        self.resolve = AsyncMock(return_value=info(1080))
        for attr, value in [
            ("backend.youtube.extract.extractor._resolve_youtube_route", AsyncMock(return_value=(None, "direct"))),
            ("backend.youtube.extract.extractor.extract_video_info", self.resolve),
            ("backend.dlna.controller.dlna_controller.get_status", lambda: self.status),
            ("backend.dlna.controller.dlna_controller.cast_url", self.cast),
        ]:
            self.enterContext(patch(attr, new=value))
        self.enterContext(patch.object(self.engine, "_spawn_ffmpeg", side_effect=self.spawn))
        self.addAsyncCleanup(self.engine.stop)

    async def spawn(self, cmd, **kwargs):
        proc = MagicMock()
        proc.returncode = None
        proc.wait = AsyncMock(return_value=0)
        proc.stderr = None
        proc.stdout = AsyncMock()
        if "-hls_time" in cmd:
            work = Path(cmd[cmd.index("-hls_segment_filename") + 1]).parent
            (work / "seg_0.ts").write_bytes(b"first")
            proc.stdout.read.return_value = b""
        else:
            proc.stdout.read.side_effect = [b"header", b"body", b""]
        self.procs.append(proc)
        return proc

    async def cast(self, url, **kwargs):
        self.cast_args.append(kwargs)
        # Exercise prefetch before the TV has returned a successful cast response.
        if self.engine._mux:
            await asyncio.wait_for(self.engine._mux.ready.wait(), 1)
        else:
            await asyncio.wait_for(self.engine._warm_task, 1)
        self.status = {"transport_state": "PLAYING", "media": {"url": url, "source_type": "youtube"},
                       "position": 41.5}
        return self.status

    async def test_switch_hls_to_mkv_and_back_reuses_warm_data(self):
        e = self.engine
        result = await e.cast_youtube(URL, quality="4k", sponsorblock=False)
        h = result["stream_health"]
        self.assertEqual((h["height"], h["mode"], h["buffer_sec"]), (1080, "hls", 4))
        self.assertEqual(e._hls_state.last_served_index, -1)
        self.assertEqual((await e.ensure_hls_segment(h["session_id"], 0)).read_bytes(), b"first")
        self.assertEqual(len(self.procs), 1)
        for quality, height in [("1440p", 1440), ("4k", 2160)]:
            self.resolve.return_value = info(height)
            old = h["session_id"]
            result = await e.cast_youtube(URL, quality=quality, resume_session_id=old)
            h = result["stream_health"]
            self.assertIsNone(e.get_session(old))
            self.assertFalse((HLS_TEMP_ROOT / old).exists())
            self.assertEqual(h["height"], height)
            self.assertEqual(h["target_bps"], 645000)
            self.assertEqual(self.cast_args[-1]["virtual_offset"], 41.5)
            self.assertFalse(self.cast_args[-1]["extra"]["sponsorblock_enabled"])
            self.assertEqual(e._mux.limit, mux_capacity(height))
            before = len(self.procs)
            data = [p async for p in e.stream_session(h["session_id"], 41.5)]
            self.assertEqual(data, [b"header", b"body"])
            self.assertEqual(len(self.procs), before)
        self.resolve.return_value = info(1080)
        await e.cast_youtube(URL, quality="1080p", resume_session_id=h["session_id"])
        self.assertEqual(self.cast_args[-1]["start_position"], 41.5)
        self.assertEqual(self.cast_args[-1]["virtual_offset"], 0)
        self.assertIn("tv_playing", e.get_active_session().startup.events)

    async def test_stale_session_and_unavailable_tier_leave_original_running(self):
        e = self.engine
        result = await e.cast_youtube(URL, quality="1080p", sponsorblock=False)
        sid = result["stream_health"]["session_id"]
        for ref in ("stale", sid):
            with self.assertRaises(ValueError):
                await e.cast_youtube(URL, quality="4k", resume_session_id=ref)
        self.assertEqual(e.get_active_session().session_id, sid)
        self.assertEqual(len(self.procs), 1)

    async def test_mux_empty_or_failed_output_is_not_complete(self):
        self.resolve.return_value = info(2160)
        for chunks, code in [([b""], 0), ([b"header", b""], 1)]:
            proc = await self.spawn([])
            proc.stdout.read.side_effect = chunks
            proc.wait.return_value = code
            self.engine._spawn_ffmpeg.side_effect = None
            self.engine._spawn_ffmpeg.return_value = proc
            with self.assertLogs("sniffcast.youtube", level="WARNING") as logs:
                await self.engine.cast_youtube(URL, sponsorblock=False)
                await asyncio.wait_for(self.engine._mux.task, 1)
            self.assertIn("YouTube mux error", logs.output[0])
            h = self.engine.get_stream_health()
            self.assertEqual(h["status"], "interrupted")
            self.assertFalse(h["complete"])

    async def test_unclaimed_expiry_discards_stale_metrics(self):
        self.resolve.return_value = info(2160)
        e = self.engine
        await e.cast_youtube(URL, sponsorblock=False)
        await e._mux.task
        self.assertTrue(e.get_stream_health()["complete"])
        with patch("backend.youtube.mux.runner.asyncio.sleep", new=AsyncMock()):
            await e._expire_unclaimed(e._mux)
        h = e.get_stream_health()
        self.assertFalse(h["complete"] or h["prefetch_paused"])
        self.assertEqual(h["buffer_sec"], 0)
        self.assertIn("电视", h["hint"])

    async def test_failed_cast_releases_prefetch(self):
        e = self.engine
        self.resolve.return_value = info(2160)
        with patch("backend.dlna.controller.dlna_controller.cast_url", side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):
                await e.cast_youtube(URL, sponsorblock=False)
        self.assertIsNone(e._mux)
        self.assertIsNone(e._warm_task)
        self.assertIsNone(e.get_stream_health())
