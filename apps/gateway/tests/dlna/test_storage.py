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
        self._patcher = patch.object(storage, "STATE_FILE", self.state_file)
        self._patcher.start()

    def tearDown(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
