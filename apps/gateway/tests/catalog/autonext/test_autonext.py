"""Unit tests for backend playback catalog context and seamless background auto-next."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from backend.catalog.autonext.manager import (
    AutoNextManager,
    CatalogPlaybackContextRequest,
    should_advance_next,
    should_prefetch_next,
)
from backend.catalog.models import CatalogEpisodeItem


def _sample_episodes() -> list[CatalogEpisodeItem]:
    return [
        CatalogEpisodeItem(id="4kvm:e1", season=1, episode=1, label="第 1 集", url="https://www.4kvm.net/play/e1"),
        CatalogEpisodeItem(id="4kvm:e2", season=1, episode=2, label="第 2 集", url="https://www.4kvm.net/play/e2"),
        CatalogEpisodeItem(id="4kvm:e3", season=1, episode=3, label="第 3 集", url="https://www.4kvm.net/play/e3"),
    ]


class AutoNextManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_prefetch_in_last_minute_and_seamless_advance_at_end(self) -> None:
        mgr = AutoNextManager()
        sniff_mgr = MagicMock()
        sniff_mgr.create_job = AsyncMock(return_value={"job_id": "job-ep2", "status": "completed"})
        sniff_mgr.get_job = MagicMock(
            return_value={
                "job_id": "job-ep2",
                "status": "completed",
                "media": [{"id": "m2", "url": "https://cdn.example.com/ep2.m3u8"}],
            }
        )
        sniff_mgr.cast_media = AsyncMock(
            return_value={"media": {"url": "http://127.0.0.1:8000/proxy/ep2/index.m3u8"}}
        )
        mark_watched = MagicMock()
        broadcast = AsyncMock()
        dlna = MagicMock()

        mgr.configure(
            sniff_mgr=sniff_mgr,
            proxy_mgr=MagicMock(),
            dlna=dlna,
            mark_watched_fn=mark_watched,
            broadcast_fn=broadcast,
        )

        req = CatalogPlaybackContextRequest(
            media_url="http://127.0.0.1:8000/proxy/ep1/index.m3u8",
            source="4kvm",
            detail_url="https://www.4kvm.net/play/qyn",
            title="庆余年",
            media_kind="drama",
            series_key="4kvm:https://www.4kvm.net/play/qyn",
            episodes=_sample_episodes(),
            episode_index=0,
            episode_url="https://www.4kvm.net/play/e1",
            episode_label="第 1 集",
        )
        mgr.set_context(req, device_location="http://192.168.1.50:49152/desc.xml")

        # At 100s / 2400s: should NOT prefetch yet
        status_early = {
            "device": {"location": "http://192.168.1.50:49152/desc.xml"},
            "media": {"url": "http://127.0.0.1:8000/proxy/ep1/index.m3u8"},
            "transport_state": "PLAYING",
            "position": 100.0,
            "duration": 2400.0,
        }
        await mgr.on_status_update(status_early)
        await asyncio.sleep(0.02)
        sniff_mgr.create_job.assert_not_awaited()

        # At 2345s / 2400s (55s remaining): silently pre-sniffs Episode 2
        await mgr.on_status_update({**status_early, "position": 2345.0})
        await asyncio.sleep(0.05)
        sniff_mgr.create_job.assert_awaited_once()
        self.assertEqual(sniff_mgr.create_job.await_args.args[0], "https://www.4kvm.net/play/e2")
        sniff_mgr.cast_media.assert_not_awaited()

        # Episode 1 naturally stops near the end -> casts pre-sniffed Episode 2 immediately
        await mgr.on_status_update({**status_early, "transport_state": "STOPPED", "position": 0.0})
        await asyncio.sleep(0.08)
        sniff_mgr.cast_media.assert_awaited_once()
        kwargs = sniff_mgr.cast_media.await_args.kwargs
        self.assertEqual(kwargs["job_id"], "job-ep2")
        self.assertEqual(kwargs["media_id"], "m2")
        self.assertEqual(kwargs["title"], "庆余年 · 第 2 集")
        mark_watched.assert_called_once_with(
            series_key="4kvm:https://www.4kvm.net/play/qyn",
            episode_url="https://www.4kvm.net/play/e2",
            episode_label="第 2 集",
            watched=True,
        )

        # Context advanced cleanly to Episode 2
        ctx_after = mgr.get_context_for_status(
            {
                "device": {"location": "http://192.168.1.50:49152/desc.xml"},
                "media": {"url": "http://127.0.0.1:8000/proxy/ep2/index.m3u8"},
            }
        )
        assert ctx_after is not None
        self.assertEqual(ctx_after["episode_index"], 1)
        self.assertEqual(ctx_after["episode_label"], "第 2 集")
        await mgr.aclose()

    async def test_manual_stop_or_unrelated_media_clears_context_and_blocks_auto_next(self) -> None:
        mgr = AutoNextManager()
        sniff_mgr = MagicMock()
        sniff_mgr.create_job = AsyncMock()
        sniff_mgr.cancel_job = AsyncMock()
        mgr.configure(sniff_mgr=sniff_mgr, proxy_mgr=MagicMock(), dlna=MagicMock())

        req = CatalogPlaybackContextRequest(
            media_url="http://127.0.0.1:8000/proxy/ep1/index.m3u8",
            source="4kvm",
            detail_url="https://www.4kvm.net/play/qyn",
            title="庆余年",
            episodes=_sample_episodes(),
            episode_index=0,
            episode_url="https://www.4kvm.net/play/e1",
            episode_label="第 1 集",
        )
        dev_loc = "http://192.168.1.50:49152/desc.xml"
        mgr.set_context(req, device_location=dev_loc)

        # Stopping early mid-episode does NOT trigger auto-next
        ctx = mgr._contexts[dev_loc]
        ctx.saw_playing = True
        ctx.last_duration = 2400.0
        ctx.last_active_pos = 600.0
        self.assertFalse(should_advance_next(ctx, "STOPPED", 0.0, 2400.0))
        self.assertFalse(should_prefetch_next(ctx, "PAUSED_PLAYBACK", 2350.0, 2400.0))

        # Switching to an unrelated YouTube stream auto-invalidates stale catalog context
        stale = mgr.get_context_for_status(
            {
                "device": {"location": dev_loc},
                "media": {"url": "http://127.0.0.1:8000/api/youtube/hls/abc/index.m3u8"},
            }
        )
        self.assertIsNone(stale)
        await mgr.aclose()

    async def test_switching_media_during_sniff_wait_clears_and_aborts_cast(self) -> None:
        mgr = AutoNextManager()
        sniff_mgr = MagicMock()
        sniff_mgr.create_job = AsyncMock(return_value={"job_id": "job-ep2", "status": "completed"})
        sniff_mgr.get_job = MagicMock(
            return_value={
                "job_id": "job-ep2",
                "status": "completed",
                "media": [{"id": "m2", "url": "https://cdn.example.com/ep2.m3u8"}],
            }
        )
        sniff_mgr.cast_media = AsyncMock()
        dlna = MagicMock()
        dev_loc = "http://192.168.1.50:49152/desc.xml"
        other_url = "http://127.0.0.1:8000/api/youtube/hls/other/index.m3u8"
        dlna.get_status = MagicMock(return_value={"media": {"url": other_url}})
        mgr.configure(sniff_mgr=sniff_mgr, proxy_mgr=MagicMock(), dlna=dlna)

        req = CatalogPlaybackContextRequest(
            media_url="http://127.0.0.1:8000/proxy/ep1/index.m3u8",
            source="4kvm",
            detail_url="https://www.4kvm.net/play/qyn",
            title="庆余年",
            episodes=_sample_episodes(),
            episode_index=0,
            episode_url="https://www.4kvm.net/play/e1",
            episode_label="第 1 集",
        )
        mgr.set_context(req, device_location=dev_loc)
        ctx = mgr._contexts[dev_loc]
        ctx.advancing = True

        # During sniff wait (advancing=True, casting_next=False), unrelated media clears context
        stale = mgr.get_context_for_status({"device": {"location": dev_loc}, "media": {"url": other_url}})
        self.assertIsNone(stale)

        # Even if status update hasn't arrived yet, pre-cast check aborts without hijacking TV
        mgr.set_context(req, device_location=dev_loc)
        ctx2 = mgr._contexts[dev_loc]
        ctx2.advancing = True
        await mgr._advance_to_next_episode(ctx2, 1)
        sniff_mgr.cast_media.assert_not_awaited()
        self.assertNotIn(dev_loc, mgr._contexts)
        await mgr.aclose()

    async def test_total_episodes_preserved_when_episodes_empty(self) -> None:
        mgr = AutoNextManager()
        mgr.configure(sniff_mgr=MagicMock(), proxy_mgr=MagicMock(), dlna=MagicMock())
        req = CatalogPlaybackContextRequest(
            media_url="http://127.0.0.1:8000/proxy/ep2/index.m3u8",
            source="4kvm",
            detail_url="https://www.4kvm.net/play/qyn",
            title="庆余年",
            series_key="4kvm:https://www.4kvm.net/play/qyn",
            episodes=[],
            episode_index=1,
            episode_url="https://www.4kvm.net/play/e2",
            episode_label="第 2 集",
            total_episodes=36,
        )
        pub = mgr.set_context(req, device_location="http://192.168.1.50:49152/desc.xml")
        self.assertEqual(pub["total_episodes"], 36)
        await mgr.aclose()


if __name__ == "__main__":
    unittest.main()
