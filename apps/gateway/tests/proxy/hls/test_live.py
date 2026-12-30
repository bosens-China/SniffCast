"""End-to-end media requests through the live proxy."""

from __future__ import annotations

import re
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlparse

from backend.core.config import config_manager
from backend.core.http import HLS_MIME_TYPE
from backend.proxy.manager import ProxyManager
from tests.helpers import ThreadingHTTPServer, start_loopback_server
from tests.proxy.client import proxy_test_client
from tests.proxy.hls.upstream import (
    REQUIRED_COOKIE,
    REQUIRED_ORIGIN,
    REQUIRED_REFERER,
    REQUIRED_UA,
    SAMPLE_AUDIO_0,
    SAMPLE_INIT_BYTES,
    SAMPLE_KEY_BYTES,
    SAMPLE_MP4_BYTES,
    SAMPLE_TS_0,
    SAMPLE_TS_1,
    _make_handler,
    _MockUpstreamState,
)


class TestLiveProxyIntegration(unittest.TestCase):
    server: ThreadingHTTPServer
    upstream_base: str
    upstream_state: _MockUpstreamState

    @classmethod
    def setUpClass(cls) -> None:
        cls.upstream_state = _MockUpstreamState()
        handler = _make_handler(cls.upstream_state)
        cls.server, cls.upstream_base = start_loopback_server(handler)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        self.manager = ProxyManager(allow_local_urls=True)
        self.client = self.enterContext(proxy_test_client(self.manager))
        with self.upstream_state.lock:
            self.upstream_state.requests.clear()

    def _auth_headers(self) -> dict[str, str]:
        return {
            "referer": REQUIRED_REFERER,
            "origin": REQUIRED_ORIGIN,
            "cookie": REQUIRED_COOKIE,
            "userAgent": REQUIRED_UA,
        }

    def test_live_mp4_range_206_head_416_and_header_forwarding(self) -> None:
        with patch.object(config_manager.config, "lan_ip", "192.168.31.240"):
            proxy_url = self.manager.register_stream(
                f"{self.upstream_base}/video/movie.mp4",
                headers=self._auth_headers(),
                format="mp4",
            )
            self.assertRegex(
                proxy_url,
                r"^http://192\.168\.31\.240:8000/proxy/[0-9a-f]{10}/media\.mp4$",
            )
            path = urlparse(proxy_url).path

            # 1) Range 206 Partial Content
            resp = self.client.get(path, headers={"Range": "bytes=100-355"})
            self.assertEqual(resp.status_code, 206)
            self.assertEqual(resp.headers.get("content-range"), "bytes 100-355/4096")
            self.assertEqual(resp.headers.get("content-length"), "256")
            self.assertEqual(resp.headers.get("accept-ranges"), "bytes")
            self.assertEqual(resp.headers.get("transfermode.dlna.org"), "Streaming")
            self.assertEqual(resp.content, SAMPLE_MP4_BYTES[100:356])

            # Verify upstream actually received anti-leech + Range headers
            last_req = self.upstream_state.requests[-1]
            self.assertEqual(last_req["headers"]["referer"], REQUIRED_REFERER)
            self.assertEqual(last_req["headers"]["origin"], REQUIRED_ORIGIN)
            self.assertEqual(last_req["headers"]["cookie"], REQUIRED_COOKIE)
            self.assertEqual(last_req["headers"]["user-agent"], REQUIRED_UA)
            self.assertEqual(last_req["headers"]["range"], "bytes=100-355")

            # 2) Full GET 200
            full_resp = self.client.get(path)
            self.assertEqual(full_resp.status_code, 200)
            self.assertEqual(full_resp.headers.get("content-length"), "4096")
            self.assertEqual(full_resp.content, SAMPLE_MP4_BYTES)

            # 3) HEAD 200
            head_resp = self.client.head(path)
            self.assertEqual(head_resp.status_code, 200)
            self.assertEqual(head_resp.headers.get("content-length"), "4096")
            self.assertEqual(head_resp.headers.get("accept-ranges"), "bytes")
            self.assertEqual(head_resp.headers.get("transfermode.dlna.org"), "Streaming")
            self.assertEqual(head_resp.content, b"")

            # 4) Out-of-bounds Range -> 416
            oob_resp = self.client.get(path, headers={"Range": "bytes=99999-100000"})
            self.assertEqual(oob_resp.status_code, 416)
            self.assertEqual(oob_resp.headers.get("content-range"), "bytes */4096")

    def test_head_405_fallback_via_range_probe(self) -> None:
        proxy_url = self.manager.register_stream(
            f"{self.upstream_base}/video/nohead.mkv",
            headers=self._auth_headers(),
            format="mkv",
        )
        path = urlparse(proxy_url).path
        head_resp = self.client.head(path)
        self.assertEqual(head_resp.status_code, 200)
        self.assertEqual(head_resp.headers.get("content-length"), "4096")
        self.assertEqual(head_resp.headers.get("transfermode.dlna.org"), "Streaming")
        self.assertEqual(head_resp.content, b"")

    def test_live_recursive_hls_master_variant_key_map_segments(self) -> None:
        with patch.object(config_manager.config, "lan_ip", "192.168.31.240"):
            # Starts at a 302 redirect URL to verify follow_redirects & redirected base_url!
            proxy_url = self.manager.register_stream(
                f"{self.upstream_base}/hls/redirect.m3u8",
                headers=self._auth_headers(),
                format="hls",
            )
            index_path = urlparse(proxy_url).path

            # HEAD on index.m3u8
            head_idx = self.client.head(index_path)
            self.assertEqual(head_idx.status_code, 200)
            self.assertIn(HLS_MIME_TYPE, head_idx.headers.get("content-type", ""))
            self.assertEqual(head_idx.content, b"")

            # GET Master Playlist
            master_resp = self.client.get(index_path)
            self.assertEqual(master_resp.status_code, 200)
            self.assertIn(HLS_MIME_TYPE, master_resp.headers.get("content-type", ""))
            master_text = master_resp.text

            # Extract rewritten audio & video sub-playlist URLs
            audio_match = re.search(r'URI="(http://192\.168\.31\.240:8000/proxy/[^"]+)"', master_text)
            self.assertIsNotNone(audio_match)
            assert audio_match is not None
            audio_sub_path = urlparse(audio_match.group(1)).path

            variant_lines = [
                ln.strip()
                for ln in master_text.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            self.assertEqual(len(variant_lines), 1)
            self.assertTrue(variant_lines[0].startswith("http://192.168.31.240:8000/proxy/"))
            variant_sub_path = urlparse(variant_lines[0]).path

            # GET Variant Media Playlist (recursively rewritten!)
            variant_resp = self.client.get(variant_sub_path)
            self.assertEqual(variant_resp.status_code, 200)
            self.assertIn(HLS_MIME_TYPE, variant_resp.headers.get("content-type", ""))
            variant_text = variant_resp.text
            self.assertNotIn("keys/k.bin", variant_text)
            self.assertNotIn("../init/header.mp4", variant_text)
            self.assertNotIn("seg0.ts", variant_text)

            key_match = re.search(
                r'#EXT-X-KEY:[^\n]*URI="(http://192\.168\.31\.240:8000/proxy/[^"]+)"',
                variant_text,
            )
            map_match = re.search(
                r'#EXT-X-MAP:[^\n]*URI="(http://192\.168\.31\.240:8000/proxy/[^"]+)"',
                variant_text,
            )
            self.assertIsNotNone(key_match)
            self.assertIsNotNone(map_match)
            assert key_match is not None and map_match is not None

            seg_lines = [
                ln.strip()
                for ln in variant_text.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            self.assertEqual(len(seg_lines), 2)

            # Fetch Encryption Key
            key_resp = self.client.get(urlparse(key_match.group(1)).path)
            self.assertEqual(key_resp.status_code, 200)
            self.assertEqual(key_resp.content, SAMPLE_KEY_BYTES)

            # Fetch fMP4 Init Map with Range 206
            map_resp = self.client.get(
                urlparse(map_match.group(1)).path,
                headers={"Range": "bytes=0-15"},
            )
            self.assertEqual(map_resp.status_code, 206)
            self.assertEqual(map_resp.content, SAMPLE_INIT_BYTES[:16])
            self.assertEqual(map_resp.headers.get("transfermode.dlna.org"), "Streaming")

            # Fetch .ts Segments
            seg0_resp = self.client.get(urlparse(seg_lines[0]).path)
            self.assertEqual(seg0_resp.status_code, 200)
            self.assertEqual(seg0_resp.content, SAMPLE_TS_0)
            self.assertIn("video/mp2t", seg0_resp.headers.get("content-type", "").lower())

            seg1_resp = self.client.get(urlparse(seg_lines[1]).path)
            self.assertEqual(seg1_resp.status_code, 200)
            self.assertEqual(seg1_resp.content, SAMPLE_TS_1)

            # Fetch Alternate Audio Sub-Playlist & its AAC segment
            audio_pl_resp = self.client.get(audio_sub_path)
            self.assertEqual(audio_pl_resp.status_code, 200)
            self.assertIn(HLS_MIME_TYPE, audio_pl_resp.headers.get("content-type", ""))
            audio_segs = [
                ln.strip()
                for ln in audio_pl_resp.text.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            self.assertEqual(len(audio_segs), 1)
            aac_resp = self.client.get(urlparse(audio_segs[0]).path)
            self.assertEqual(aac_resp.status_code, 200)
            self.assertEqual(aac_resp.content, SAMPLE_AUDIO_0)

    def test_cast_proxy_endpoint_and_inspect_hls(self) -> None:
        fake_status = {
            "connected": True,
            "device": None,
            "transport_state": "PLAYING",
            "position": 0.0,
            "duration": 10.5,
            "volume": 30,
            "muted": False,
            "media": {
                "url": "http://192.168.31.240:8000/proxy/mock/index.m3u8",
                "title": "Test HLS",
                "source_type": "proxy",
                "mime_type": HLS_MIME_TYPE,
                "subtitle_url": None,
            },
            "lan_ip": "192.168.31.240",
            "base_url": "http://192.168.31.240:8000",
            "error": None,
        }

        with (
            patch.object(config_manager.config, "lan_ip", "192.168.31.240"),
            patch("backend.dlna.controller.dlna_controller.cast_url", new_callable=AsyncMock) as mock_cast,
        ):
            mock_cast.return_value = fake_status
            resp = self.client.post(
                "/api/cast/proxy",
                json={
                    "url": f"{self.upstream_base}/hls/redirect.m3u8",
                    "title": "Test HLS",
                    "mime_type": HLS_MIME_TYPE,
                    "headers": self._auth_headers(),
                    "format": "hls",
                },
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["transport_state"], "PLAYING")

            mock_cast.assert_awaited_once()
            call_kwargs = mock_cast.call_args.kwargs
            self.assertRegex(
                call_kwargs["url"],
                r"^http://192\.168\.31\.240:8000/proxy/[0-9a-f]{10}/index\.m3u8$",
            )
            self.assertEqual(call_kwargs["title"], "Test HLS")
            self.assertEqual(call_kwargs["mime_type"], HLS_MIME_TYPE)
            self.assertEqual(call_kwargs["source_type"], "proxy")
            # Probed duration from master -> variant (6.006 + 4.5 = 10.506)
            self.assertAlmostEqual(call_kwargs["virtual_duration"], 10.506, places=3)

            # Test GET /api/proxy/inspect-hls by stream_id
            stream_id = call_kwargs["extra"]["stream_id"]
            inspect_resp = self.client.get(f"/api/proxy/inspect-hls?stream_id={stream_id}")
            self.assertEqual(inspect_resp.status_code, 200)
            info = inspect_resp.json()
            self.assertTrue(info["is_master"])
            self.assertTrue(info["encrypted"])
            self.assertFalse(info["is_live"])
            self.assertEqual(info["segment_count"], 2)
            self.assertAlmostEqual(info["duration"], 10.506, places=3)

            # Test GET /api/proxy/inspect-hls by direct url + query headers
            direct_inspect = self.client.get(
                "/api/proxy/inspect-hls",
                params={
                    "url": f"{self.upstream_base}/hls/nested/v1080/index.m3u8",
                    "referer": REQUIRED_REFERER,
                    "origin": REQUIRED_ORIGIN,
                    "cookie": REQUIRED_COOKIE,
                    "user_agent": REQUIRED_UA,
                },
            )
            self.assertEqual(direct_inspect.status_code, 200)
            dinfo = direct_inspect.json()
            self.assertFalse(dinfo["is_master"])
            self.assertAlmostEqual(dinfo["duration"], 10.506, places=3)

            # Test POST /api/proxy/inspect-hls (keeps cookies/headers out of URL query strings)
            post_inspect = self.client.post(
                "/api/proxy/inspect-hls",
                json={
                    "url": f"{self.upstream_base}/hls/nested/v1080/index.m3u8",
                    "referer": REQUIRED_REFERER,
                    "origin": REQUIRED_ORIGIN,
                    "cookie": REQUIRED_COOKIE,
                    "user_agent": REQUIRED_UA,
                },
            )
            self.assertEqual(post_inspect.status_code, 200)
            pinfo = post_inspect.json()
            self.assertFalse(pinfo["is_master"])
            self.assertAlmostEqual(pinfo["duration"], 10.506, places=3)

    def test_cast_proxy_mp4_end_to_end(self) -> None:
        fake_status = {
            "connected": True,
            "device": None,
            "transport_state": "PLAYING",
            "position": 0.0,
            "duration": 0.0,
            "volume": 30,
            "muted": False,
            "media": {
                "url": "http://192.168.31.240:8000/proxy/mock/media.mp4",
                "title": "Movie MP4",
                "source_type": "proxy",
                "mime_type": "video/mp4",
                "subtitle_url": None,
            },
            "lan_ip": "192.168.31.240",
            "base_url": "http://192.168.31.240:8000",
            "error": None,
        }

        with (
            patch.object(config_manager.config, "lan_ip", "192.168.31.240"),
            patch("backend.dlna.controller.dlna_controller.cast_url", new_callable=AsyncMock) as mock_cast,
        ):
            mock_cast.return_value = fake_status
            resp = self.client.post(
                "/api/cast/proxy",
                json={
                    "url": f"{self.upstream_base}/video/movie.mp4",
                    "title": "Movie MP4",
                    "mime_type": "video/mp4",
                    "headers": self._auth_headers(),
                    "format": "mp4",
                },
            )
            self.assertEqual(resp.status_code, 200)
            call_kwargs = mock_cast.call_args.kwargs
            proxy_url = call_kwargs["url"]
            self.assertRegex(
                proxy_url,
                r"^http://192\.168\.31\.240:8000/proxy/[0-9a-f]{10}/media\.mp4$",
            )
            self.assertEqual(call_kwargs["source_type"], "proxy")
            self.assertIsNone(call_kwargs["virtual_duration"])

            # Verify TV can immediately stream Range bytes from the registered proxy URL
            range_resp = self.client.get(
                urlparse(proxy_url).path,
                headers={"Range": "bytes=0-63"},
            )
            self.assertEqual(range_resp.status_code, 206)
            self.assertEqual(range_resp.content, SAMPLE_MP4_BYTES[:64])
            self.assertEqual(self.client.get("/proxy/nonexistent/index.m3u8").status_code, 404)
            self.assertEqual(self.client.get("/proxy/nonexistent/sub/deadbeef").status_code, 404)


if __name__ == "__main__":
    unittest.main()
