"""Unit and integration tests for YouTubeChunkRelay."""

from __future__ import annotations

import asyncio
import http.server
import threading
import unittest
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from backend.youtube.engine import YouTubeEngine
from backend.youtube.extract.formats import select_best_streams
from backend.youtube.models import YouTubeStreamSession
from backend.youtube.relay.pool import (
    build_chunk_plan,
    extract_url_clen,
    is_youtube_cdn_url,
    with_youtube_query_range,
)
from backend.youtube.relay.server import YouTubeChunkRelay
from tests.helpers import start_loopback_server


class _LoadBalancedUpstreamState:
    """Simulates googlevideo.com behind a multi-node load-balanced VPN where 2/3 sockets get 403."""

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.lock = threading.Lock()
        self.conn_counter = 0
        self.total_requests = 0
        self.forbidden_responses = 0
        self.ok_responses = 0
        self.seen_user_agents: list[str] = []


def _make_yt_mock_handler(state: _LoadBalancedUpstreamState):
    class YtMockHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        _conn_allowed: bool | None = None

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            if self._conn_allowed is None:
                with state.lock:
                    state.conn_counter += 1
                    self._conn_allowed = (state.conn_counter % 3) == 0

            with state.lock:
                state.total_requests += 1
                ua = self.headers.get("User-Agent") or ""
                if ua:
                    state.seen_user_agents.append(ua)

            if not self._conn_allowed:
                with state.lock:
                    state.forbidden_responses += 1
                body = b"403 Forbidden (mismatched VPN egress IP)"
                self.send_response(403)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                self.wfile.write(body)
                return

            parsed = urlsplit(self.path)
            qs = parse_qs(parsed.query)
            total = len(state.payload)

            if "range" in qs:
                start_s, end_s = qs["range"][0].split("-", 1)
                start = int(start_s)
                end = min(int(end_s), total - 1)
                chunk = state.payload[start : end + 1]
                with state.lock:
                    state.ok_responses += 1
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                self.wfile.write(chunk)
                return

            range_hdr = self.headers.get("Range") or ""
            if range_hdr.startswith("bytes="):
                start_s, end_s = range_hdr[6:].split("-", 1)
                start = int(start_s) if start_s else 0
                end = min(int(end_s), total - 1) if end_s else total - 1
                chunk = state.payload[start : end + 1]
                with state.lock:
                    state.ok_responses += 1
                self.send_response(206)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                self.wfile.write(chunk)
                return

            with state.lock:
                state.ok_responses += 1
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(total))
            self.end_headers()
            self.wfile.write(state.payload)

    return YtMockHandler


class TestYouTubeChunkRelay(unittest.TestCase):
    def test_url_helpers_preserve_signed_query_params(self) -> None:
        signed = (
            "https://rr5---sn-ipoxu-un5y.googlevideo.com/videoplayback"
            "?expire=1797171573&aitags=133%2C134%2C137&clen=1076918168&sig=ABC%3D%3D"
        )
        self.assertTrue(is_youtube_cdn_url(signed))
        self.assertFalse(is_youtube_cdn_url("https://manifest.googlevideo.com/api/manifest/hls_playlist/x.m3u8"))
        self.assertFalse(is_youtube_cdn_url("https://cdn.example.com/video.mp4"))
        self.assertEqual(extract_url_clen(signed), 1076918168)

        with_r = with_youtube_query_range(signed, 0, 262143)
        self.assertIn("aitags=133%2C134%2C137", with_r)
        self.assertIn("sig=ABC%3D%3D", with_r)
        self.assertTrue(with_r.endswith("&range=0-262143"))

        replaced = with_youtube_query_range(with_r, 262144, 786431)
        self.assertEqual(replaced.count("range="), 1)
        self.assertTrue(replaced.endswith("&range=262144-786431"))

        plan = build_chunk_plan(0, 4 * 1024 * 1024 - 1, 2 * 1024 * 1024)
        self.assertEqual(plan[0], (0, 512 * 1024 - 1))
        self.assertEqual(plan[1], (512 * 1024, 1536 * 1024 - 1))
        self.assertEqual(plan[2], (1536 * 1024, 3584 * 1024 - 1))
        self.assertEqual(plan[3], (3584 * 1024, 4 * 1024 * 1024 - 1))

    def test_select_best_streams_captures_format_headers_and_clen(self) -> None:
        info = {
            "formats": [
                {
                    "format_id": "137",
                    "url": "https://rr5---sn-ipoxu.googlevideo.com/videoplayback?itag=137&clen=98765432",
                    "height": 1080,
                    "width": 1920,
                    "vcodec": "avc1.640028",
                    "acodec": "none",
                    "protocol": "https",
                    "http_headers": {"User-Agent": "YouTubeVisionOS/1.0"},
                },
                {
                    "format_id": "140",
                    "url": "https://rr2---sn-ipoxu.googlevideo.com/videoplayback?itag=140",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    "protocol": "https",
                    "filesize": 1234567,
                    "http_headers": {"User-Agent": "YouTubeVisionOS/1.0"},
                },
            ]
        }
        selected = select_best_streams(info, quality="1080p")
        self.assertEqual(selected.video_filesize, 98765432)
        self.assertEqual(selected.audio_filesize, 1234567)
        self.assertEqual(selected.video_headers.get("User-Agent"), "YouTubeVisionOS/1.0")
        self.assertEqual(selected.audio_headers.get("User-Agent"), "YouTubeVisionOS/1.0")

    def test_relay_prunes_403_sockets_pins_working_sockets_and_serves_ranges(self) -> None:
        payload = bytes(((i * 31 + 7) % 256) for i in range(1500 * 1024))  # ~1.5 MiB
        state = _LoadBalancedUpstreamState(payload)
        server, base = start_loopback_server(_make_yt_mock_handler(state))
        port = server.server_address[1]
        _ = base

        async def _run() -> None:
            relay = YouTubeChunkRelay()
            try:
                upstream_url = f"http://127.0.0.1:{port}/videoplayback?itag=137&clen={len(payload)}"
                relay_url = await relay.register_stream(
                    session_id="sess_lb_test",
                    url=upstream_url,
                    headers={"User-Agent": "CustomYTClient/2.0"},
                    use_query_range=True,
                    chunk_size=256 * 1024,
                    concurrency=3,
                    max_retries=8,
                )
                self.assertTrue(relay_url.startswith(f"http://127.0.0.1:{relay.port}/stream/"))

                async with httpx.AsyncClient(trust_env=False, timeout=10.0) as client:
                    head_r = await client.head(relay_url)
                    self.assertEqual(head_r.status_code, 200)
                    self.assertEqual(int(head_r.headers["content-length"]), len(payload))
                    self.assertEqual(head_r.headers["accept-ranges"], "bytes")

                    full_r = await client.get(relay_url)
                    self.assertEqual(full_r.status_code, 200)
                    self.assertEqual(full_r.content, payload)

                    seek_r = await client.get(relay_url, headers={"Range": "bytes=300000-900123"})
                    self.assertEqual(seek_r.status_code, 206)
                    self.assertEqual(
                        seek_r.headers["content-range"],
                        f"bytes 300000-900123/{len(payload)}",
                    )
                    self.assertEqual(seek_r.content, payload[300000:900124])

                    oob_r = await client.get(
                        relay_url,
                        headers={"Range": f"bytes={len(payload) + 10}-{len(payload) + 99}"},
                    )
                    self.assertEqual(oob_r.status_code, 416)

                self.assertGreater(state.forbidden_responses, 0)
                self.assertGreater(state.ok_responses, 5)
                self.assertTrue(all(ua == "CustomYTClient/2.0" for ua in state.seen_user_agents))

                await relay.clear_session("sess_lb_test")
                async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
                    gone_r = await client.get(relay_url)
                    self.assertEqual(gone_r.status_code, 404)
            finally:
                await relay.stop()

        try:
            asyncio.run(_run())
        finally:
            server.shutdown()
            server.server_close()

    def test_engine_resolves_googlevideo_inputs_to_loopback_without_proxy_arg(self) -> None:
        async def _run() -> None:
            engine = YouTubeEngine()
            try:
                session = YouTubeStreamSession(
                    session_id="yt_relay_sess",
                    source_url="https://www.youtube.com/watch?v=WNsuEi316Tg",
                    video_id="WNsuEi316Tg",
                    title="Test",
                    quality="1080p",
                    duration=120.0,
                    video_url="https://rr5---sn-ipoxu.googlevideo.com/videoplayback?itag=137&clen=5000000",
                    audio_url="https://rr2---sn-ipoxu.googlevideo.com/videoplayback?itag=140&clen=500000",
                    is_adaptive=True,
                    video_codec="avc1.640028",
                    audio_codec="mp4a.40.2",
                    resolution="1920x1080",
                    mode="hls",
                    route="proxy",
                    proxy_url="http://127.0.0.1:12450",
                    hls_segment_count=30,
                    video_headers={"User-Agent": "TestYT/1.0"},
                    audio_headers={"User-Agent": "TestYT/1.0"},
                )
                v_in, a_in, ff_proxy = await engine._resolve_ffmpeg_inputs(session)
                self.assertTrue(v_in.startswith(f"http://127.0.0.1:{engine._relay.port}/stream/"))
                assert a_in is not None
                self.assertTrue(a_in.startswith(f"http://127.0.0.1:{engine._relay.port}/stream/"))
                self.assertIsNone(ff_proxy)

                v_in2, a_in2, _ = await engine._resolve_ffmpeg_inputs(session)
                self.assertEqual(v_in, v_in2)
                self.assertEqual(a_in, a_in2)
            finally:
                await engine.stop()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
