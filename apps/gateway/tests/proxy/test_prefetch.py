"""Unit and integration tests for ProxyManager HLS sliding-window prefetcher."""

from __future__ import annotations

import http.server
import threading
import time
import unittest
from typing import Any
from unittest.mock import patch
from urllib.parse import urlparse

from backend.core.config import config_manager
from backend.core.http import HLS_MIME_TYPE
from backend.proxy.manager import ProxyManager
from backend.proxy.models import CACHED_SEGMENT_TTL_SEC, MAX_CACHED_SEGMENTS, CachedSegment
from tests.helpers import start_loopback_server
from tests.proxy.client import proxy_test_client


class _FlakyHlsUpstreamState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.hits: dict[str, int] = {}
        self.fail_first: set[str] = {"/hls/seg1.ts", "/hls/seg4.ts"}


def _make_flaky_hls_handler(state: _FlakyHlsUpstreamState, segments: dict[str, bytes], playlist: str):
    class FlakyHlsHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            with state.lock:
                count = state.hits.get(path, 0) + 1
                state.hits[path] = count
                should_fail = path in state.fail_first and count == 1

            if should_fail:
                body = b"Bad Gateway"
                self.send_response(502)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/hls/index.m3u8":
                raw = playlist.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", HLS_MIME_TYPE)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path in segments:
                time.sleep(0.03)
                raw = segments[path]
                self.send_response(200)
                self.send_header("Content-Type", "video/MP2T")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return FlakyHlsHandler


class TestProxyHlsPrefetchAndRetry(unittest.TestCase):
    def test_sliding_window_prefetch_cache_hits_and_502_retry(self) -> None:
        segments = {
            f"/hls/seg{i}.ts": (b"G\x40\x00\x10" + f"SEGMENT_DATA_{i}_".encode() * 64)
            for i in range(6)
        }
        lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:4"]
        for i in range(6):
            lines.extend(["#EXTINF:4.0,", f"seg{i}.ts"])
        lines.append("#EXT-X-ENDLIST")
        playlist = "\n".join(lines) + "\n"

        state = _FlakyHlsUpstreamState()
        server, upstream_base = start_loopback_server(_make_flaky_hls_handler(state, segments, playlist))
        mgr = ProxyManager(prefetch_ahead=3, prefetch_local=True, allow_local_urls=True)

        try:
            with (
                patch.object(config_manager.config, "lan_ip", "192.168.31.240"),
                proxy_test_client(mgr) as client,
            ):
                proxy_url = mgr.register_stream(
                    f"{upstream_base}/hls/index.m3u8",
                    format="hls",
                )
                m3u8_resp = client.get(urlparse(proxy_url).path)
                self.assertEqual(m3u8_resp.status_code, 200)

                seg_urls = [
                    ln.strip()
                    for ln in m3u8_resp.text.splitlines()
                    if ln.strip() and not ln.strip().startswith("#")
                ]
                self.assertEqual(len(seg_urls), 6)

                time.sleep(0.18)

                r0 = client.get(urlparse(seg_urls[0]).path)
                self.assertEqual(r0.status_code, 200)
                self.assertEqual(r0.content, segments["/hls/seg0.ts"])

                r1_range = client.get(
                    urlparse(seg_urls[1]).path,
                    headers={"Range": "bytes=0-31"},
                )
                self.assertEqual(r1_range.status_code, 206)
                self.assertEqual(r1_range.content, segments["/hls/seg1.ts"][:32])

                r1 = client.get(urlparse(seg_urls[1]).path)
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.content, segments["/hls/seg1.ts"])
                time.sleep(0.22)

                for i in (2, 3, 4):
                    ri = client.get(urlparse(seg_urls[i]).path)
                    self.assertEqual(ri.status_code, 200)
                    self.assertEqual(ri.content, segments[f"/hls/seg{i}.ts"])

                self.assertEqual(state.hits.get("/hls/seg0.ts"), 1)
                self.assertEqual(state.hits.get("/hls/seg1.ts"), 2)
                self.assertEqual(state.hits.get("/hls/seg4.ts"), 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_session_segment_cache_lru_eviction(self) -> None:
        mgr = ProxyManager()
        session, _ = mgr.register_stream_session("https://cdn.example.com/live.m3u8", format="hls")
        for i in range(MAX_CACHED_SEGMENTS + 3):
            session.put_cached_segment(
                f"sub_{i}",
                CachedSegment(data=f"payload_{i}".encode(), content_type="video/MP2T"),
            )
        self.assertEqual(len(session.segment_cache), MAX_CACHED_SEGMENTS)
        self.assertIsNone(session.get_cached_segment("sub_0"))
        self.assertIsNotNone(session.get_cached_segment(f"sub_{MAX_CACHED_SEGMENTS + 2}"))
        session.clear_prefetch_state()
        self.assertEqual(len(session.segment_cache), 0)
        self.assertEqual(session.segment_cache_bytes, 0)

    def test_rewrite_m3u8_includes_aes_key_in_lead_prefetch(self) -> None:
        mgr = ProxyManager()
        session, _ = mgr.register_stream_session(
            "https://v.gsuus.com/play/av28vDXa/index.m3u8",
            format="hls",
        )
        playlist = "\n".join(
            [
                "#EXTM3U",
                "#EXT-X-VERSION:3",
                "#EXT-X-TARGETDURATION:2",
                '#EXT-X-KEY:METHOD=AES-128,URI="enc.key"',
                "#EXTINF:2.0,",
                "https://gs.gszyi.com:999/hls/plist0.ts",
                "#EXTINF:2.0,",
                "https://gs.gszyi.com:999/hls/plist1.ts",
                "#EXT-X-ENDLIST",
            ]
        )
        mgr.rewrite_m3u8(
            session,
            playlist,
            base_url="https://v.gsuus.com/play/av28vDXa/index.m3u8",
            proxy_base_url="http://192.168.31.240:8000",
        )
        lead_ids = session.playlist_lead_segments["https://v.gsuus.com/play/av28vDXa/index.m3u8"]
        lead_urls = [session.get_sub(sid).url for sid in lead_ids if session.get_sub(sid) is not None]
        self.assertEqual(lead_urls[0], "https://v.gsuus.com/play/av28vDXa/enc.key")
        self.assertIn("https://gs.gszyi.com:999/hls/plist0.ts", lead_urls)
        self.assertIn("https://gs.gszyi.com:999/hls/plist1.ts", lead_urls)

    def test_prune_sessions_clears_stale_prefetch_cache_on_surviving_sessions(self) -> None:
        mgr = ProxyManager(ttl_seconds=3600.0)
        session, _ = mgr.register_stream_session("https://cdn.example.com/ep1.m3u8", format="hls")
        session.put_cached_segment(
            "seg0",
            CachedSegment(data=b"x" * 1024, content_type="video/MP2T"),
        )
        self.assertEqual(session.segment_cache_bytes, 1024)

        # Within CACHED_SEGMENT_TTL_SEC -> prefetch cache retained
        evicted_early = mgr.prune_sessions(now=session.last_accessed + CACHED_SEGMENT_TTL_SEC - 1.0)
        self.assertEqual(evicted_early, 0)
        self.assertEqual(session.segment_cache_bytes, 1024)
        self.assertIn("seg0", session.segment_cache)

        # Past CACHED_SEGMENT_TTL_SEC (still within session TTL) -> session survives, prefetch cache freed
        evicted_stale = mgr.prune_sessions(now=session.last_accessed + CACHED_SEGMENT_TTL_SEC + 1.0)
        self.assertEqual(evicted_stale, 0)
        self.assertIn(session.stream_id, mgr._sessions)
        self.assertEqual(len(session.segment_cache), 0)
        self.assertEqual(session.segment_cache_bytes, 0)


if __name__ == "__main__":
    unittest.main()
