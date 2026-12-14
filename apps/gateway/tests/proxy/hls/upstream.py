"""Loopback upstream with protected HLS playlists, segments and MP4 ranges."""

from __future__ import annotations

import http.server
import threading
from typing import Any
from urllib.parse import urlparse

from backend.core.http import HLS_MIME_TYPE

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
