"""Magnet playback, streaming and route integration with TorrServer."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from backend.core.config import AppConfig
from backend.magnet import engine as me
from backend.magnet.engine import MagnetEngine
from backend.magnet.models import MuxSession
from backend.magnet.routes import router
from tests.magnet.samples import SAMPLE_HEX_HASH, SAMPLE_MAGNET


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


if __name__ == "__main__":
    unittest.main()
