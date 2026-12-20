"""Saved DLNA device persistence."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core import storage


class TestSavedDevicesStorage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self._tmp.name) / "state.json"
        self.history_file = Path(self._tmp.name) / "history.json"
        self._patcher = patch.object(storage, "STATE_FILE", self.state_file)
        self._history_patcher = patch.object(storage, "HISTORY_FILE", self.history_file)
        self._patcher.start()
        self._history_patcher.start()

    def tearDown(self) -> None:
        self._history_patcher.stop()
        self._patcher.stop()
        self._tmp.cleanup()

    def test_saved_device_upsert_list_and_remove(self) -> None:
        store = storage.StateStore()
        self.assertEqual(store.list_saved_devices(), [])

        dev1 = {
            "udn": "uuid:tv-1",
            "name": "Living Room TV",
            "location": "http://192.168.31.207:16034",
            "ip": "192.168.31.207",
        }
        dev2 = {
            "udn": "uuid:tv-2",
            "name": "Bedroom TV",
            "location": "http://192.168.31.208:49152/description.xml",
            "ip": "192.168.31.208",
        }

        saved1 = store.upsert_saved_device(dev1)
        self.assertTrue(saved1["manual"])
        store.upsert_saved_device(dev2)
        self.assertEqual(len(store.list_saved_devices()), 2)

        # Updating same location deduplicates cleanly
        store.upsert_saved_device({**dev1, "name": "Living Room TV Updated"})
        listed = store.list_saved_devices()
        self.assertEqual(len(listed), 2)
        self.assertEqual(listed[0]["name"], "Living Room TV Updated")

        # Remove by location
        self.assertTrue(store.remove_saved_device(dev1["location"]))
        self.assertEqual(len(store.list_saved_devices()), 1)
        self.assertFalse(store.remove_saved_device("http://nonexistent"))

        # Remove by UDN
        self.assertTrue(store.remove_saved_device(dev2["udn"]))
        self.assertEqual(store.list_saved_devices(), [])

    def test_history_poster_normalization_and_preservation(self) -> None:
        store = storage.StateStore()

        # External remote cover URLs are wrapped behind the safe gateway poster proxy
        yt_entry = store.upsert_history(
            url="http://192.168.1.9:8000/api/youtube/hls/abc/index.m3u8",
            title="YouTube 4K Sample",
            source_type="youtube",
            duration=600.0,
            poster_url="https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        )
        self.assertEqual(
            yt_entry["poster_url"],
            "/api/catalog/poster?url=https%3A%2F%2Fi.ytimg.com%2Fvi%2FdQw4w9WgXcQ%2Fhqdefault.jpg",
        )

        # Resuming without passing poster_url preserves the stored cover
        resumed = store.upsert_history(
            url="http://192.168.1.9:8000/api/youtube/hls/abc/index.m3u8",
            title="YouTube 4K Sample",
            source_type="youtube",
            position=120.0,
            poster_url=None,
        )
        self.assertEqual(resumed["poster_url"], yt_entry["poster_url"])
        self.assertEqual(resumed["position"], 120.0)

        # Already-proxied catalog poster paths are kept as-is; invalid schemes become None
        proxied = "/api/catalog/poster?url=https%3A%2F%2Fimg.example.com%2Fcover.jpg"
        self.assertEqual(storage.normalize_history_poster_url(proxied), proxied)
        self.assertIsNone(storage.normalize_history_poster_url("javascript:alert(1)"))
        self.assertIsNone(storage.normalize_history_poster_url("data:image/png;base64,AAA"))

        # Legacy YouTube history entries without poster_url backfill thumbnail from extra.video_id
        storage.write_json_atomic(
            self.history_file,
            [
                {
                    "id": "legacy_yt",
                    "url": "http://192.168.1.9:8000/api/youtube/hls/old/index.m3u8",
                    "title": "Legacy YouTube",
                    "source_type": "youtube",
                    "position": 30.0,
                    "duration": 120.0,
                    "extra": {"video_id": "QCB3xDd8LRo"},
                    "updated_at": 1700000000,
                }
            ],
        )
        listed = store.list_history()
        self.assertEqual(
            listed[0]["poster_url"],
            "/api/catalog/poster?url=https%3A%2F%2Fi.ytimg.com%2Fvi%2FQCB3xDd8LRo%2Fhqdefault.jpg",
        )

    def test_history_deduplicates_same_youtube_video_and_upstream_across_sessions(self) -> None:
        store = storage.StateStore()
        store.upsert_history(
            url="http://192.168.1.9:8000/api/youtube/hls/sess1/index.m3u8",
            title="综艺 EP1",
            source_type="youtube",
            position=45.0,
            duration=3600.0,
            extra={"video_id": "abc123XYZ01", "youtube_url": "https://www.youtube.com/watch?v=abc123XYZ01"},
        )
        store.upsert_history(
            url="http://192.168.1.9:8000/api/youtube/hls/sess2/index.m3u8",
            title="综艺 EP1",
            source_type="youtube",
            position=180.0,
            duration=3600.0,
            extra={"video_id": "abc123XYZ01", "youtube_url": "https://www.youtube.com/watch?v=abc123XYZ01"},
        )
        items = store.list_history()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "http://192.168.1.9:8000/api/youtube/hls/sess2/index.m3u8")
        self.assertEqual(items[0]["position"], 180.0)

    def test_attach_catalog_context_keeps_distinct_episodes_and_deduplicates_same(self) -> None:
        store = storage.StateStore()
        ep1_url = "http://192.168.1.9:8000/proxy/s1/index.m3u8"
        ep2_url = "http://192.168.1.9:8000/proxy/s2/index.m3u8"
        ep1_rewatch_url = "http://192.168.1.9:8000/proxy/s3/index.m3u8"
        ep1_ctx = {
            "source": "4kvm",
            "detail_url": "https://www.4kvm.org/seasons/qyn",
            "title": "庆余年",
            "series_key": "series_qyn",
            "media_kind": "tv",
            "episode_label": "第1集",
            "episode_url": "https://www.4kvm.org/artplayer?id=1",
            "poster_url": "https://img.example.com/qyn.jpg",
        }
        ep2_ctx = {
            "source": "4kvm",
            "detail_url": "https://www.4kvm.org/seasons/qyn",
            "title": "庆余年",
            "series_key": "series_qyn",
            "media_kind": "tv",
            "episode_label": "第2集",
            "episode_url": "https://www.4kvm.org/artplayer?id=2",
            "poster_url": "https://img.example.com/qyn.jpg",
        }
        store.upsert_history(url=ep1_url, title="庆余年 · 第1集", source_type="proxy", position=600.0, duration=2700.0)
        store.attach_history_catalog_context(ep1_url, ep1_ctx)
        first_items = store.list_history()
        self.assertEqual(len(first_items), 1)
        self.assertEqual(first_items[0]["catalog_context"]["episode_label"], "第1集")

        # Distinct episode stays as its own row (newest first)
        store.upsert_history(url=ep2_url, title="庆余年 · 第2集", source_type="proxy", position=120.0, duration=2700.0)
        store.attach_history_catalog_context(ep2_url, ep2_ctx)
        items = store.list_history()
        self.assertEqual(len(items), 2)
        self.assertEqual([it["catalog_context"]["episode_label"] for it in items], ["第2集", "第1集"])
        self.assertEqual(items[0]["url"], ep2_url)
        self.assertEqual(items[1]["url"], ep1_url)

        # Re-watching the same episode updates that episode in-place without duplicating
        store.upsert_history(
            url=ep1_rewatch_url,
            title="庆余年 · 第1集",
            source_type="proxy",
            position=900.0,
            duration=2700.0,
            extra={"catalog_context": ep1_ctx},
        )
        updated = store.list_history()
        self.assertEqual(len(updated), 2)
        self.assertEqual([it["catalog_context"]["episode_label"] for it in updated], ["第1集", "第2集"])
        self.assertEqual(updated[0]["url"], ep1_rewatch_url)
        self.assertEqual(updated[0]["position"], 900.0)

        # Re-watching via attach_history_catalog_context also deduplicates only the matching episode
        ep2_rewatch_url = "http://192.168.1.9:8000/proxy/s4/index.m3u8"
        store.upsert_history(url=ep2_rewatch_url, title="庆余年 · 第2集", source_type="proxy", position=300.0, duration=2700.0)
        store.attach_history_catalog_context(ep2_rewatch_url, ep2_ctx)
        reattached = store.list_history()
        self.assertEqual(len(reattached), 2)
        self.assertEqual([it["catalog_context"]["episode_label"] for it in reattached], ["第2集", "第1集"])
        self.assertEqual(reattached[0]["url"], ep2_rewatch_url)

        # Identity key covers episode_url, episode_label fallback, detail_url fallback, and single movies
        self.assertEqual(
            storage._history_identity_key({"catalog_context": {"series_key": "s1", "episode_url": "https://x/1"}}),
            "series:s1:ep:https://x/1",
        )
        self.assertEqual(
            storage._history_identity_key({"catalog_context": {"detail_url": "https://x/d", "episode_label": "EP3"}}),
            "detail:https://x/d:label:EP3",
        )
        self.assertEqual(
            storage._history_identity_key({"catalog_context": {"series_key": "movie_1"}}),
            "series:movie_1",
        )
        self.assertEqual(
            storage._history_identity_key({"catalog_context": {"detail_url": "https://x/movie"}}),
            "detail:https://x/movie",
        )

        store.clear_history()
        self.assertEqual(store.list_history(), [])


if __name__ == "__main__":
    unittest.main()
