"""Unit and integration tests for backend.proxy_hls."""

from __future__ import annotations

import asyncio
import http.server
import re
import threading
import time
import unittest
from typing import Any
from unittest.mock import AsyncMock, patch
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.config import config_manager
from backend.core.http import HLS_MIME_TYPE
from backend.network.cache import RouteDecision
from backend.proxy.manager import ProxyManager, proxy_manager
from backend.proxy.models import calculate_m3u8_duration, normalize_upstream_headers
from backend.proxy.routes import router
from tests.helpers import ThreadingHTTPServer, start_loopback_server


REQUIRED_REFERER = "https://player.example.com/watch/42"
REQUIRED_ORIGIN = "https://player.example.com"
REQUIRED_COOKIE = "session_token=secret_cookie_123"
REQUIRED_UA = "SniffCastTestAgent/1.0"

SAMPLE_MP4_BYTES = bytes((i % 251) for i in range(4096))
SAMPLE_KEY_BYTES = b"\x00\x11\x22\x33\x44\x55\x66\x77\x88\x99\xaa\xbb\xcc\xdd\xee\xff"
SAMPLE_INIT_BYTES = b"ftypisom" + bytes(range(64))
SAMPLE_TS_0 = b"G\x40\x00\x10" + b"TS_SEG_0_" * 32
SAMPLE_TS_1 = b"G\x40\x00\x11" + b"TS_SEG_1_" * 32
SAMPLE_AUDIO_0 = b"AAC_CHUNK_" * 20

MASTER_M3U8 = (
    "#EXTM3U\n"
    "#EXT-X-VERSION:6\n"
    '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",DEFAULT=YES,URI="audio/en.m3u8"\n'
    "#EXT-X-STREAM-INF:BANDWIDTH=2800000,RESOLUTION=1920x1080,AUDIO=\"aud\"\n"
    "v1080/index.m3u8\n"
)

VARIANT_M3U8 = (
    "#EXTM3U\n"
    "#EXT-X-VERSION:6\n"
    "#EXT-X-TARGETDURATION:6\n"
    '#EXT-X-KEY:METHOD=AES-128,URI="keys/k.bin",IV=0x00000000000000000000000000000001\n'
    '#EXT-X-MAP:URI="../init/header.mp4"\n'
    "#EXTINF:6.006,\n"
    "seg0.ts\n"
    "#EXTINF:4.5,segment two\n"
    "../v1080/seg1.ts?part=2\n"
    "#EXT-X-ENDLIST\n"
)

AUDIO_M3U8 = (
    "#EXTM3U\n"
    "#EXT-X-TARGETDURATION:10\n"
    "#EXTINF:10.506,\n"
    "a0.aac\n"
    "#EXT-X-ENDLIST\n"
)


class _MockUpstreamState:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def record(self, method: str, path: str, headers: dict[str, str]) -> None:
        with self.lock:
            self.requests.append(
                {
                    "method": method,
                    "path": path,
                    "headers": {k.lower(): v for k, v in headers.items()},
                }
            )


def _make_handler(state: _MockUpstreamState):
    class MockUpstreamHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _check_auth(self) -> bool:
            state.record(self.command, self.path, dict(self.headers.items()))
            if (
                self.headers.get("Referer") != REQUIRED_REFERER
                or self.headers.get("Origin") != REQUIRED_ORIGIN
                or self.headers.get("Cookie") != REQUIRED_COOKIE
                or self.headers.get("User-Agent") != REQUIRED_UA
            ):
                body = b"Forbidden: anti-leech header mismatch"
                self.send_response(403)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
                return False
            return True

        def _send_bytes_with_range(self, data: bytes, content_type: str) -> None:
            total = len(data)
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                spec = range_hdr[6:].split(",")[0].strip()
                start_s, end_s = spec.split("-", 1)
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else total - 1
                if start >= total or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, total - 1)
                chunk = data[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", content_type)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(chunk)
                return

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(total))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def do_HEAD(self) -> None:
            if not self._check_auth():
                return
            path = urlparse(self.path).path
            if path == "/video/nohead.mkv":
                self.send_response(405)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._dispatch(path)

        def do_GET(self) -> None:
            if not self._check_auth():
                return
            path = urlparse(self.path).path
            self._dispatch(path)

        def _dispatch(self, path: str) -> None:
            if path == "/hls/redirect.m3u8":
                self.send_response(302)
                self.send_header("Location", "/hls/nested/master.m3u8")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            routes: dict[str, tuple[bytes, str]] = {
                "/hls/nested/master.m3u8": (
                    MASTER_M3U8.encode("utf-8"),
                    HLS_MIME_TYPE,
                ),
                "/hls/nested/v1080/index.m3u8": (
                    VARIANT_M3U8.encode("utf-8"),
                    HLS_MIME_TYPE,
                ),
                "/hls/nested/audio/en.m3u8": (
                    AUDIO_M3U8.encode("utf-8"),
                    HLS_MIME_TYPE,
                ),
                "/hls/nested/v1080/keys/k.bin": (
                    SAMPLE_KEY_BYTES,
                    "application/octet-stream",
                ),
                "/hls/nested/init/header.mp4": (
                    SAMPLE_INIT_BYTES,
                    "video/mp4",
                ),
                "/hls/nested/v1080/seg0.ts": (
                    SAMPLE_TS_0,
                    "video/MP2T",
                ),
                "/hls/nested/v1080/seg1.ts": (
                    SAMPLE_TS_1,
                    "video/MP2T",
                ),
                "/hls/nested/audio/a0.aac": (
                    SAMPLE_AUDIO_0,
                    "audio/aac",
                ),
                "/video/movie.mp4": (
                    SAMPLE_MP4_BYTES,
                    "video/mp4",
                ),
                "/video/nohead.mkv": (
                    SAMPLE_MP4_BYTES,
                    "video/x-matroska",
                ),
            }

            if path in routes:
                data, ctype = routes[path]
                self._send_bytes_with_range(data, ctype)
                return

            body = b"Not Found"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

    return MockUpstreamHandler


class TestCalculateDuration(unittest.TestCase):
    def test_sum_extinf_durations(self) -> None:
        playlist = (
            "\ufeff#EXTM3U\n"
            "#EXT-X-VERSION:3\n"
            "#EXTINF:6.006,\n"
            "seg0.ts\n"
            "#EXTINF:10,Some Title\n"
            "seg1.ts\n"
            "#EXTINF: 3.25 , trailing space\n"
            "seg2.ts\n"
            "#EXTINF:4.5\n"
            "seg3.ts\n"
            "#EXTINF:invalid,\n"
            "seg4.ts\n"
            "#EXT-X-ENDLIST\n"
        )
        self.assertAlmostEqual(calculate_m3u8_duration(playlist), 23.756, places=3)
        self.assertEqual(calculate_m3u8_duration(""), 0.0)
        self.assertEqual(calculate_m3u8_duration(MASTER_M3U8), 0.0)


class TestProxyManagerAndRewriter(unittest.TestCase):
    def test_header_normalization(self) -> None:
        headers = normalize_upstream_headers(
            {
                "referer": REQUIRED_REFERER,
                "origin": REQUIRED_ORIGIN,
                "cookie": REQUIRED_COOKIE,
                "userAgent": REQUIRED_UA,
                "Host": "evil.example.com",
                "Range": "bytes=0-10",
            }
        )
        self.assertEqual(headers["Referer"], REQUIRED_REFERER)
        self.assertEqual(headers["Origin"], REQUIRED_ORIGIN)
        self.assertEqual(headers["Cookie"], REQUIRED_COOKIE)
        self.assertEqual(headers["User-Agent"], REQUIRED_UA)
        self.assertNotIn("Host", headers)
        self.assertNotIn("Range", headers)

    def test_register_stream_short_urls_and_pruning(self) -> None:
        mgr = ProxyManager(ttl_seconds=10.0, max_sessions=2)
        base = "http://192.168.31.240:8000"

        hls_url = mgr.register_stream(
            "https://cdn.example.com/secret/live.m3u8?token=very_long_secret_token",
            headers={"cookie": "a=b", "referer": "https://site.example/"},
            format="hls",
            base_url=base,
        )
        self.assertRegex(hls_url, r"^http://192\.168\.31\.240:8000/proxy/[0-9a-f]{10}/index\.m3u8$")
        self.assertNotIn("token=", hls_url)
        self.assertNotIn("a=b", hls_url)

        mp4_url = mgr.register_stream(
            "https://cdn.example.com/video/clip?id=123",
            headers={"referer": "https://site.example/"},
            format="mkv",
            base_url=base,
        )
        self.assertRegex(mp4_url, r"^http://192\.168\.31\.240:8000/proxy/[0-9a-f]{10}/media\.mkv$")

        # Third registration exceeds max_sessions=2 -> oldest pruned
        first_sid = hls_url.split("/proxy/")[1].split("/")[0]
        third_url = mgr.register_stream(
            "https://cdn.example.com/video/clip.flv",
            format="flv",
            base_url=base,
        )
        self.assertTrue(third_url.endswith("/media.flv"))
        self.assertIsNone(mgr.get_session(first_sid))

        # TTL expiration pruning
        third_sid = third_url.split("/proxy/")[1].split("/")[0]
        sess = mgr.get_session(third_sid)
        self.assertIsNotNone(sess)
        assert sess is not None
        sess.created_at = time.time() - 60.0
        self.assertIsNone(mgr.get_session(third_sid))

    def test_rewrite_master_and_media_m3u8_all_tags_and_relative_urls(self) -> None:
        mgr = ProxyManager()
        base = "http://192.168.31.240:8000"
        session, _ = mgr.register_stream_session(
            "https://cdn.example.com/app/hls/master.m3u8?auth=xyz",
            format="hls",
            base_url=base,
        )

        master = (
            "\ufeff#EXTM3U\n"
            '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="ZH",URI="audio/zh.m3u8"\n'
            '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="EN",URI="../subs/en.m3u8"\n'
            '#EXT-X-I-FRAME-STREAM-INF:BANDWIDTH=200000,URI="iframes/index.m3u8"\n'
            "#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080\n"
            "variants/1080p.m3u8?q=high\n"
            "#EXT-X-STREAM-INF:BANDWIDTH=1200000,RESOLUTION=1280x720\n"
            "https://mirror.example.com/720p/stream\n"
        )
        rewritten_master = mgr.rewrite_m3u8(
            session,
            master,
            base_url="https://cdn.example.com/app/hls/master.m3u8?auth=xyz",
            proxy_base_url=base,
        )

        self.assertNotIn("audio/zh.m3u8", rewritten_master)
        self.assertNotIn("../subs/en.m3u8", rewritten_master)
        self.assertNotIn("variants/1080p.m3u8", rewritten_master)
        self.assertNotIn("mirror.example.com", rewritten_master)

        sub_pattern = re.compile(
            rf"http://192\.168\.31\.240:8000/proxy/{session.stream_id}/sub/([0-9a-f]{{8}})"
        )
        found_ids = sub_pattern.findall(rewritten_master)
        self.assertEqual(len(found_ids), 5)

        resolved_map = {session.get_sub(sid).url: session.get_sub(sid).is_playlist for sid in found_ids}  # type: ignore[union-attr]
        self.assertEqual(
            resolved_map,
            {
                "https://cdn.example.com/app/hls/audio/zh.m3u8": True,
                "https://cdn.example.com/app/subs/en.m3u8": True,
                "https://cdn.example.com/app/hls/iframes/index.m3u8": True,
                "https://cdn.example.com/app/hls/variants/1080p.m3u8?q=high": True,
                # Even without .m3u8 extension, following #EXT-X-STREAM-INF marks it as playlist!
                "https://mirror.example.com/720p/stream": True,
            },
        )

        # Now test media playlist with KEY, data: KEY, MAP, and all relative/absolute segment forms
        media = (
            "#EXTM3U\n"
            "#EXT-X-VERSION:7\n"
            '#EXT-X-KEY:METHOD=AES-128,URI="keys/aes.key",IV=0x1234\n'
            '#EXT-X-KEY:METHOD=AES-128,URI="data:text/plain;base64,QUFBQQ=="\n'
            '#EXT-X-MAP:URI="../init/init.mp4",BYTERANGE="720@0"\n'
            "#EXTINF:4.0,\n"
            "seg001.ts\n"
            "#EXTINF:4.0,\n"
            "../shared/seg002.m4s\n"
            "#EXTINF:4.0,\n"
            "/root/seg003.ts\n"
            "#EXTINF:4.0,\n"
            "//edge.example.com/seg004.ts\n"
            "#EXTINF:4.0,\n"
            "https://other.example.com/seg005.ts?sig=abc\n"
            "#EXT-X-ENDLIST\n"
        )
        rewritten_media = mgr.rewrite_m3u8(
            session,
            media,
            base_url="https://cdn.example.com/app/hls/variants/1080p.m3u8",
            proxy_base_url=base,
        )

        # Inline data: URI must remain untouched
        self.assertIn('URI="data:text/plain;base64,QUFBQQ=="', rewritten_media)
        self.assertNotIn("keys/aes.key", rewritten_media)
        self.assertNotIn("../init/init.mp4", rewritten_media)
        self.assertNotIn("seg001.ts", rewritten_media)
        self.assertNotIn("edge.example.com", rewritten_media)

        media_ids = sub_pattern.findall(rewritten_media)
        self.assertEqual(len(media_ids), 7)
        media_urls = [session.get_sub(sid).url for sid in media_ids]  # type: ignore[union-attr]
        self.assertEqual(
            media_urls,
            [
                "https://cdn.example.com/app/hls/variants/keys/aes.key",
                "https://cdn.example.com/app/hls/init/init.mp4",
                "https://cdn.example.com/app/hls/variants/seg001.ts",
                "https://cdn.example.com/app/hls/shared/seg002.m4s",
                "https://cdn.example.com/root/seg003.ts",
                "https://edge.example.com/seg004.ts",
                "https://other.example.com/seg005.ts?sig=abc",
            ],
        )
        # Verify none of those non-playlist resources are marked as playlist
        for sid in media_ids:
            self.assertFalse(session.get_sub(sid).is_playlist)  # type: ignore[union-attr]

        # Rewriting the exact same playlist reuses identical sub_ids (deduplication)
        rewritten_media_again = mgr.rewrite_m3u8(
            session,
            media,
            base_url="https://cdn.example.com/app/hls/variants/1080p.m3u8",
            proxy_base_url=base,
        )
        self.assertEqual(rewritten_media, rewritten_media_again)


class TestLiveProxyIntegration(unittest.TestCase):
    server: ThreadingHTTPServer
    upstream_base: str
    upstream_state: _MockUpstreamState
    app: FastAPI
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.upstream_state = _MockUpstreamState()
        handler = _make_handler(cls.upstream_state)
        cls.server, cls.upstream_base = start_loopback_server(handler)

        cls.app = FastAPI()
        cls.app.include_router(router)
        cls.client = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        proxy_manager.clear_sessions()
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
            proxy_url = proxy_manager.register_stream(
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
        proxy_url = proxy_manager.register_stream(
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
            proxy_url = proxy_manager.register_stream(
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



class TestProxyManagerRouting(unittest.TestCase):
    def test_proxy_manager_clients_disable_trust_env_and_cache_proxy_client(self) -> None:
        async def _run() -> None:
            mgr = ProxyManager()
            pub_client = mgr._get_pooled_client("https://cdn.example.com/a.ts")
            self.assertFalse(pub_client._trust_env)

            built_client = mgr._build_client("https://cdn.example.com/a.m3u8")
            self.assertFalse(built_client._trust_env)
            await built_client.aclose()

            session, _ = mgr.register_stream_session("https://cdn-a.example.com/live.m3u8", format="hls")

            async def fake_route(url: str, *, headers=None, prefer_direct=True):
                if "cdn-b.example.com" in url:
                    return RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="direct_failed_fallback_proxy",
                    )
                return RouteDecision(
                    use_proxy=False,
                    proxy_url=None,
                    route="direct",
                    reason="direct_preferred_fast",
                )

            with patch("backend.proxy.manager.select_http_route", side_effect=fake_route) as m_sel:
                p_manifest = await mgr._resolve_session_proxy(session, "https://cdn-a.example.com/live.m3u8")
                p_segment = await mgr._resolve_session_proxy(session, "https://cdn-b.example.com/seg0.ts")
                self.assertIsNone(p_manifest)
                self.assertEqual(p_segment, "http://127.0.0.1:7890")
                self.assertEqual(m_sel.await_count, 2)

            proxy_client_1 = mgr._get_pooled_client("https://cdn-b.example.com/seg1.ts", proxy_url=p_segment)
            proxy_client_2 = mgr._get_pooled_client("https://cdn-b.example.com/seg2.ts", proxy_url=p_segment)
            self.assertIs(proxy_client_1, proxy_client_2)
            self.assertFalse(proxy_client_1._trust_env)

            await mgr.aclose()
            self.assertEqual(len(mgr._proxy_clients), 0)

        asyncio.run(_run())

    def test_inspect_hls_route_failover_and_manifest_text(self) -> None:
        async def _run() -> None:
            import httpx

            mgr = ProxyManager()
            routes = iter(
                [
                    RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="direct_cached"),
                    RouteDecision(
                        use_proxy=True,
                        proxy_url="http://127.0.0.1:7890",
                        route="proxy",
                        reason="proxy_fallback",
                    ),
                ]
            )
            calls: list[str | None] = []

            async def fake_fetch_text(
                url: str,
                headers: dict[str, str],
                *,
                timeout: float | None = None,
                proxy_url: str | None = None,
            ) -> tuple[str, str, int]:
                calls.append(proxy_url)
                if proxy_url is None:
                    req = httpx.Request("GET", url)
                    resp = httpx.Response(403, request=req)
                    raise httpx.HTTPStatusError("403 Forbidden", request=req, response=resp)
                if url.endswith("master.m3u8"):
                    return MASTER_M3U8, url, 200
                return VARIANT_M3U8, url, 200

            with (
                patch("backend.proxy.handlers.m3u8.select_http_route", side_effect=lambda *a, **kw: next(routes)),
                patch("backend.proxy.handlers.m3u8.invalidate_http_route", return_value=1) as m_inv,
                patch.object(mgr, "fetch_text", side_effect=fake_fetch_text),
            ):
                info = await mgr.inspect_hls("https://cdn.example.com/hls/master.m3u8")

            m_inv.assert_called_once()
            self.assertEqual(calls[0], None)
            self.assertEqual(calls[1], "http://127.0.0.1:7890")
            self.assertTrue(info["is_master"])
            self.assertTrue(info["has_separate_audio"])
            self.assertIn("#EXT-X-MEDIA:TYPE=AUDIO", info["manifest_text"])

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
