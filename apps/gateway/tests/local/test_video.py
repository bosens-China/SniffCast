"""Media direction and variable-rate seek table regressions."""

import asyncio
import struct
import subprocess
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from backend.local.video import screen
from backend.local.video.compatibility import display_shape
from backend.local.video.remainder import boundary


def box(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I4s", len(data) + 8, name) + data


def words(*values: int) -> bytes:
    return struct.pack(f">{len(values)}I", *values)


def track(kind: bytes, offsets: list[int]) -> bytes:
    mdhd = box(b"mdhd", words(0, 0, 0, 1000))
    handler = box(b"hdlr", words(0, 0) + kind)
    # Two samples per chunk. The first four samples are two seconds each.
    tables = box(b"stts", words(0, 2, 4, 2000, 6, 1000))
    tables += box(b"stsc", words(0, 1, 1, 2, 1))
    tables += box(b"stco", words(0, len(offsets), *offsets))
    if kind == b"vide":
        tables += box(b"stss", words(0, 3, 1, 5, 9))
    return box(b"trak", box(b"mdia", mdhd + handler + box(b"minf", box(b"stbl", tables))))


class VideoTests(unittest.TestCase):
    def test_seek_uses_previous_keyframe_and_earliest_required_track(self):
        video = track(b"vide", [100, 250, 400, 550, 800])
        audio = track(b"soun", [120, 260, 390, 395, 700])
        self.assertEqual(boundary(video, 17), 400)
        self.assertEqual(boundary(video + audio, 17), 395)
        self.assertEqual(boundary(video + audio, 2), 100)
        with self.assertRaises(ValueError):
            boundary(video + box(b"mvex", b""), 17)
        with self.assertRaises(ValueError):
            boundary(video[:-2], 17)

    def test_rotation_and_pixel_aspect(self):
        def vertical(w, h, rotation=0, sar="1:1"):
            stream = {"width": w, "height": h, "sample_aspect_ratio": sar, "side_data_list": [{"rotation": rotation}]}
            return display_shape(stream)[0]

        self.assertTrue(vertical(720, 1280))
        self.assertTrue(vertical(1280, 720, -90))
        self.assertFalse(vertical(720, 1280, 90))
        self.assertFalse(vertical(1280, 720))
        self.assertFalse(vertical(720, 1080, sar="2:1"))


class ScreenRunSubprocessTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_terminates_subprocess_before_releasing_semaphore(self) -> None:
        started = asyncio.Event()
        term_seen_locked: list[bool] = []
        sem = asyncio.Semaphore(1)

        proc = MagicMock()
        proc.returncode = None

        async def hang_communicate():
            started.set()
            await asyncio.Event().wait()
            return b"", b""

        proc.communicate = AsyncMock(side_effect=hang_communicate)

        async def fake_terminate(p, *, timeout: float = 2.0) -> None:
            self.assertIs(p, proc)
            # Semaphore must still be held while terminating the subprocess
            term_seen_locked.append(sem.locked())

        with (
            patch.object(screen, "workers", sem),
            patch.object(screen, "spawn", new=AsyncMock(return_value=proc)),
            patch.object(screen, "terminate", side_effect=fake_terminate) as mock_term,
        ):
            task = asyncio.create_task(screen.run(["ffmpeg", "-version"], timeout=10))
            await asyncio.wait_for(started.wait(), timeout=2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        mock_term.assert_awaited_once()
        self.assertEqual(term_seen_locked, [True])
        self.assertFalse(sem.locked())

    async def test_timeout_terminates_subprocess_and_raises_timeout_expired(self) -> None:
        sem = asyncio.Semaphore(1)
        term_seen_locked: list[bool] = []
        proc = MagicMock()
        proc.returncode = None

        async def slow_communicate():
            await asyncio.sleep(5)
            return b"", b""

        proc.communicate = AsyncMock(side_effect=slow_communicate)

        async def fake_terminate(p, *, timeout: float = 2.0) -> None:
            self.assertIs(p, proc)
            term_seen_locked.append(sem.locked())

        with (
            patch.object(screen, "workers", sem),
            patch.object(screen, "spawn", new=AsyncMock(return_value=proc)),
            patch.object(screen, "terminate", side_effect=fake_terminate) as mock_term,
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                await screen.run(["ffmpeg", "-i", "slow"], timeout=0.05)

        mock_term.assert_awaited_once()
        self.assertEqual(term_seen_locked, [True])
        self.assertFalse(sem.locked())
