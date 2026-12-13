"""Unit tests for SniffCast magnet_engine and download_torrserver."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import quote

import httpx
from fastapi import FastAPI

from backend.core.config import AppConfig
from backend.magnet import engine as me
from backend.magnet.engine import MagnetEngine
from backend.magnet.metadata.subtitles import detect_subtitle_language
from backend.magnet.metadata.uri import (
    CURATED_TRACKERS,
    MIN_VIDEO_SIZE_BYTES,
    augment_magnet_trackers,
    episode_sort_key,
    extract_display_name,
    extract_info_hash,
    filter_and_match_files,
)
from backend.magnet.models import MuxSession
from backend.magnet.routes import router
from backend.magnet.streaming.ffmpeg import (
    build_ffmpeg_burn_in_cmd,
    build_ffmpeg_soft_mux_cmd,
    escape_ffmpeg_filter_path,
    select_burn_in_encoder,
)

SAMPLE_HEX_HASH = "0123456789abcdef0123456789abcdef01234567"
SAMPLE_B32_HASH = base64.b32encode(bytes.fromhex(SAMPLE_HEX_HASH)).decode("ascii")
SAMPLE_MAGNET = f"magnet:?xt=urn:btih:{SAMPLE_HEX_HASH}&dn=Test+Show+S01"


class TestMagnetHelpers(unittest.TestCase):
    def test_extract_info_hash_hex_and_base32(self) -> None:
        self.assertEqual(extract_info_hash(SAMPLE_MAGNET), SAMPLE_HEX_HASH)
        upper_hex = f"magnet:?xt=urn:btih:{SAMPLE_HEX_HASH.upper()}"
        self.assertEqual(extract_info_hash(upper_hex), SAMPLE_HEX_HASH)

        b32_magnet = f"magnet:?xt=urn:btih:{SAMPLE_B32_HASH}&dn=Base32Movie"
        self.assertEqual(extract_info_hash(b32_magnet), SAMPLE_HEX_HASH)
        self.assertEqual(extract_display_name(b32_magnet), "Base32Movie")
        with self.assertRaises(ValueError):
            extract_info_hash("https://example.com/video.mp4")
        with self.assertRaises(ValueError):
            extract_info_hash("magnet:?xt=urn:btih:short")

    def test_augment_magnet_trackers_deduplicates(self) -> None:
        first_tracker = CURATED_TRACKERS[0]
        magnet_with_one = (
            f"magnet:?xt=urn:btih:{SAMPLE_HEX_HASH}&dn=Demo"
            f"&tr={first_tracker}"
        )
        augmented = augment_magnet_trackers(magnet_with_one)
        self.assertTrue(augmented.startswith(magnet_with_one))
        # First tracker (udp://...) should NOT be re-appended
        self.assertNotIn(f"tr={quote(first_tracker, safe='')}", augmented)
        # Other curated trackers should be appended
        self.assertIn("open.stealth.si", augmented)
        self.assertIn("tracker.torrent.eu.org", augmented)
        with self.assertRaises(ValueError):
            augment_magnet_trackers("http://example.com/file.torrent")

    def test_natural_episode_sorting(self) -> None:
        names = [
            "Show.S01E10.1080p.mkv",
            "Show.S01E02.1080p.mkv",
            "Show.S02E01.1080p.mkv",
            "Show.S01E01.1080p.mkv",
            "Show.S01E09.1080p.mkv",
        ]
        sorted_names = sorted(names, key=episode_sort_key)
        self.assertEqual(
            sorted_names,
            [
                "Show.S01E01.1080p.mkv",
                "Show.S01E02.1080p.mkv",
                "Show.S01E09.1080p.mkv",
                "Show.S01E10.1080p.mkv",
                "Show.S02E01.1080p.mkv",
            ],
        )

        ep_names = ["Anime EP10.mkv", "Anime EP02.mkv", "Anime EP1.mkv"]
        self.assertEqual(
            sorted(ep_names, key=episode_sort_key),
            ["Anime EP1.mkv", "Anime EP02.mkv", "Anime EP10.mkv"],
        )

        cn_names = ["纪录片 第10集.mp4", "纪录片 第2集.mp4", "纪录片 第1集.mp4"]
        self.assertEqual(
            sorted(cn_names, key=episode_sort_key),
            ["纪录片 第1集.mp4", "纪录片 第2集.mp4", "纪录片 第10集.mp4"],
        )

        num_names = ["Movie.Part.10.mkv", "Movie.Part.2.mkv", "Movie.Part.1.mkv"]
        self.assertEqual(
            sorted(num_names, key=episode_sort_key),
            ["Movie.Part.1.mkv", "Movie.Part.2.mkv", "Movie.Part.10.mkv"],
        )

    def test_junk_filter_and_companion_subtitle_matching(self) -> None:
        gb = 1024 * 1024 * 1024
        mb = 1024 * 1024
        file_stats = [
            {"id": 1, "path": "Show/README.txt", "length": 2048},
            {"id": 2, "path": "Show/Sample.S01E01.mkv", "length": 25 * mb},  # < 50MB junk
            {"id": 3, "path": "Show/Show.S01E10.1080p.x265.mkv", "length": 2 * gb},
            {"id": 4, "path": "Show/Show.S01E02.1080p.x265.mkv", "length": 2 * gb},
            {"id": 5, "path": "Show/Show.S01E01.1080p.x265.mkv", "length": 2 * gb},
            {"id": 6, "path": "Show/Show.S01E01.1080p.x265.en.srt", "length": 80_000},
            {"id": 7, "path": "Show/Show.S01E01.1080p.x265.chs.srt", "length": 92_000},
            {"id": 8, "path": "Show/Subs/Show.S01E02.zh.ass", "length": 110_000},
            {"id": 9, "path": "Show/Show.S01E10.1080p.x265.vtt", "length": 75_000},
            {"id": 10, "path": "Show/poster.jpg", "length": 500_000},
        ]

        files = filter_and_match_files(file_stats, min_video_bytes=MIN_VIDEO_SIZE_BYTES)
        # Only 3 main videos >= 50MB, sorted E01 -> E02 -> E10
        self.assertEqual([f["index"] for f in files], [5, 4, 3])
        self.assertEqual([f["name"] for f in files], [
            "Show.S01E01.1080p.x265.mkv",
            "Show.S01E02.1080p.x265.mkv",
            "Show.S01E10.1080p.x265.mkv",
        ])

        # E01 matches both chs.srt and en.srt, with Chinese prioritized first
        ep1_subs = files[0]["subtitles"]
        self.assertEqual([s["id"] for s in ep1_subs], ["ext:7", "ext:6"])
        self.assertEqual(ep1_subs[0]["lang"], "zh-CN")
        self.assertEqual(ep1_subs[0]["kind"], "external")
        self.assertEqual(ep1_subs[1]["lang"], "en")

        # E02 matches Subs/Show.S01E02.zh.ass via episode code + Subs dir
        ep2_subs = files[1]["subtitles"]
        self.assertEqual(len(ep2_subs), 1)
        self.assertEqual(ep2_subs[0]["id"], "ext:8")
        self.assertEqual(ep2_subs[0]["lang"], "zh")

        # E10 matches exact stem .vtt
        ep10_subs = files[2]["subtitles"]
        self.assertEqual(len(ep10_subs), 1)
        self.assertEqual(ep10_subs[0]["id"], "ext:9")

    def test_single_movie_subs_folder_matching(self) -> None:
        file_stats = [
            {"id": 1, "path": "Dune.2024/Dune.2024.2160p.HDR.mkv", "length": 15 * 1024**3},
            {"id": 2, "path": "Dune.2024/Subs/2_Chinese.srt", "length": 95_000},
            {"id": 3, "path": "Dune.2024/Subs/3_English.srt", "length": 88_000},
        ]
        files = filter_and_match_files(file_stats)
        self.assertEqual(len(files), 1)
        subs = files[0]["subtitles"]
        self.assertEqual([s["id"] for s in subs], ["ext:2", "ext:3"])
        self.assertEqual(detect_subtitle_language("2_Chinese.srt"), "zh")


class TestFFmpegCommandConstruction(unittest.TestCase):
    def test_escape_ffmpeg_filter_path_windows(self) -> None:
        win_path = r"E:\SniffCast\apps\gateway\data\torrserver\subs\sub_[1].srt"
        escaped = escape_ffmpeg_filter_path(win_path)
        self.assertEqual(
            escaped,
            r"E\:/SniffCast/apps/gateway/data/torrserver/subs/sub_\[1\].srt",
        )

    def test_select_burn_in_encoder_priority(self) -> None:
        self.assertEqual(select_burn_in_encoder({"libx264", "h264_amf", "hevc_amf"}), "hevc_amf")
        self.assertEqual(select_burn_in_encoder({"libx264", "h264_amf"}), "h264_amf")
        self.assertEqual(select_burn_in_encoder({"libx264"}), "libx264")
        self.assertEqual(select_burn_in_encoder(set()), "libx264")

    def test_soft_mux_cmd_srt_and_ass(self) -> None:
        cmd_srt = build_ffmpeg_soft_mux_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            r"E:\subs\movie.zh.srt",
            subtitle_ext="srt",
            subtitle_lang="zh-CN",
            subtitle_title="中文",
        )
        self.assertIn("-c:v", cmd_srt)
        self.assertEqual(cmd_srt[cmd_srt.index("-c:v") + 1], "copy")
        self.assertEqual(cmd_srt[cmd_srt.index("-c:a") + 1], "copy")
        self.assertEqual(cmd_srt[cmd_srt.index("-c:s") + 1], "subrip")
        self.assertEqual(cmd_srt[cmd_srt.index("-f") + 1], "matroska")
        self.assertEqual(cmd_srt[-1], "pipe:1")

        cmd_ass = build_ffmpeg_soft_mux_cmd(
            "http://127.0.0.1:8090/stream/anime.mkv?link=abc&index=1&play",
            r"E:\subs\anime.ass",
            subtitle_ext="ass",
            subtitle_lang="ja",
            start_sec=120.5,
        )
        self.assertEqual(cmd_ass[cmd_ass.index("-c:s") + 1], "ass")
        self.assertIn("language=jpn", cmd_ass)
        self.assertEqual(cmd_ass.count("-ss"), 2)

    def test_burn_in_cmd_amf_and_libx264(self) -> None:
        cmd_hevc = build_ffmpeg_burn_in_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            r"E:\SniffCast\sub.ass",
            subtitle_ext="ass",
            encoder="hevc_amf",
        )
        self.assertEqual(cmd_hevc[cmd_hevc.index("-c:v") + 1], "hevc_amf")
        vf = cmd_hevc[cmd_hevc.index("-vf") + 1]
        self.assertEqual(vf, r"ass='E\:/SniffCast/sub.ass'")
        self.assertEqual(cmd_hevc[cmd_hevc.index("-f") + 1], "mp4")
        self.assertIn("frag_keyframe+empty_moov+default_base_moof", cmd_hevc)

        cmd_x264 = build_ffmpeg_burn_in_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            r"E:\SniffCast\sub.srt",
            subtitle_ext="srt",
            encoder="libx264",
        )
        self.assertEqual(cmd_x264[cmd_x264.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd_x264[cmd_x264.index("-vf") + 1], r"subtitles='E\:/SniffCast/sub.srt'")

        # Embedded subtitle burn-in fallback (no external file)
        cmd_emb = build_ffmpeg_burn_in_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            None,
            embedded_stream_index=2,
            encoder="h264_amf",
        )
        self.assertEqual(cmd_emb[cmd_emb.index("-c:v") + 1], "h264_amf")
        self.assertIn(":si=2", cmd_emb[cmd_emb.index("-vf") + 1])


class TestMagnetEngineMockedTorrServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.recorded_requests: list[tuple[str, str, dict | None]] = []
        self.get_poll_count = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            body = json.loads(request.content.decode("utf-8")) if request.content else None
            self.recorded_requests.append((request.method, path, body))

            if path == "/echo":
                return httpx.Response(200, text="MatriX.152")

            if path == "/settings" and body:
                if body.get("action") == "get":
                    return httpx.Response(200, json={"PeersListenPort": 32000, "UseDisk": True})
                if body.get("action") == "set":
                    return httpx.Response(200, json={"ok": True})

            if path == "/torrents" and body:
                action = body.get("action")
                if action == "add":
                    # Simulate metadata not ready on add, ready on second get poll
                    return httpx.Response(
                        200,
                        json={
                            "hash": SAMPLE_HEX_HASH,
                            "title": "Test Show S01",
                            "file_stats": [],
                        },
                    )
                if action == "get":
                    self.get_poll_count += 1
                    if self.get_poll_count == 1:
                        return httpx.Response(
                            200,
                            json={
                                "hash": SAMPLE_HEX_HASH,
                                "title": "Test Show S01",
                                "file_stats": [],
                            },
                        )
                    return httpx.Response(
                        200,
                        json={
                            "hash": SAMPLE_HEX_HASH,
                            "title": "Test Show S01",
                            "stat": 3,
                            "download_speed": 12_500_000.0,
                            "active_peers": 24,
                            "preload_size": 20_000_000,
                            "preloaded_bytes": 15_000_000,
                            "file_stats": [
                                {"id": 1, "path": "TestShow/Sample.mkv", "length": 10 * 1024**2},
                                {"id": 2, "path": "TestShow/TestShow.S01E02.mkv", "length": 2 * 1024**3},
                                {"id": 3, "path": "TestShow/TestShow.S01E01.mkv", "length": 2 * 1024**3},
                                {"id": 4, "path": "TestShow/TestShow.S01E01.chs.srt", "length": 64_000},
                            ],
                        },
                    )
                if action == "drop":
                    return httpx.Response(200, json={"ok": True})

            if path.startswith("/stream/"):
                return httpx.Response(200, content=b"1\n00:00:01,000 --> 00:00:04,000\nHello\n")

            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        self.mock_client = httpx.AsyncClient(base_url="http://127.0.0.1:8090", transport=transport)
        self.engine = MagnetEngine(
            data_dir=Path(self.tmpdir.name),
            http_client=self.mock_client,
        )

    async def asyncTearDown(self) -> None:
        await self.engine.cleanup_active_stream(drop_torrent=False)
        await self.mock_client.aclose()
        self.tmpdir.cleanup()

    async def test_configure_ram_cache_preserves_defaults_and_disables_disk(self) -> None:
        merged = await self.engine.configure_ram_cache(cache_mb=1024)
        self.assertFalse(merged["UseDisk"])
        self.assertEqual(merged["CacheSize"], 1024 * 1024 * 1024)
        self.assertEqual(merged["PreloadCache"], 20)
        self.assertEqual(merged["PeersListenPort"], 32000)

        set_calls = [
            body
            for _, path, body in self.recorded_requests
            if path == "/settings" and body and body.get("action") == "set"
        ]
        self.assertEqual(len(set_calls), 1)
        self.assertFalse(set_calls[0]["sets"]["UseDisk"])

    async def test_inspect_magnet_polls_filters_sorts_and_matches_subs(self) -> None:
        result = await self.engine.inspect_magnet(
            SAMPLE_MAGNET, timeout_sec=5.0, poll_interval_sec=0.01
        )
        self.assertEqual(result["info_hash"], SAMPLE_HEX_HASH)
        self.assertEqual(result["title"], "Test Show S01")
        self.assertEqual(len(result["files"]), 2)
        # S01E01 (id=3) sorted before S01E02 (id=2), 10MB Sample excluded
        self.assertEqual(result["files"][0]["index"], 3)
        self.assertEqual(result["files"][0]["sizeBytes"], 2 * 1024**3)
        self.assertEqual(result["files"][0]["subtitles"][0]["id"], "ext:4")
        self.assertEqual(result["files"][1]["index"], 2)

    async def test_cast_magnet_three_tier_subtitle_strategies_and_stats(self) -> None:
        await self.engine.inspect_magnet(SAMPLE_MAGNET, timeout_sec=5.0, poll_interval_sec=0.01)

        fake_dlna_status = {
            "connected": True,
            "device": None,
            "transport_state": "PLAYING",
            "position": 0.0,
            "duration": 0.0,
            "volume": 30,
            "muted": False,
            "media": {"url": "", "title": "", "source_type": "magnet"},
            "lan_ip": "192.168.31.240",
            "base_url": "http://192.168.31.240:8000",
            "error": None,
        }

        with (
            patch.object(
                me.dlna_controller,
                "cast_url",
                new_callable=AsyncMock,
                side_effect=lambda **kwargs: {**fake_dlna_status, "cast_kwargs": kwargs},
            ) as mock_cast,
            patch.object(AppConfig, "resolved_lan_ip", return_value="192.168.31.240"),
            patch.object(me, "select_burn_in_encoder", return_value="hevc_amf"),
        ):
            # 1) auto mode -> direct LAN stream + external .srt subtitle_url for CaptionInfoEx
            res_auto = await self.engine.cast_magnet(
                magnet_uri=SAMPLE_MAGNET,
                file_index=3,
                subtitle_mode="auto",
            )
            kw_auto = res_auto["cast_kwargs"]
            self.assertIn("http://192.168.31.240:8090/stream/TestShow.S01E01.mkv", kw_auto["url"])
            self.assertIn(f"link={SAMPLE_HEX_HASH}&index=3&play", kw_auto["url"])
            self.assertIn("http://192.168.31.240:8090/stream/TestShow.S01E01.chs.srt", kw_auto["subtitle_url"])
            self.assertEqual(res_auto["magnet_stats"]["downloadSpeedBytes"], 12_500_000)
            self.assertEqual(res_auto["magnet_stats"]["peers"], 24)
            self.assertEqual(res_auto["magnet_stats"]["preloadPercent"], 75.0)
            self.assertEqual(res_auto["magnet_stats"]["activeFileIndex"], 3)

            # 2) external_soft mode -> /api/magnet/mux/{session_id}.mkv with temp sub downloaded
            res_soft = await self.engine.cast_magnet(
                magnet_uri=SAMPLE_MAGNET,
                file_index=3,
                subtitle_mode="external_soft",
            )
            kw_soft = res_soft["cast_kwargs"]
            self.assertRegex(kw_soft["url"], r"^http://192\.168\.31\.240:8000/api/magnet/mux/[a-f0-9]+\.mkv$")
            self.assertEqual(kw_soft["mime_type"], "video/x-matroska")
            self.assertIsNone(kw_soft["subtitle_url"])
            self.assertEqual(len(self.engine._sessions), 1)

            # 3) burn_in mode -> /api/magnet/mux/{session_id}.mp4 and previous session cleaned up
            res_burn = await self.engine.cast_magnet(
                magnet_uri=SAMPLE_MAGNET,
                file_index=3,
                subtitle_mode="burn_in",
            )
            kw_burn = res_burn["cast_kwargs"]
            self.assertRegex(kw_burn["url"], r"^http://192\.168\.31\.240:8000/api/magnet/mux/[a-f0-9]+\.mp4$")
            self.assertEqual(kw_burn["mime_type"], "video/mp4")
            self.assertIsNone(kw_burn["subtitle_url"])
            self.assertEqual(len(self.engine._sessions), 1)
            self.assertEqual(mock_cast.await_count, 3)

            # 4) off mode -> direct LAN stream, subtitle_url=None
            res_off = await self.engine.cast_magnet(
                magnet_uri=SAMPLE_MAGNET,
                file_index=3,
                subtitle_mode="off",
            )
            self.assertIsNone(res_off["cast_kwargs"]["subtitle_url"])
            self.assertEqual(len(self.engine._sessions), 0)

    async def test_fastapi_router_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(router)

        with (
            patch.object(me, "magnet_engine", self.engine),
            patch.object(
                me.dlna_controller,
                "cast_url",
                new_callable=AsyncMock,
                return_value={
                    "connected": True,
                    "device": None,
                    "transport_state": "PLAYING",
                    "position": 0.0,
                    "duration": 0.0,
                    "volume": 50,
                    "muted": False,
                    "media": {"url": "http://test", "title": "Test", "source_type": "magnet"},
                    "lan_ip": "192.168.31.240",
                    "base_url": "http://192.168.31.240:8000",
                    "error": None,
                },
            ),
        ):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                r_inspect = await client.post("/api/magnet/inspect", json={"magnet_uri": SAMPLE_MAGNET})
                self.assertEqual(r_inspect.status_code, 200)
                data = r_inspect.json()
                self.assertEqual(data["info_hash"], SAMPLE_HEX_HASH)
                self.assertEqual(len(data["files"]), 2)

                r_cast = await client.post(
                    "/api/cast/magnet",
                    json={
                        "magnet_uri": SAMPLE_MAGNET,
                        "file_index": 3,
                        "subtitle_mode": "external_soft",
                    },
                )
                self.assertEqual(r_cast.status_code, 200)
                sid = next(iter(self.engine._sessions.keys()))

                r_head = await client.head(f"/api/magnet/mux/{sid}.mkv")
                self.assertEqual(r_head.status_code, 200)
                self.assertEqual(r_head.headers["content-type"], "video/x-matroska")
                self.assertEqual(r_head.headers["transfermode.dlna.org"], "Streaming")

                r_missing = await client.head("/api/magnet/mux/doesnotexist.mp4")
                self.assertEqual(r_missing.status_code, 404)

    async def test_cast_magnet_rollback_on_dlna_failure(self) -> None:
        await self.engine.inspect_magnet(SAMPLE_MAGNET, timeout_sec=5.0, poll_interval_sec=0.01)

        with (
            patch.object(
                me.dlna_controller,
                "cast_url",
                new_callable=AsyncMock,
                side_effect=RuntimeError("尚未连接投屏设备"),
            ),
            patch.object(AppConfig, "resolved_lan_ip", return_value="192.168.31.240"),
        ):
            with self.assertRaisesRegex(RuntimeError, "尚未连接投屏设备"):
                await self.engine.cast_magnet(
                    magnet_uri=SAMPLE_MAGNET,
                    file_index=3,
                    subtitle_mode="external_soft",
                )

        self.assertEqual(len(self.engine._sessions), 0)
        self.assertIsNone(self.engine._active_hash)
        self.assertIsNone(self.engine._active_file_index)
        self.assertIsNone(self.engine._stats_task)
        self.assertIsNone(self.engine.get_runtime_stats())
        subs_dir = Path(self.tmpdir.name) / "subs"
        leftover = list(subs_dir.glob("*")) if subs_dir.exists() else []
        self.assertEqual(leftover, [])

    async def test_stream_mux_session_drains_large_stderr_without_deadlock(self) -> None:
        session = MuxSession(
            session_id="stderrtest01",
            mode="external_soft",
            info_hash=SAMPLE_HEX_HASH,
            file_index=3,
            video_local_url="http://127.0.0.1:8090/stream/test.mkv",
        )
        # Child script writes ~70 KB to stderr (>> 4 KB Windows pipe buffer) then writes payload to stdout
        script = (
            "import sys; "
            "sys.stderr.write(('WARN line\\n') * 7000); sys.stderr.flush(); "
            "sys.stdout.buffer.write(b'MKV_PAYLOAD_OK'); sys.stdout.buffer.flush()"
        )
        with patch.object(
            self.engine,
            "build_session_ffmpeg_cmd",
            return_value=[sys.executable, "-c", script],
        ):
            chunks: list[bytes] = []
            async for chunk in self.engine.stream_mux_session(session):
                chunks.append(chunk)

        self.assertEqual(b"".join(chunks), b"MKV_PAYLOAD_OK")
        self.assertIsNone(session.active_proc)



class TestMagnetProxyEnvIsolation(unittest.TestCase):
    def test_magnet_stream_mux_strips_proxy_env_vars(self) -> None:
        engine = MagnetEngine()
        sess = MuxSession(
            session_id="muxenv",
            info_hash="0" * 40,
            file_index=1,
            mode="external_soft",
            video_local_url="http://127.0.0.1:8090/stream/v.mkv",
        )
        captured_env: dict[str, str] = {}

        async def fake_exec(*args, **kwargs):
            captured_env.update(kwargs.get("env") or {})
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = MagicMock()
            proc.stdout.read = AsyncMock(side_effect=[b"MKV", b""])
            proc.stderr = MagicMock()
            proc.stderr.readline = AsyncMock(return_value=b"")
            proc.wait = AsyncMock(return_value=0)
            return proc

        async def _consume() -> bytes:
            chunks: list[bytes] = []
            async for ch in engine.stream_mux_session(sess):
                chunks.append(ch)
            return b"".join(chunks)

        with (
            patch.dict(
                os.environ,
                {
                    "HTTP_PROXY": "http://127.0.0.1:7890",
                    "HTTPS_PROXY": "http://127.0.0.1:7890",
                    "ALL_PROXY": "socks5://127.0.0.1:7891",
                    "SNIFFCAST_MUX_KEEP": "yes",
                },
                clear=False,
            ),
            patch.object(engine, "build_session_ffmpeg_cmd", return_value=["ffmpeg", "-version"]),
            patch("backend.core.process.asyncio.create_subprocess_exec", side_effect=fake_exec),
        ):
            out = asyncio.run(_consume())

        self.assertEqual(out, b"MKV")
        lower_keys = {k.lower() for k in captured_env}
        self.assertNotIn("http_proxy", lower_keys)
        self.assertNotIn("https_proxy", lower_keys)
        self.assertNotIn("all_proxy", lower_keys)
        self.assertEqual(captured_env.get("SNIFFCAST_MUX_KEEP"), "yes")

    def test_magnet_torrserver_spawn_strips_proxy_env_vars(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_path = Path(tmpdir) / "TorrServer.exe"
            bin_path.write_bytes(b"MZ" + b"\x00" * 32)
            data_dir = Path(tmpdir) / "data"

            engine = MagnetEngine(torrserver_bin=bin_path, data_dir=data_dir)
            fake_proc = MagicMock()
            fake_proc.poll.return_value = None

            alive_calls = [False, True]

            async def fake_alive() -> bool:
                return alive_calls.pop(0) if alive_calls else True

            captured_env: dict[str, str] = {}

            def fake_popen(cmd, **kwargs):
                captured_env.update(kwargs.get("env") or {})
                return fake_proc

            with (
                patch.dict(
                    os.environ,
                    {
                        "HTTP_PROXY": "http://127.0.0.1:7890",
                        "HTTPS_PROXY": "http://127.0.0.1:7890",
                        "ALL_PROXY": "socks5://127.0.0.1:7891",
                        "http_proxy": "http://127.0.0.1:7890",
                        "https_proxy": "http://127.0.0.1:7890",
                        "all_proxy": "socks5://127.0.0.1:7891",
                        "SNIFFCAST_KEEP_ME": "1",
                    },
                    clear=False,
                ),
                patch.object(engine, "_is_torrserver_alive", side_effect=fake_alive),
                patch.object(engine, "configure_ram_cache", new_callable=AsyncMock),
                patch("backend.magnet.streaming.torrserver.subprocess.Popen", side_effect=fake_popen),
            ):
                asyncio.run(engine.start())

            lower_keys = {k.lower() for k in captured_env}
            self.assertNotIn("http_proxy", lower_keys)
            self.assertNotIn("https_proxy", lower_keys)
            self.assertNotIn("all_proxy", lower_keys)
            self.assertEqual(captured_env.get("SNIFFCAST_KEEP_ME"), "1")



if __name__ == "__main__":
    unittest.main()
