"""Playlist duration, stream registration and HLS rewriting."""

from __future__ import annotations

import re
import time
import unittest

from backend.proxy.manager import ProxyManager
from backend.proxy.models import calculate_m3u8_duration, normalize_upstream_headers
from tests.proxy.hls.upstream import (
    MASTER_M3U8,
    REQUIRED_COOKIE,
    REQUIRED_ORIGIN,
    REQUIRED_REFERER,
    REQUIRED_UA,
)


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


if __name__ == "__main__":
    unittest.main()
