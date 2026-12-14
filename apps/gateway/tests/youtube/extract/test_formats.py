"""YouTube video IDs, stream selection and quality tiers."""

from __future__ import annotations

import unittest

from backend.youtube.extract.formats import (
    extract_youtube_video_id,
    select_best_streams,
)
from tests.youtube.extract.samples import _sample_yt_info


class TestQualitySelector(unittest.TestCase):
    def test_quality_tier_selection_and_caps(self) -> None:
        info = _sample_yt_info()
        info["formats"].extend(
            [
                {
                    "format_id": "571",
                    "url": "https://cdn.example/4320_av1.mp4",
                    "height": 4320,
                    "width": 7680,
                    "fps": 60,
                    "vcodec": "av01.0.16M.10",
                    "acodec": "none",
                    "protocol": "https",
                    "tbr": 50000,
                },
                {
                    "format_id": "298",
                    "url": "https://cdn.example/720_h264.mp4",
                    "height": 720,
                    "width": 1280,
                    "fps": 60,
                    "vcodec": "avc1.4d4020",
                    "acodec": "none",
                    "protocol": "https",
                    "tbr": 2200,
                },
            ]
        )

        sel_4k = select_best_streams(info, "4k")
        self.assertTrue(sel_4k.is_adaptive)
        self.assertEqual((sel_4k.video_format_id, sel_4k.height, sel_4k.audio_format_id), ("315", 2160, "140"))
        self.assertEqual((sel_4k.container, sel_4k.mime_type), ("matroska", "video/x-matroska"))

        self.assertEqual(select_best_streams(info, "best").height, 4320)
        self.assertEqual(select_best_streams(info, "1440p").video_format_id, "308")
        sel_1080 = select_best_streams(info, "1080p")
        self.assertEqual(sel_1080.video_format_id, "299")
        self.assertTrue(sel_1080.video_codec.startswith("avc1"))
        self.assertEqual(select_best_streams(info, "720p").video_format_id, "298")

        with self.assertRaises(ValueError):
            select_best_streams(info, "480p")

    def test_progressive_and_fmp4_selection(self) -> None:
        sel_fmp4 = select_best_streams(_sample_yt_info(), "1080p", prefer_fmp4=True)
        self.assertEqual((sel_fmp4.container, sel_fmp4.mime_type), ("mp4", "video/mp4"))
        sel_4k = select_best_streams(_sample_yt_info(), "4k", prefer_fmp4=True)
        self.assertEqual((sel_4k.container, sel_4k.mime_type), ("matroska", "video/x-matroska"))

        prog_info = {
            "id": "prog1234567",
            "formats": [
                {
                    "format_id": "22",
                    "url": "https://cdn.example/720_prog.mp4",
                    "height": 720,
                    "width": 1280,
                    "fps": 30,
                    "vcodec": "avc1.64001F",
                    "acodec": "mp4a.40.2",
                    "protocol": "https",
                    "tbr": 2200,
                }
            ],
        }
        prog = select_best_streams(prog_info, "4k")
        self.assertFalse(prog.is_adaptive)
        self.assertIsNone(prog.audio_url)
        self.assertEqual(prog.height, 720)

    def test_extract_video_id_variants(self) -> None:
        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/watch?v=LXb3EKWsInQ&t=12s"), "LXb3EKWsInQ")
        self.assertEqual(extract_youtube_video_id("https://youtu.be/LXb3EKWsInQ"), "LXb3EKWsInQ")
        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/shorts/LXb3EKWsInQ"), "LXb3EKWsInQ")
        self.assertEqual(extract_youtube_video_id("https://m.youtube.com/live/LXb3EKWsInQ?feature=share"), "LXb3EKWsInQ")
        self.assertIsNone(extract_youtube_video_id("https://example.com/video.mp4"))


if __name__ == "__main__":
    unittest.main()
