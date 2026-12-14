"""HLS concurrency, end of stream and prefetch limits."""

from __future__ import annotations

import asyncio
import time
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.youtube.engine import YouTubeEngine, youtube_engine
from backend.youtube.extract.extractor import clear_extract_info_cache
from backend.youtube.models import (
    HLS_MAX_AHEAD_SEGMENTS,
    HLS_TEMP_ROOT,
    MPEGTS_NULL_PACKET,
    YouTubeStreamSession,
)
from backend.youtube.routes import router


class TestHlsBuffer(unittest.IsolatedAsyncioTestCase):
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
            with patch("backend.core.process.asyncio.create_subprocess_exec", side_effect=_fake_exec):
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
        self.addCleanup(client.close)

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
            with patch("backend.core.process.asyncio.create_subprocess_exec", side_effect=_fake_exec):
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
            with patch("backend.core.process.asyncio.create_subprocess_exec", side_effect=_fake_exec):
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


if __name__ == "__main__":
    unittest.main()
