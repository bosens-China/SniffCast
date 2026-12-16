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


if __name__ == "__main__":
    unittest.main()
