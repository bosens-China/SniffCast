"""Gateway logging, configuration and static media endpoints."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from backend import main
from backend.api.gateway import read_local_logs


class TestGatewayContractsAndStaticGuard(unittest.TestCase):
    def test_logs_endpoint_loopback_only(self) -> None:
        from fastapi import HTTPException

        fake_lan_req = MagicMock()
        fake_lan_req.client = MagicMock(host="192.168.31.99")
        with self.assertRaises(HTTPException) as ctx:
            read_local_logs(fake_lan_req, main.LOG_FILE, lines=20)
        self.assertEqual(ctx.exception.status_code, 403)

        fake_local_req = MagicMock()
        fake_local_req.client = MagicMock(host="127.0.0.1")
        local_res = read_local_logs(fake_local_req, main.LOG_FILE, lines=20)
        self.assertIn("lines", local_res)

    def test_post_config_returns_network_candidates(self) -> None:
        from backend.core import config as core_config

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(core_config, "CONFIG_FILE", Path(tmpdir) / "config.json"),
            patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
            patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
            TestClient(main.app) as client,
        ):
            r_get = client.get("/api/config")
            self.assertEqual(r_get.status_code, 200)
            self.assertIn("network_candidates", r_get.json())

            r_post = client.post("/api/config", json={"ssdp_timeout": 5})
            self.assertEqual(r_post.status_code, 200)
            body = r_post.json()
            self.assertEqual(body["config"]["ssdp_timeout"], 5)
            self.assertIn("network_candidates", body)
            self.assertIsInstance(body["network_candidates"], list)

    def test_serve_test_media_starlette_range_and_404_and_static_503(self) -> None:
        from backend.api import control as api_control

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(api_control, "TEST_MEDIA_DIR", Path(tmpdir)),
            patch.object(main, "STATIC_DIR", Path(tmpdir) / "missing_static"),
            patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
            patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
            TestClient(main.app) as client,
        ):
            # Missing test media -> explicit 404 (not Starlette RuntimeError)
            self.assertEqual(client.get("/media/test/does_not_exist.mp4").status_code, 404)

            # Present media -> 206 Range + DLNA headers preserved by Starlette FileResponse
            sample = Path(tmpdir) / "clip.mp4"
            sample.write_bytes(b"0123456789ABCDEF")
            r_range = client.get("/media/test/clip.mp4", headers={"Range": "bytes=4-7"})
            self.assertEqual(r_range.status_code, 206)
            self.assertEqual(r_range.content, b"4567")
            self.assertEqual(r_range.headers.get("content-range"), "bytes 4-7/16")
            self.assertEqual(r_range.headers.get("transfermode.dlna.org"), "Streaming")
            self.assertIn("DLNA.ORG_OP=01", r_range.headers.get("contentfeatures.dlna.org", ""))

            # Dev mode serves pure API notice on / instead of stale static HTML or hardcoded Vite port
            with patch.dict("os.environ", {"SNIFFCAST_DEV_MODE": "1"}):
                r_dev = client.get("/")
                self.assertEqual(r_dev.status_code, 200)
                self.assertEqual(r_dev.json()["mode"], "dev")

            # Missing static build -> friendly 503 on /, /manifest.json and /sw.js, 404 on /assets/* and /icons/*
            self.assertEqual(client.get("/").status_code, 503)
            self.assertEqual(client.get("/manifest.json").status_code, 503)
            self.assertEqual(client.get("/sw.js").status_code, 503)
            self.assertEqual(client.get("/assets/missing.js").status_code, 404)
            self.assertEqual(client.get("/icons/icon-192.png").status_code, 404)

    def test_pwa_static_endpoints_and_icon_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            static_dir = Path(tmpdir)
            icons_dir = static_dir / "icons"
            icons_dir.mkdir(parents=True, exist_ok=True)
            (static_dir / "index.html").write_text("<!doctype html><title>SniffCast</title>", encoding="utf-8")
            (static_dir / "manifest.json").write_text('{"name":"SniffCast"}', encoding="utf-8")
            (static_dir / "sw.js").write_text("self.addEventListener('fetch', () => {});", encoding="utf-8")
            (static_dir / "secret.txt").write_text("top-secret", encoding="utf-8")
            png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
            (icons_dir / "icon-192.png").write_bytes(png_bytes)
            (icons_dir / "badge.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")

            with (
                patch.object(main, "STATIC_DIR", static_dir),
                patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
                patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
                patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
                patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
                patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
                patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
                patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
                TestClient(main.app) as client,
            ):
                r_sw = client.get("/sw.js")
                self.assertEqual(r_sw.status_code, 200)
                self.assertTrue(r_sw.headers.get("content-type", "").startswith("application/javascript"))
                self.assertEqual(r_sw.headers.get("cache-control"), "no-cache")
                self.assertEqual(r_sw.headers.get("service-worker-allowed"), "/")
                self.assertIn("fetch", r_sw.text)

                r_manifest = client.get("/manifest.json")
                self.assertEqual(r_manifest.status_code, 200)
                self.assertTrue(r_manifest.headers.get("content-type", "").startswith("application/manifest+json"))
                self.assertEqual(r_manifest.headers.get("cache-control"), "no-cache")

                r_png = client.get("/icons/icon-192.png")
                self.assertEqual(r_png.status_code, 200)
                self.assertEqual(r_png.headers.get("content-type"), "image/png")
                self.assertEqual(r_png.content, png_bytes)

                r_svg = client.get("/icons/badge.svg")
                self.assertEqual(r_svg.status_code, 200)
                self.assertTrue(r_svg.headers.get("content-type", "").startswith("image/svg+xml"))

                self.assertEqual(client.get("/icons/missing.png").status_code, 404)
                self.assertEqual(client.get("/icons/%2e%2e/secret.txt").status_code, 404)
                self.assertEqual(client.get("/icons/..%2fsecret.txt").status_code, 404)
                self.assertEqual(client.get("/icons/../secret.txt").status_code, 404)

    def test_cors_and_origin_guard_reject_arbitrary_websites(self) -> None:
        from backend.core import config as core_config

        ext_origin = "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        evil_origin = "https://evil.example.com"

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(core_config, "CONFIG_FILE", Path(tmpdir) / "config.json"),
            patch.object(main.dlna_controller, "start", new_callable=AsyncMock),
            patch.object(main.dlna_controller, "stop", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "start", new_callable=AsyncMock),
            patch.object(main.magnet_engine, "stop", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "start", new_callable=AsyncMock),
            patch.object(main.youtube_engine, "stop", new_callable=AsyncMock),
            patch.object(main.proxy_manager, "aclose", new_callable=AsyncMock),
            TestClient(main.app) as client,
        ):
            # Arbitrary website Origin is rejected on /api/logs and /api/config and gets no ACAO header
            r_logs_evil = client.get("/api/logs", headers={"Origin": evil_origin})
            self.assertEqual(r_logs_evil.status_code, 403)
            self.assertNotIn("access-control-allow-origin", r_logs_evil.headers)

            r_cfg_get_evil = client.get("/api/config", headers={"Origin": evil_origin})
            self.assertEqual(r_cfg_get_evil.status_code, 403)
            self.assertNotIn("access-control-allow-origin", r_cfg_get_evil.headers)

            r_cfg_post_evil = client.post(
                "/api/config",
                json={"ssdp_timeout": 5},
                headers={"Origin": evil_origin},
            )
            self.assertEqual(r_cfg_post_evil.status_code, 403)

            # Same-origin and Chrome extension Origins are allowed (and extension receives CORS header)
            r_cfg_same = client.get("/api/config", headers={"Origin": "http://testserver"})
            self.assertEqual(r_cfg_same.status_code, 200)

            r_cfg_ext = client.get("/api/config", headers={"Origin": ext_origin})
            self.assertEqual(r_cfg_ext.status_code, 200)
            self.assertEqual(r_cfg_ext.headers.get("access-control-allow-origin"), ext_origin)

    def test_ensure_test_media_falls_back_to_popen_on_selector_loop(self) -> None:
        import asyncio
        import subprocess
        from backend.api import test_media

        popen_cmds: list[list[str]] = []

        class _FakePopen(subprocess.Popen[bytes]):
            def __init__(self, cmd: list[str], **_kwargs: object) -> None:
                popen_cmds.append(list(cmd))
                self.stdout = None
                self.stderr = None
                self.returncode = 0

            def poll(self) -> int:
                return 0

            def communicate(self, input=None, timeout=None):  # type: ignore[override]
                return b"", b""

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with (
                patch.object(test_media, "TEST_MP4", root / "test.mp4"),
                patch.object(test_media, "TEST_SRT", root / "test.srt"),
                patch.object(test_media, "TEST_MKV", root / "test.mkv"),
                patch("backend.api.test_media.shutil.which", return_value="ffmpeg"),
                patch(
                    "backend.core.process.asyncio.create_subprocess_exec",
                    side_effect=NotImplementedError,
                ),
                patch("backend.core.process.subprocess.Popen", side_effect=_FakePopen),
            ):
                files = asyncio.run(test_media.ensure_test_media(mode="mp4"))
                self.assertTrue(files["srt"].exists())

        self.assertEqual(len(popen_cmds), 1)
        self.assertEqual(popen_cmds[0][0], "ffmpeg")


if __name__ == "__main__":
    unittest.main()
