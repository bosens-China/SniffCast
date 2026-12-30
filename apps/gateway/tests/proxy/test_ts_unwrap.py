"""Unit and integration tests for unwrapping image-disguised MPEG-TS HLS segments."""

from __future__ import annotations

import http.server
import time
import unittest
from typing import Any
from unittest.mock import patch
from urllib.parse import urlparse

from backend.core.http import HLS_MIME_TYPE
from backend.proxy.handlers.ts_unwrap import (
    TS_MIME_TYPE,
    TS_PACKET_SIZE,
    find_disguised_ts_offset,
    rewrite_content_range,
    rewrite_inline_zero_range,
    shift_range_header,
    unwrap_disguised_ts_bytes,
)
from backend.proxy.manager import ProxyManager
from backend.core.config import config_manager
from tests.helpers import start_loopback_server
from tests.proxy.client import proxy_test_client

_FAKE_PNG_PREFIX = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    + b"\x00\x00\x00\x10IDATx\x9cb\xfa\xff\xff? \x00\x00\xff\xff\x06\x06\x03\x00\xb7f\x11!"
    + b"\x00\x00\x00\x00IEND\xaeB`\x82"
    + b"\x00\x00\x00\x00"
)


def _build_ts_payload(num_packets: int = 40, seed: int = 0) -> bytes:
    out = bytearray()
    for i in range(num_packets):
        out.append(0x47)
        out.append((i + seed) % 251)
        out.extend(bytes([(j + i + seed) % 251 for j in range(TS_PACKET_SIZE - 2)]))
    return bytes(out)


def _make_disguised_upstream(playlist: str, segments: dict[str, bytes]):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _serve_headers(self, status: int, content_type: str, length: int, content_range: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if content_range:
                self.send_header("Content-Range", content_range)
            self.end_headers()

        def do_HEAD(self) -> None:
            path = urlparse(self.path).path
            if path in segments:
                self._serve_headers(200, "image/png", len(segments[path]))
                return
            self._serve_headers(404, "text/plain", 0)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/hls/index.m3u8":
                raw = playlist.encode("utf-8")
                self._serve_headers(200, HLS_MIME_TYPE, len(raw))
                self.wfile.write(raw)
                return
            if path not in segments:
                self._serve_headers(404, "text/plain", 0)
                return

            data = segments[path]
            total = len(data)
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng[6:].split(",")[0].strip()
                start_s, end_s = spec.split("-", 1)
                if start_s == "":
                    suffix = int(end_s)
                    start, end = max(0, total - suffix), total - 1
                else:
                    start = int(start_s)
                    end = int(end_s) if end_s else total - 1
                if start >= total or end < start:
                    self._serve_headers(416, "image/png", 0, f"bytes */{total}")
                    return
                end = min(end, total - 1)
                chunk = data[start : end + 1]
                self._serve_headers(206, "image/png", len(chunk), f"bytes {start}-{end}/{total}")
                self.wfile.write(chunk)
                return

            self._serve_headers(200, "image/png", total)
            self.wfile.write(data)

    return Handler


class TestTsUnwrapHelpers(unittest.TestCase):
    def test_detect_and_unwrap_fake_image_headers(self) -> None:
        ts = _build_ts_payload(20)
        for prefix in (
            _FAKE_PNG_PREFIX,
            b"GIF89a\x01\x00\x01\x00",
            b"\xff\xd8\xff\xe0\x00\x10JFIF",
            b"RIFF\x10\x00\x00\x00WEBPVP8 ",
        ):
            wrapped = prefix + ts
            self.assertEqual(find_disguised_ts_offset(wrapped, "image/png"), len(prefix))
            clean, ct, off = unwrap_disguised_ts_bytes(wrapped, "image/png")
            self.assertEqual(off, len(prefix))
            self.assertEqual(ct, TS_MIME_TYPE)
            self.assertEqual(clean, ts)

        # Normal raw TS, real PNG image, and short AES-128 key remain untouched
        self.assertEqual(find_disguised_ts_offset(ts, "video/MP2T"), 0)
        real_png = _FAKE_PNG_PREFIX + bytes([i % 250 for i in range(1024)])
        self.assertEqual(find_disguised_ts_offset(real_png, "image/png"), 0)
        self.assertEqual(find_disguised_ts_offset(b"\x01" * 16, "application/octet-stream"), 0)

    def test_range_translation_helpers(self) -> None:
        self.assertEqual(shift_range_header("bytes=0-100", 73), "bytes=73-173")
        self.assertEqual(shift_range_header("bytes=200-", 73), "bytes=273-")
        self.assertEqual(shift_range_header("bytes=-500", 73), "bytes=-500")
        self.assertIsNone(shift_range_header("bytes=0-10,20-30", 73))

        self.assertEqual(rewrite_content_range("bytes 73-173/1073", 73), ("bytes 0-100/1000", 101))
        self.assertEqual(rewrite_content_range("bytes */1073", 73), ("bytes */1000", None))
        self.assertEqual(rewrite_inline_zero_range("bytes 0-1072/1073", 73), ("bytes 0-999/1000", 1000))


class TestProxyDisguisedTsStreaming(unittest.TestCase):
    def test_uncached_head_get_and_all_range_modes_strip_png_prefix(self) -> None:
        ts0 = _build_ts_payload(40, seed=1)
        ts1 = _build_ts_payload(40, seed=2)
        prefix = _FAKE_PNG_PREFIX
        segments = {
            "/hls/seg0": prefix + ts0,
            "/hls/seg1": prefix + ts1,
        }
        playlist = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:6\n#EXTINF:6.0,\nseg0\n#EXTINF:6.0,\nseg1\n#EXT-X-ENDLIST\n"
        server, upstream_base = start_loopback_server(_make_disguised_upstream(playlist, segments))
        mgr = ProxyManager(prefetch_ahead=0, allow_local_urls=True)
        try:
            with (
                patch.object(config_manager.config, "lan_ip", "192.168.31.240"),
                proxy_test_client(mgr) as client,
            ):
                proxy_url = mgr.register_stream(f"{upstream_base}/hls/index.m3u8", format="hls")
                m3u8 = client.get(urlparse(proxy_url).path)
                self.assertEqual(m3u8.status_code, 200)
                sub_urls = [ln.strip() for ln in m3u8.text.splitlines() if ln.strip() and not ln.startswith("#")]
                p0, p1 = urlparse(sub_urls[0]).path, urlparse(sub_urls[1]).path

                # HEAD strips fake PNG length and reports video/MP2T
                h0 = client.head(p0)
                self.assertEqual(h0.status_code, 200)
                self.assertEqual(h0.headers["content-type"], TS_MIME_TYPE)
                self.assertEqual(int(h0.headers["content-length"]), len(ts0))

                # Open-ended Range (bytes=0-) on fresh segment strips inline
                r_open = client.get(p1, headers={"Range": "bytes=0-"})
                self.assertEqual(r_open.status_code, 206)
                self.assertEqual(r_open.headers["content-type"], TS_MIME_TYPE)
                self.assertEqual(r_open.headers["content-range"], f"bytes 0-{len(ts1) - 1}/{len(ts1)}")
                self.assertEqual(r_open.content, ts1)

                # Small bounded Range, mid-segment Range, suffix Range, and 416
                r_small = client.get(p0, headers={"Range": "bytes=0-100"})
                self.assertEqual(r_small.status_code, 206)
                self.assertEqual(r_small.headers["content-range"], f"bytes 0-100/{len(ts0)}")
                self.assertEqual(r_small.content, ts0[:101])

                r_mid = client.get(p0, headers={"Range": "bytes=200-500"})
                self.assertEqual(r_mid.status_code, 206)
                self.assertEqual(r_mid.headers["content-range"], f"bytes 200-500/{len(ts0)}")
                self.assertEqual(r_mid.content, ts0[200:501])

                r_suf = client.get(p0, headers={"Range": "bytes=-188"})
                self.assertEqual(r_suf.status_code, 206)
                self.assertEqual(r_suf.headers["content-range"], f"bytes {len(ts0) - 188}-{len(ts0) - 1}/{len(ts0)}")
                self.assertEqual(r_suf.content, ts0[-188:])

                r_416 = client.get(p0, headers={"Range": f"bytes={len(ts0) + 10}-"})
                self.assertEqual(r_416.status_code, 416)
                self.assertEqual(r_416.headers["content-range"], f"bytes */{len(ts0)}")

                # Plain GET returns stripped payload with clean Content-Length and MIME
                g0 = client.get(p0)
                self.assertEqual(g0.status_code, 200)
                self.assertEqual(g0.headers["content-type"], TS_MIME_TYPE)
                self.assertEqual(int(g0.headers["content-length"]), len(ts0))
                self.assertEqual(g0.content, ts0)
        finally:
            server.shutdown()
            server.server_close()

    def test_prefetched_disguised_ts_serves_clean_ranges(self) -> None:
        ts0 = _build_ts_payload(30, seed=7)
        prefix = _FAKE_PNG_PREFIX
        segments = {"/hls/seg0": prefix + ts0}
        playlist = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:6\n#EXTINF:6.0,\nseg0\n#EXT-X-ENDLIST\n"
        server, upstream_base = start_loopback_server(_make_disguised_upstream(playlist, segments))
        mgr = ProxyManager(prefetch_ahead=2, prefetch_local=True, allow_local_urls=True)
        try:
            with (
                patch.object(config_manager.config, "lan_ip", "192.168.31.240"),
                proxy_test_client(mgr) as client,
            ):
                proxy_url = mgr.register_stream(f"{upstream_base}/hls/index.m3u8", format="hls")
                m3u8 = client.get(urlparse(proxy_url).path)
                sub_url = next(ln.strip() for ln in m3u8.text.splitlines() if ln.strip() and not ln.startswith("#"))
                time.sleep(0.15)
                resp = client.get(urlparse(sub_url).path, headers={"Range": "bytes=0-187"})
                self.assertEqual(resp.status_code, 206)
                self.assertEqual(resp.headers["content-type"], TS_MIME_TYPE)
                self.assertEqual(resp.headers["content-range"], f"bytes 0-187/{len(ts0)}")
                self.assertEqual(resp.content, ts0[:188])
        finally:
            server.shutdown()
            server.server_close()

    def test_ignores_transient_probe_error_and_strips_200_fallback_on_range(self) -> None:
        ts0 = _build_ts_payload(30, seed=9)
        prefix = _FAKE_PNG_PREFIX
        raw_seg = prefix + ts0
        playlist = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:6\n#EXTINF:6.0,\nseg0\n#EXT-X-ENDLIST\n"
        state = {"mode": "probe_503", "calls": 0}

        class IgnoreRangeHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/hls/index.m3u8":
                    body = playlist.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", HLS_MIME_TYPE)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/hls/seg0":
                    state["calls"] += 1
                    rng = self.headers.get("Range", "")
                    if state["mode"] == "probe_503":
                        if rng.startswith("bytes=0-"):
                            self.send_response(503)
                            self.end_headers()
                            return
                        slice_body = raw_seg[100:501]
                        self.send_response(206)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Range", f"bytes 100-500/{len(raw_seg)}")
                        self.send_header("Content-Length", str(len(slice_body)))
                        self.end_headers()
                        self.wfile.write(slice_body)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(raw_seg)))
                    self.end_headers()
                    self.wfile.write(raw_seg)
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        server, upstream_base = start_loopback_server(IgnoreRangeHandler)
        mgr = ProxyManager(prefetch_ahead=0, prefetch_local=False, allow_local_urls=True)
        try:
            with (
                patch.object(config_manager.config, "lan_ip", "192.168.31.240"),
                proxy_test_client(mgr) as client,
            ):
                proxy_url = mgr.register_stream(f"{upstream_base}/hls/index.m3u8", format="hls")
                m3u8 = client.get(urlparse(proxy_url).path)
                sub_url = next(ln.strip() for ln in m3u8.text.splitlines() if ln.strip() and not ln.startswith("#"))
                sub_path = urlparse(sub_url).path

                # Non-zero Range hits transient 503 during probe: must NOT cache ts_prefix_len = 0
                r_err = client.get(sub_path, headers={"Range": "bytes=100-500"})
                self.assertEqual(r_err.status_code, 206)
                self.assertGreaterEqual(state["calls"], 3)
                session = next(iter(mgr._sessions.values()))
                sub = next(iter(session.sub_resources.values()))
                self.assertIsNone(sub.ts_prefix_len)

                # Switch upstream to ignore Range and return 200 with fake PNG prefix
                state["mode"] = "ignore_range_200"
                r_ok = client.get(sub_path, headers={"Range": "bytes=0-187"})
                self.assertEqual(r_ok.status_code, 200)
                self.assertEqual(r_ok.headers["content-type"], TS_MIME_TYPE)
                self.assertEqual(int(r_ok.headers["content-length"]), len(ts0))
                self.assertEqual(r_ok.content, ts0)
                self.assertEqual(sub.ts_prefix_len, len(prefix))

                # Known disguised TS + upstream still ignores Range -> must STILL strip 200 OK body
                r_again = client.get(sub_path, headers={"Range": "bytes=100-500"})
                self.assertEqual(r_again.status_code, 200)
                self.assertEqual(r_again.headers["content-type"], TS_MIME_TYPE)
                self.assertEqual(int(r_again.headers["content-length"]), len(ts0))
                self.assertEqual(r_again.content, ts0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
