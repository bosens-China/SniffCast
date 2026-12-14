"""Virtual VOD manifests, segment generation and seek behavior."""

from __future__ import annotations

import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from backend.network.cache import RouteDecision
from backend.youtube.engine import YouTubeEngine
from backend.youtube.extract.formats import is_hls_mpegts_compatible
from backend.youtube.models import (
    HLS_TEMP_ROOT,
    SelectedStreams,
    YouTubeStreamSession,
    YouTubeVideoInfo,
)
from backend.youtube.mux.ffmpeg import (
    build_ffmpeg_hls_command,
    build_hls_vod_manifest,
    compute_hls_segment_durations,
)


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
                "backend.youtube.extract.extractor.select_http_route",
                new=AsyncMock(
                    return_value=RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="proxy_faster",
                    )
                ),
            ),
            patch("backend.youtube.extract.extractor.extract_video_info", new=AsyncMock(return_value=fake_info)),
            patch("backend.youtube.extract.extractor.fetch_sponsorblock_segments", new=AsyncMock(return_value=[])),
            patch("backend.dlna.controller.dlna_controller.cast_url", new=AsyncMock(return_value=fake_status)) as mock_cast,
            patch("backend.dlna.controller.dlna_controller.seek", new=AsyncMock(return_value={**fake_status, "position": 120.0})) as mock_seek,
            patch("backend.dlna.controller.dlna_controller.get_status", return_value=fake_status),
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
            with self.assertLogs("sniffcast.youtube", level="WARNING") as logs:
                res2 = await engine.handle_virtual_seek(200.0)
            self.assertIn("TV rejected Seek", logs.output[0])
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
        with patch("backend.youtube.control.time.monotonic", return_value=time.monotonic() + 4):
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
                    "backend.core.process.asyncio.create_subprocess_exec",
                    new=AsyncMock(side_effect=NotImplementedError("SelectorEventLoop")),
                ),
                patch("backend.core.process.subprocess.Popen", side_effect=_fake_popen) as mock_popen,
            ):
                # First request seg_0 -> spawns FFmpeg at start_number=0 via Popen fallback
                p0 = await engine.ensure_hls_segment(sid, 0, timeout=2.0)
                self.assertEqual(p0.name, "seg_0.ts")
                self.assertEqual(mock_popen.call_count, 1)
                with self.assertLogs("sniffcast.youtube", level="WARNING") as logs, self.assertRaises(TimeoutError):
                    await engine.ensure_hls_segment(sid, 1, timeout=0)
                self.assertIn("HLS segment timeout", logs.output[0])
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


if __name__ == "__main__":
    unittest.main()
