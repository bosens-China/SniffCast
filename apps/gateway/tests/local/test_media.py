"""Exercise the HTTP routes, real history store and DLNA session with a simulated TV."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import quote, urlsplit

import httpx
from fastapi import HTTPException, Request

from backend.core import storage
from backend.dlna.controller import DLNAController
from backend.local import library, routes, transfers
from backend.local.video.compatibility import Presentation
from backend.main import app


class LocalMediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("backend.core.config._cached_lan_ip", return_value="192.168.1.2"))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base / "媒体库"
        self.folder.mkdir()
        self.tv = MagicMock(transport_state="STOPPED", media_position=0, media_duration=0, volume_level=0.5)
        self.tv.construct_play_media_metadata = AsyncMock(return_value="<test/>")
        self.tv.async_set_transport_uri = AsyncMock()
        self.tv.async_play = AsyncMock()
        self.tv.async_update = AsyncMock()
        self.ctrl = DLNAController()
        self.ctrl._dmr = self.tv
        for obj, name, value in [
            (library, "CONFIG", self.base / "roots.json"),
            (storage, "HISTORY_FILE", self.base / "history.json"),
            (transfers, "UPLOAD_DIR", self.base / "uploads"),
            (transfers, "handles", {}),
            (routes, "dlna_controller", self.ctrl),
        ]:
            self.enterContext(patch.object(obj, name, value))
        self.host = await self.client("127.0.0.1")
        self.phone = await self.client("192.168.1.6")

    async def client(self, ip):
        origin = "http://127.0.0.1" if ip == "127.0.0.1" else "http://192.168.1.2"
        return await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=(ip, 8001)),
                base_url=origin,
                headers={"Origin": origin},
            )
        )

    async def browse(self, **kwargs):
        r = await self.phone.post("/api/local/browse", json=kwargs)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    async def share(self):
        data = {"action": "add", "value": str(self.folder)}
        res = await self.host.post("/api/local/share", json=data)
        self.assertEqual(res.status_code, 200, res.text)
        return (await self.browse())["items"][0]["id"]

    async def test_only_local_admin_may_share_and_remote_never_sees_host_path(self):
        data = {"action": "add", "value": str(self.folder)}
        self.assertEqual((await self.browse())["total"], 0)
        self.assertEqual((await self.phone.post("/api/local/share", json=data)).status_code, 403)
        self.assertEqual(
            (
                await self.host.post("/api/local/share", json=data, headers={"origin": "https://example.com"})
            ).status_code,
            403,
        )
        await self.share()
        await self.share()
        page = await self.browse()
        self.assertEqual(page["total"], 1)
        self.assertFalse(page["admin"])
        self.assertNotIn("path", page["items"][0])
        self.assertFalse(page["suggestions"])

    async def test_nested_browse_global_search_sort_and_scope(self):
        sub = self.folder / "旅行"
        sub.mkdir()
        (sub / "游览.MP4").write_bytes(b"12345")
        (sub / "私密.txt").write_text("test")
        (self.folder / "游览音乐.mp3").write_bytes(b"x")
        (self.folder / ".hidden.mp4").write_bytes(b"x")
        (self.base / "outside.mp4").write_bytes(b"x")
        root = await self.share()
        page = await self.browse(folder=root)
        self.assertEqual([e["kind"] for e in page["items"]], ["folder", "audio"])
        child = await self.browse(folder=page["items"][0]["id"])
        self.assertEqual(child["total"], 1)
        self.assertEqual(child["items"][0]["parent"], "媒体库/旅行")
        self.assertEqual((await self.browse(query="mp4"))["items"], child["items"])
        matches = await self.browse(query="游览", sort="size")
        self.assertEqual([e["size"] for e in matches["items"]], [5, 1])
        self.assertEqual((await self.browse(all_files=True, offset=1))["total"], 2)
        for invalid in [
            "../outside.mp4",
            "..\\outside.mp4",
            "旅行/私密.txt",
            ".hidden.mp4",
            "/outside.mp4",
            "D:/outside.mp4",
            "游览音乐.mp3:private.mp4",
        ]:
            res = await self.phone.post("/api/cast/local", json={"library_id": f"{root}/{invalid}"})
            self.assertEqual(res.status_code, 404, invalid)
        self.tv.async_play.assert_not_called()

    def test_library_description_suggests_local_folders_only(self):
        xml = self.base / "Videos.library-ms"
        xml.write_text(
            f"""<libraryDescription xmlns="urn:test">
            <simpleLocation><url>knownfolder:default</url></simpleLocation>
            <simpleLocation><url>{self.folder.as_uri()}</url></simpleLocation>
            <simpleLocation><url>file://server/share</url></simpleLocation>
        </libraryDescription>""",
            encoding="utf-8",
        )
        self.assertEqual(library.library_locations(xml), [self.folder])

    async def test_links_cannot_expand_the_share(self):
        root = await self.share()
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "movie.mp4").write_bytes(b"test")
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(outside), str(self.folder / "link"))
        else:
            (self.folder / "link").symlink_to(outside, target_is_directory=True)
        self.assertEqual((await self.browse(all_files=True))["total"], 0)
        r = await self.phone.post("/api/cast/local", json={"library_id": root + "/link/movie.mp4"})
        self.assertEqual(r.status_code, 404)

    async def test_library_stream_seek_restart_resume_and_revoke(self):
        (self.folder / "电影.mkv").write_bytes(b"0123456789")
        root = await self.share()
        media = {"library_id": root + "/电影.mkv"}
        r = await self.phone.post("/api/cast/local", json=media)
        self.assertEqual(r.status_code, 200, r.text)
        url = urlsplit(r.json()["media"]["url"]).path
        self.assertNotIn(root, url)
        self.assertEqual((await self.phone.head(url)).headers["content-length"], "10")
        part = await self.phone.get(url, headers={"Range": "bytes=2-5"})
        self.assertEqual((part.status_code, part.content), (206, b"2345"))
        transfers.handles.clear()
        self.assertEqual((await self.phone.get(url)).status_code, 410)
        saved = storage.state_store.list_history()[0]
        self.assertEqual(saved["extra"], media)
        with patch.object(self.ctrl, "_deferred_seek", new_callable=AsyncMock) as seek:
            resumed = await self.phone.post("/api/cast/local", json={**saved["extra"], "start_position": 42})
            self.assertEqual(resumed.status_code, 200)
            seek.assert_called_once()
            self.assertEqual(seek.call_args.args[0], 42)
        self.assertEqual(len(storage.state_store.list_history()), 1)
        new_url = urlsplit(resumed.json()["media"]["url"]).path
        self.assertNotEqual(url, new_url)
        await self.host.post("/api/local/share", json={"action": "remove", "value": root})
        self.assertEqual((await self.phone.get(new_url)).status_code, 404)
        self.assertEqual((await self.phone.post("/api/cast/local", json=media)).status_code, 404)

    async def test_upload_audio_restart_and_absolute_expiry(self):
        r = await self.phone.post("/api/local/upload", content=b"audio", headers={"X-Media-Name": quote("歌曲.mp3")})
        self.assertEqual(r.status_code, 200, r.text)
        self.tv.async_play.assert_not_called()
        cast = await self.phone.post("/api/cast/local", json=r.json())
        self.assertEqual(cast.status_code, 200, cast.text)
        args = self.tv.construct_play_media_metadata.call_args.kwargs
        self.assertEqual(args["override_upnp_class"], "object.item.audioItem.musicTrack")
        self.assertEqual(args["media_title"], "歌曲.mp3")
        self.tv.transport_state = "PAUSED_PLAYBACK"
        url = urlsplit(args["media_url"]).path
        token = r.json()["upload_id"]
        created = transfers.handles[token].created
        await transfers.cleanup(set(), shutdown=True)
        self.assertFalse(transfers.handles)
        with patch("time.time", return_value=created + 7 * 86400 - 1):
            self.assertEqual((await self.phone.get(url)).content, b"audio")
        with patch("time.time", return_value=created + 7 * 86400):
            self.assertEqual((await self.phone.get(url)).status_code, 410)
            await transfers.cleanup(self.ctrl.active_local_tokens())
        self.assertFalse(list(transfers.UPLOAD_DIR.iterdir()))
        self.assertEqual((await self.phone.post("/api/cast/local", json=r.json())).status_code, 410)

    async def start_parts(self):
        self.enterContext(patch.object(transfers, "PART_SIZE", 4))
        r = await self.phone.post("/api/local/start", json={"title": "旅行.mp4", "size": 19})
        self.assertEqual(r.status_code, 200, r.text)
        self.token = r.json()["upload_id"]
        self.headers = {"X-Upload-Key": r.json()["writer"]}
        self.url = "/media/local/" + self.token
        self.data = b"0123456789abcdefghi"

    async def send_part(self, index):
        res = await self.phone.post(
            f"/api/local/part/{self.token}/{index}",
            headers=self.headers,
            content=self.data[index * 4 : (index + 1) * 4],
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    async def test_play_before_completion_and_seek_priority(self):
        await self.start_parts()
        self.assertEqual(await self.send_part(0), {"next": 4, "playable": False})
        source = {"upload_id": self.token}
        self.assertEqual((await self.phone.post("/api/cast/local", json=source)).status_code, 409)
        self.assertEqual(await self.send_part(4), {"next": 1, "playable": True})
        self.assertEqual((await self.phone.post("/api/cast/local", json=source)).status_code, 200)
        self.assertEqual((await self.phone.head(self.url)).headers["content-length"], "19")
        tail = await self.phone.get(self.url, headers={"Range": "bytes=-3"})
        self.assertEqual((tail.status_code, tail.content), (206, b"ghi"))
        self.assertEqual((await self.phone.get(self.url, headers={"Range": "bytes=22-"})).status_code, 416)
        seek = asyncio.create_task(self.phone.get(self.url, headers={"Range": "bytes=14-18"}))
        async with asyncio.timeout(2):
            while not transfers.handles[self.token].waiting:
                await asyncio.sleep(0.005)
        self.assertEqual((await self.send_part(1))["next"], 3)
        self.assertEqual((await self.send_part(3))["next"], 2)
        part = await asyncio.wait_for(seek, 2)
        self.assertEqual(part.headers["content-range"], "bytes 14-18/19")
        self.assertEqual(part.content, self.data[14:])
        self.assertIsNone((await self.send_part(2))["next"])
        transfers.handles.clear()
        self.assertEqual((await self.phone.get(self.url)).content, self.data)

    async def test_demand_stops_after_window_and_full_reuses_existing_blocks(self):
        await self.start_parts()
        for index in (0, 4, 1, 2):
            result = await self.send_part(index)
        self.assertEqual(result["next"], -1)
        handle = transfers.handles[self.token]
        self.assertEqual(handle.ready, {0, 1, 2, 4})
        url = "/api/local/goal/" + self.token
        self.assertEqual((await self.phone.post(url + "/all")).status_code, 403)
        wait = asyncio.create_task(self.phone.post("/api/local/next/" + self.token, headers=self.headers))
        await asyncio.sleep(0.02)
        self.assertEqual((await self.phone.post(url + "/all", headers=self.headers)).status_code, 200)
        self.assertEqual((await asyncio.wait_for(wait, 1)).json()["next"], 3)
        self.assertIsNone((await self.send_part(3))["next"])
        self.assertEqual((await self.phone.get(self.url)).content, self.data)

    async def test_new_clip_ignores_previous_position_until_tv_catches_up(self):
        previous = await self.phone.post("/api/local/upload", content=b"old", headers={"X-Media-Name": "old.mp4"})
        await self.phone.post("/api/cast/local", json=previous.json())
        self.tv.media_position = 98
        await self.start_parts()
        await self.send_part(0)
        await self.send_part(4)
        result = await self.phone.post("/api/cast/local", json={"upload_id": self.token})
        self.assertLess(result.json()["position"], 2)
        self.tv.media_position = 2
        await self.ctrl._safe_poll_once(self.ctrl._current_session())
        self.assertEqual(self.ctrl.get_status()["position"], 2)
        self.tv.media_position = 15
        self.assertEqual(self.ctrl.get_status()["position"], 15)

    async def test_remaining_verifies_bytes_and_does_not_complete_history(self):
        await self.start_parts()
        await self.send_part(0)
        await self.send_part(4)
        await self.send_part(1)
        self.tv.media_position = 40
        await self.phone.post("/api/cast/local", json={"upload_id": self.token})
        url = f"/api/local/goal/{self.token}/remaining"
        self.assertEqual((await self.phone.post(url, headers=self.headers)).status_code, 422)
        handle = transfers.handles[self.token]
        self.assertIsNone(handle.goal)
        with patch.object(routes, "remaining_start", AsyncMock(return_value=3)):
            self.assertEqual((await self.phone.post(url, headers=self.headers)).json(), {"first": 3})
        self.assertEqual((await self.send_part(3))["next"], -1)
        poll = await self.phone.post("/api/local/next/" + self.token, headers=self.headers)
        self.assertTrue(poll.json()["tail_ready"])
        self.assertFalse((handle.upload / "complete.json").exists())
        handle.touched -= 240
        await transfers.cleanup({self.token})
        self.assertEqual((await self.phone.get(self.url, headers={"Range": "bytes=12-"})).content, self.data[12:])
        self.assertEqual(handle.ready, {0, 1, 3, 4})
        task = asyncio.create_task(self.phone.get(self.url, headers={"Range": "bytes=8-"}))
        async with asyncio.timeout(2):
            while not handle.waiting:
                await asyncio.sleep(0.005)
        self.assertFalse(handle.tail_verified)
        await self.send_part(2)
        self.assertEqual((await task).content, self.data[8:])
        self.tv.async_play.assert_awaited_once()

    async def test_portrait_playlist_and_opt_out(self):
        r = await self.phone.post("/api/local/upload", content=b"test" * 100, headers={"X-Media-Name": "movie.mp4"})
        with patch.object(routes.video, "inspect", AsyncMock(return_value=Presentation(7.25))):
            status = await self.phone.post("/api/cast/local", json=r.json())
            url = urlsplit(status.json()["media"]["url"]).path
            self.assertTrue(url.endswith("/screen.m3u8"))
            self.assertIn("#EXTINF:1.250,", (await self.phone.get(url)).text)
            self.assertEqual((await self.phone.get(url.replace("screen.m3u8", "2.ts"))).status_code, 404)
            self.tv.transport_state = "PAUSED_PLAYBACK"
            self.assertIn(r.json()["upload_id"], self.ctrl.active_local_tokens())
            self.tv.transport_state = "STOPPED"
            raw = await self.phone.post("/api/cast/local", json={**r.json(), "fit_portrait": False})
            self.assertEqual(raw.json()["media"]["mime_type"], "video/mp4")

    async def test_cast_preserves_410_when_upload_expires_during_inspect(self):
        r = await self.phone.post("/api/local/upload", content=b"test" * 100, headers={"X-Media-Name": "exp.mp4"})
        handle = transfers.handles[r.json()["upload_id"]]

        async def expire_during_inspect(_token: str):
            handle.cancelled = True
            return Presentation(7.25)

        with patch.object(routes.video, "inspect", side_effect=expire_during_inspect):
            res = await self.phone.post("/api/cast/local", json=r.json())
        self.assertEqual(res.status_code, 410)

    async def test_partial_cancel_and_writer_isolation(self):
        await self.start_parts()
        await self.send_part(0)
        url = f"/api/local/part/{self.token}/1"
        self.assertEqual((await self.phone.post(url, content=b"1234")).status_code, 403)
        self.assertEqual((await self.phone.post(url, headers=self.headers, content=b"abc")).status_code, 400)
        cancel = "/api/local/cancel/" + self.token
        self.assertEqual((await self.phone.post(cancel)).status_code, 403)
        self.assertEqual((await self.phone.post(cancel, headers=self.headers)).status_code, 200)
        self.assertFalse(list(transfers.UPLOAD_DIR.iterdir()))
        self.assertEqual((await self.phone.get(self.url)).status_code, 410)

    async def test_partial_disconnect_and_early_system_cleanup(self):
        await self.start_parts()
        await self.send_part(0)
        transfers.handles[self.token].touched -= 180
        await transfers.cleanup(set())
        self.assertFalse(list(transfers.UPLOAD_DIR.iterdir()))
        r = await self.phone.post("/api/local/upload", content=b"test", headers={"X-Media-Name": "new.mp3"})
        handle = transfers.handles[r.json()["upload_id"]]
        handle.path().unlink()
        self.assertEqual((await self.phone.post("/api/cast/local", json=r.json())).status_code, 410)

    async def test_expired_files_reclaimed_on_restart_but_unrelated_files_survive(self):
        r = await self.phone.post("/api/local/upload", content=b"saved", headers={"X-Media-Name": "new.mp3"})
        token = r.json()["upload_id"]
        created = transfers.handles[token].created
        transfers.handles.clear()
        other = transfers.UPLOAD_DIR / "unrelated.mp4"
        other.write_bytes(b"unchanged")
        with patch("time.time", return_value=created + 8 * 86400):
            await transfers.cleanup(set())
        self.assertFalse((transfers.UPLOAD_DIR / token).exists())
        self.assertEqual(other.read_bytes(), b"unchanged")

    async def test_cancelled_upload_cleans_partial_file(self):
        events = iter([{"type": "http.request", "body": b"abc", "more_body": True}, {"type": "http.disconnect"}])
        request = Request(
            {"type": "http", "headers": [(b"x-media-name", b"test.mp4"), (b"content-length", b"12")]},
            receive=AsyncMock(side_effect=events),
        )
        with self.assertRaises(HTTPException) as exc:
            await transfers.receive(request)
        self.assertEqual(exc.exception.status_code, 400)
        self.assertFalse(list(transfers.UPLOAD_DIR.iterdir()))
        self.assertFalse(transfers.handles)

    async def test_invalid_or_incomplete_upload_leaves_nothing(self):
        for name, code, length in [
            ("file.txt", 415, 3),
            ("../file.mp4", 415, 3),
            ("v.mp4", 413, 0),
            ("v.mp4", 413, 22 * 1024**3),
            ("v.mp4", 400, 6),
        ]:
            r = await self.phone.post(
                "/api/local/upload",
                content=b"abc",
                headers={"X-Media-Name": quote(name), "Content-Length": str(length)},
            )
            self.assertEqual(r.status_code, code, r.text)
        self.assertEqual(list(transfers.UPLOAD_DIR.glob("*")), [])
        self.assertFalse(transfers.handles)

    async def test_stalled_upload_does_not_block_cancel_or_second_upload(self):
        await self.start_parts()
        handle = transfers.handles[self.token]
        chunk_started = asyncio.Event()
        release_stall = asyncio.Event()

        async def stalled_receive():
            if not chunk_started.is_set():
                chunk_started.set()
                return {"type": "http.request", "body": b"01", "more_body": True}
            await release_stall.wait()
            return {"type": "http.request", "body": b"23", "more_body": False}

        stalled_req = Request(
            {"type": "http", "headers": [(b"content-length", b"4")]},
            receive=stalled_receive,
        )
        stalled_task = asyncio.create_task(transfers.write_part(handle, 0, stalled_req))
        await asyncio.wait_for(chunk_started.wait(), timeout=2)
        await asyncio.sleep(0.02)

        # While upload 1 is stalled mid-stream, a second upload completes immediately
        other = await asyncio.wait_for(
            self.phone.post("/api/local/upload", content=b"audio", headers={"X-Media-Name": "other.mp3"}),
            timeout=2,
        )
        self.assertEqual(other.status_code, 200, other.text)

        # Cancelling the stalled upload also succeeds immediately without waiting for timeout
        cancel_res = await asyncio.wait_for(
            self.phone.post(f"/api/local/cancel/{self.token}", headers=self.headers),
            timeout=2,
        )
        self.assertEqual(cancel_res.status_code, 200, cancel_res.text)

        release_stall.set()
        with self.assertRaises(HTTPException) as ctx:
            await asyncio.wait_for(stalled_task, timeout=2)
        self.assertEqual(ctx.exception.status_code, 410)
        self.assertFalse((transfers.UPLOAD_DIR / self.token).exists())

    async def test_cast_local_allows_chrome_extension_origin_but_blocks_web_and_share(self):
        (self.folder / "clip.mp4").write_bytes(b"0123456789")
        root = await self.share()
        ext_origin = "chrome-extension://" + ("a" * 32)
        media = {"library_id": f"{root}/clip.mp4"}

        # Chrome extension can resume/cast local library & upload history items
        r_lib = await self.host.post("/api/cast/local", json=media, headers={"Origin": ext_origin})
        self.assertEqual(r_lib.status_code, 200, r_lib.text)

        up = await self.phone.post("/api/local/upload", content=b"audio", headers={"X-Media-Name": "song.mp3"})
        self.assertEqual(up.status_code, 200, up.text)
        r_up = await self.host.post("/api/cast/local", json=up.json(), headers={"Origin": ext_origin})
        self.assertEqual(r_up.status_code, 200, r_up.text)

        # Arbitrary web origin or malformed extension origin stays 403
        for bad_origin in ("https://evil.example", "chrome-extension://short", "chrome-extension://" + ("A" * 32)):
            r_bad = await self.host.post("/api/cast/local", json=media, headers={"Origin": bad_origin})
            self.assertEqual(r_bad.status_code, 403, bad_origin)

        # /api/local/share remains strictly same-origin loopback web-only
        r_share = await self.host.post(
            "/api/local/share",
            json={"action": "add", "value": str(self.folder)},
            headers={"Origin": ext_origin},
        )
        self.assertEqual(r_share.status_code, 403)
