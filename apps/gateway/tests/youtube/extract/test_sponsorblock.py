"""SponsorBlock segments and network routing for video extraction."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from backend.network.cache import RouteDecision
from backend.youtube.extract.extractor import (
    clear_extract_info_cache,
    extract_video_info,
    fetch_sponsorblock_segments,
)
from backend.youtube.extract.sponsorblock import (
    find_matching_sponsor_segment,
    parse_sponsorblock_segments,
)
from backend.youtube.models import (
    SponsorSegment,
)
from tests.youtube.extract.samples import _sample_yt_info


class TestSponsorBlock(unittest.IsolatedAsyncioTestCase):
    def test_parse_and_sort_segments(self) -> None:
        raw = [
            {"category": "selfpromo", "actionType": "skip", "segment": [120.5, 145.0], "UUID": "u2"},
            {"category": "sponsor", "actionType": "skip", "segment": [15.0, 42.25], "UUID": "u1"},
            {"category": "sponsor", "actionType": "mute", "segment": [50.0, 60.0], "UUID": "u-mute"},
            {"category": "intro", "actionType": "skip", "segment": [10.0, 10.0], "UUID": "u-empty"},
            {"category": "intro", "actionType": "skip", "segment": [-2.0, 5.0], "UUID": "u-neg"},
        ]
        segs = parse_sponsorblock_segments(raw)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0].uuid, "u1")
        self.assertEqual(segs[0].start, 15.0)
        self.assertEqual(segs[0].end, 42.25)
        self.assertEqual(segs[1].uuid, "u2")

    def test_find_matching_segment_respects_margin_and_skipped(self) -> None:
        segs = [
            SponsorSegment(start=15.0, end=42.0, category="sponsor", uuid="u1"),
            SponsorSegment(start=100.0, end=120.0, category="interaction", uuid="u2"),
        ]
        self.assertIsNone(find_matching_sponsor_segment(14.9, segs))
        hit = find_matching_sponsor_segment(20.0, segs)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit.uuid, "u1")

        # Within margin of end -> do not re-trigger
        self.assertIsNone(find_matching_sponsor_segment(41.9, segs, margin=0.25))
        # Already skipped -> ignored
        self.assertIsNone(find_matching_sponsor_segment(20.0, segs, skipped_keys={"u1"}))

    async def test_fetch_sponsorblock_404_and_timeout_tolerant(self) -> None:
        mock_resp_404 = MagicMock(status_code=404)
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = mock_resp_404

        with patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client):
            segs = await fetch_sponsorblock_segments("LXb3EKWsInQ", proxy_url="http://172.19.0.1:12450")
        self.assertEqual(segs, [])

        mock_client_err = AsyncMock()
        mock_client_err.__aenter__.return_value = mock_client_err
        mock_client_err.get.side_effect = httpx.TimeoutException("timed out")

        with patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client_err):
            segs_timeout = await fetch_sponsorblock_segments("LXb3EKWsInQ", proxy_url="http://172.19.0.1:12450")
        self.assertEqual(segs_timeout, [])


class TestAutoRouteAndHealth(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        clear_extract_info_cache()

    def tearDown(self) -> None:
        clear_extract_info_cache()

    async def test_extract_and_sponsorblock_follow_network_router(self) -> None:
        fake_yt_dict = _sample_yt_info()
        captured_ydl_opts: list[dict[str, Any]] = []

        class _DummyYDL:
            def __init__(self, opts: dict[str, Any]) -> None:
                captured_ydl_opts.append(dict(opts))

            def __enter__(self) -> "_DummyYDL":
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

            def extract_info(self, _url: str, download: bool = False) -> dict[str, Any]:
                return fake_yt_dict

        # Direct route -> yt-dlp gets proxy="" and SponsorBlock gets proxy=None, trust_env=False
        direct_decision = RouteDecision(use_proxy=False, proxy_url=None, route="direct", reason="no_system_proxy")
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = MagicMock(status_code=404)

        with (
            patch("backend.youtube.extract.extractor.select_http_route", new=AsyncMock(return_value=direct_decision)),
            patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_DummyYDL),
            patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client) as mock_httpx,
        ):
            await extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="720p")
            await fetch_sponsorblock_segments("LXb3EKWsInQ")

        self.assertEqual(captured_ydl_opts[-1]["proxy"], "")
        self.assertIsNone(mock_httpx.call_args.kwargs["proxy"])
        self.assertIs(mock_httpx.call_args.kwargs["trust_env"], False)

        # Proxy route -> yt-dlp & SponsorBlock receive decision.proxy_url
        proxy_decision = RouteDecision(
            use_proxy=True,
            proxy_url="http://127.0.0.1:7890",
            route="proxy",
            reason="proxy_faster",
        )
        with (
            patch("backend.youtube.extract.extractor.select_http_route", new=AsyncMock(return_value=proxy_decision)),
            patch("backend.youtube.extract.extractor.yt_dlp.YoutubeDL", side_effect=_DummyYDL),
            patch("backend.youtube.extract.extractor.httpx.AsyncClient", return_value=mock_client) as mock_httpx,
        ):
            await extract_video_info("https://www.youtube.com/watch?v=LXb3EKWsInQ", quality="1080p")
            await fetch_sponsorblock_segments("LXb3EKWsInQ")

        self.assertEqual(captured_ydl_opts[-1]["proxy"], "http://127.0.0.1:7890")
        self.assertEqual(mock_httpx.call_args.kwargs["proxy"], "http://127.0.0.1:7890")
        self.assertIs(mock_httpx.call_args.kwargs["trust_env"], False)


if __name__ == "__main__":
    unittest.main()
