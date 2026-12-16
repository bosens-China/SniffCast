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

            # Dev mode redirects / to Vite dev server instead of serving stale static bundle
            with patch.dict("os.environ", {"SNIFFCAST_DEV_REMOTE_URL": "http://127.0.0.1:5173"}):
                r_dev = client.get("/", follow_redirects=False)
                self.assertEqual(r_dev.status_code, 302)
                self.assertEqual(r_dev.headers.get("location"), "http://127.0.0.1:5173/")

            # Missing static build -> friendly 503 on / and /manifest.json, 404 on /assets/*
            self.assertEqual(client.get("/").status_code, 503)
            self.assertEqual(client.get("/manifest.json").status_code, 503)
            self.assertEqual(client.get("/assets/missing.js").status_code, 404)


if __name__ == "__main__":
    unittest.main()
