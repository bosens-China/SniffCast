"""Magnet URI parsing, file selection and subtitle matching."""

from __future__ import annotations

import unittest
from urllib.parse import quote

from backend.magnet.metadata.subtitles import detect_subtitle_language
from backend.magnet.metadata.uri import (
    CURATED_TRACKERS,
    MIN_VIDEO_SIZE_BYTES,
    augment_magnet_trackers,
    episode_sort_key,
    extract_display_name,
    extract_info_hash,
    filter_and_match_files,
)
from tests.magnet.samples import SAMPLE_B32_HASH, SAMPLE_HEX_HASH, SAMPLE_MAGNET


class TestMagnetHelpers(unittest.TestCase):
    def test_extract_info_hash_hex_and_base32(self) -> None:
        self.assertEqual(extract_info_hash(SAMPLE_MAGNET), SAMPLE_HEX_HASH)
        upper_hex = f"magnet:?xt=urn:btih:{SAMPLE_HEX_HASH.upper()}"
        self.assertEqual(extract_info_hash(upper_hex), SAMPLE_HEX_HASH)

        b32_magnet = f"magnet:?xt=urn:btih:{SAMPLE_B32_HASH}&dn=Base32Movie"
        self.assertEqual(extract_info_hash(b32_magnet), SAMPLE_HEX_HASH)
        self.assertEqual(extract_display_name(b32_magnet), "Base32Movie")
        with self.assertRaises(ValueError):
            extract_info_hash("https://example.com/video.mp4")
        with self.assertRaises(ValueError):
            extract_info_hash("magnet:?xt=urn:btih:short")

    def test_augment_magnet_trackers_deduplicates(self) -> None:
        first_tracker = CURATED_TRACKERS[0]
        magnet_with_one = (
            f"magnet:?xt=urn:btih:{SAMPLE_HEX_HASH}&dn=Demo"
            f"&tr={first_tracker}"
        )
        augmented = augment_magnet_trackers(magnet_with_one)
        self.assertTrue(augmented.startswith(magnet_with_one))
        # First tracker (udp://...) should NOT be re-appended
        self.assertNotIn(f"tr={quote(first_tracker, safe='')}", augmented)
        # Other curated trackers should be appended
        self.assertIn("open.stealth.si", augmented)
        self.assertIn("tracker.torrent.eu.org", augmented)
        with self.assertRaises(ValueError):
            augment_magnet_trackers("http://example.com/file.torrent")

    def test_natural_episode_sorting(self) -> None:
        names = [
            "Show.S01E10.1080p.mkv",
            "Show.S01E02.1080p.mkv",
            "Show.S02E01.1080p.mkv",
            "Show.S01E01.1080p.mkv",
            "Show.S01E09.1080p.mkv",
        ]
        sorted_names = sorted(names, key=episode_sort_key)
        self.assertEqual(
            sorted_names,
            [
                "Show.S01E01.1080p.mkv",
                "Show.S01E02.1080p.mkv",
                "Show.S01E09.1080p.mkv",
                "Show.S01E10.1080p.mkv",
                "Show.S02E01.1080p.mkv",
            ],
        )

        ep_names = ["Anime EP10.mkv", "Anime EP02.mkv", "Anime EP1.mkv"]
        self.assertEqual(
            sorted(ep_names, key=episode_sort_key),
            ["Anime EP1.mkv", "Anime EP02.mkv", "Anime EP10.mkv"],
        )

        cn_names = ["纪录片 第10集.mp4", "纪录片 第2集.mp4", "纪录片 第1集.mp4"]
        self.assertEqual(
            sorted(cn_names, key=episode_sort_key),
            ["纪录片 第1集.mp4", "纪录片 第2集.mp4", "纪录片 第10集.mp4"],
        )

        num_names = ["Movie.Part.10.mkv", "Movie.Part.2.mkv", "Movie.Part.1.mkv"]
        self.assertEqual(
            sorted(num_names, key=episode_sort_key),
            ["Movie.Part.1.mkv", "Movie.Part.2.mkv", "Movie.Part.10.mkv"],
        )

    def test_junk_filter_and_companion_subtitle_matching(self) -> None:
        gb = 1024 * 1024 * 1024
        mb = 1024 * 1024
        file_stats = [
            {"id": 1, "path": "Show/README.txt", "length": 2048},
            {"id": 2, "path": "Show/Sample.S01E01.mkv", "length": 25 * mb},  # < 50MB junk
            {"id": 3, "path": "Show/Show.S01E10.1080p.x265.mkv", "length": 2 * gb},
            {"id": 4, "path": "Show/Show.S01E02.1080p.x265.mkv", "length": 2 * gb},
            {"id": 5, "path": "Show/Show.S01E01.1080p.x265.mkv", "length": 2 * gb},
            {"id": 6, "path": "Show/Show.S01E01.1080p.x265.en.srt", "length": 80_000},
            {"id": 7, "path": "Show/Show.S01E01.1080p.x265.chs.srt", "length": 92_000},
            {"id": 8, "path": "Show/Subs/Show.S01E02.zh.ass", "length": 110_000},
            {"id": 9, "path": "Show/Show.S01E10.1080p.x265.vtt", "length": 75_000},
            {"id": 10, "path": "Show/poster.jpg", "length": 500_000},
        ]

        files = filter_and_match_files(file_stats, min_video_bytes=MIN_VIDEO_SIZE_BYTES)
        # Only 3 main videos >= 50MB, sorted E01 -> E02 -> E10
        self.assertEqual([f["index"] for f in files], [5, 4, 3])
        self.assertEqual([f["name"] for f in files], [
            "Show.S01E01.1080p.x265.mkv",
            "Show.S01E02.1080p.x265.mkv",
            "Show.S01E10.1080p.x265.mkv",
        ])

        # E01 matches both chs.srt and en.srt, with Chinese prioritized first
        ep1_subs = files[0]["subtitles"]
        self.assertEqual([s["id"] for s in ep1_subs], ["ext:7", "ext:6"])
        self.assertEqual(ep1_subs[0]["lang"], "zh-CN")
        self.assertEqual(ep1_subs[0]["kind"], "external")
        self.assertEqual(ep1_subs[1]["lang"], "en")

        # E02 matches Subs/Show.S01E02.zh.ass via episode code + Subs dir
        ep2_subs = files[1]["subtitles"]
        self.assertEqual(len(ep2_subs), 1)
        self.assertEqual(ep2_subs[0]["id"], "ext:8")
        self.assertEqual(ep2_subs[0]["lang"], "zh")

        # E10 matches exact stem .vtt
        ep10_subs = files[2]["subtitles"]
        self.assertEqual(len(ep10_subs), 1)
        self.assertEqual(ep10_subs[0]["id"], "ext:9")

    def test_single_movie_subs_folder_matching(self) -> None:
        file_stats = [
            {"id": 1, "path": "Dune.2024/Dune.2024.2160p.HDR.mkv", "length": 15 * 1024**3},
            {"id": 2, "path": "Dune.2024/Subs/2_Chinese.srt", "length": 95_000},
            {"id": 3, "path": "Dune.2024/Subs/3_English.srt", "length": 88_000},
        ]
        files = filter_and_match_files(file_stats)
        self.assertEqual(len(files), 1)
        subs = files[0]["subtitles"]
        self.assertEqual([s["id"] for s in subs], ["ext:2", "ext:3"])
        self.assertEqual(detect_subtitle_language("2_Chinese.srt"), "zh")


if __name__ == "__main__":
    unittest.main()
