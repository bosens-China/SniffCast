"""FFmpeg subtitle commands and proxy isolation for child processes."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend.core.process import CREATE_NO_WINDOW
from backend.magnet.engine import MagnetEngine
from backend.magnet.models import MuxSession
from backend.magnet.streaming import ffmpeg as magnet_ffmpeg
from backend.magnet.streaming.ffmpeg import (
    build_ffmpeg_burn_in_cmd,
    build_ffmpeg_soft_mux_cmd,
    detect_ffmpeg_encoders,
    escape_ffmpeg_filter_path,
    select_burn_in_encoder,
)


class TestFFmpegCommandConstruction(unittest.TestCase):
    def test_escape_ffmpeg_filter_path_windows(self) -> None:
        win_path = r"E:\SniffCast\apps\gateway\data\torrserver\subs\sub_[1].srt"
        escaped = escape_ffmpeg_filter_path(win_path)
        self.assertEqual(
            escaped,
            r"E\:/SniffCast/apps/gateway/data/torrserver/subs/sub_\[1\].srt",
        )

    def test_select_burn_in_encoder_priority(self) -> None:
        self.assertEqual(select_burn_in_encoder({"libx264", "h264_amf", "hevc_amf"}), "hevc_amf")
        self.assertEqual(select_burn_in_encoder({"libx264", "h264_amf"}), "h264_amf")
        self.assertEqual(select_burn_in_encoder({"libx264"}), "libx264")
        self.assertEqual(select_burn_in_encoder(set()), "libx264")

    def test_soft_mux_cmd_srt_and_ass(self) -> None:
        cmd_srt = build_ffmpeg_soft_mux_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            r"E:\subs\movie.zh.srt",
            subtitle_ext="srt",
            subtitle_lang="zh-CN",
            subtitle_title="中文",
        )
        self.assertIn("-c:v", cmd_srt)
        self.assertEqual(cmd_srt[cmd_srt.index("-c:v") + 1], "copy")
        self.assertEqual(cmd_srt[cmd_srt.index("-c:a") + 1], "copy")
        self.assertEqual(cmd_srt[cmd_srt.index("-c:s") + 1], "subrip")
        self.assertEqual(cmd_srt[cmd_srt.index("-f") + 1], "matroska")
        self.assertEqual(cmd_srt[-1], "pipe:1")

        cmd_ass = build_ffmpeg_soft_mux_cmd(
            "http://127.0.0.1:8090/stream/anime.mkv?link=abc&index=1&play",
            r"E:\subs\anime.ass",
            subtitle_ext="ass",
            subtitle_lang="ja",
            start_sec=120.5,
        )
        self.assertEqual(cmd_ass[cmd_ass.index("-c:s") + 1], "ass")
        self.assertIn("language=jpn", cmd_ass)
        self.assertEqual(cmd_ass.count("-ss"), 2)

    def test_burn_in_cmd_amf_and_libx264(self) -> None:
        cmd_hevc = build_ffmpeg_burn_in_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            r"E:\SniffCast\sub.ass",
            subtitle_ext="ass",
            encoder="hevc_amf",
        )
        self.assertEqual(cmd_hevc[cmd_hevc.index("-c:v") + 1], "hevc_amf")
        vf = cmd_hevc[cmd_hevc.index("-vf") + 1]
        self.assertEqual(vf, r"ass='E\:/SniffCast/sub.ass'")
        self.assertEqual(cmd_hevc[cmd_hevc.index("-f") + 1], "mp4")
        self.assertIn("frag_keyframe+empty_moov+default_base_moof", cmd_hevc)

        cmd_x264 = build_ffmpeg_burn_in_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            r"E:\SniffCast\sub.srt",
            subtitle_ext="srt",
            encoder="libx264",
        )
        self.assertEqual(cmd_x264[cmd_x264.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd_x264[cmd_x264.index("-vf") + 1], r"subtitles='E\:/SniffCast/sub.srt'")

        # Embedded subtitle burn-in fallback (no external file)
        cmd_emb = build_ffmpeg_burn_in_cmd(
            "http://127.0.0.1:8090/stream/movie.mkv?link=abc&index=1&play",
            None,
            embedded_stream_index=2,
            encoder="h264_amf",
        )
        self.assertEqual(cmd_emb[cmd_emb.index("-c:v") + 1], "h264_amf")
        self.assertIn(":si=2", cmd_emb[cmd_emb.index("-vf") + 1])

    def test_detect_ffmpeg_encoders_passes_create_no_window(self) -> None:
        captured: dict[str, object] = {}

        def fake_run(cmd: list[str], **kwargs: object) -> MagicMock:
            captured["cmd"] = cmd
            captured.update(kwargs)
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = " V..... libx264\n V..... hevc_amf\n"
            return proc

        with (
            patch.object(magnet_ffmpeg, "_CACHED_ENCODERS", None),
            patch("backend.magnet.streaming.ffmpeg.subprocess.run", side_effect=fake_run),
        ):
            found = detect_ffmpeg_encoders(ffmpeg_bin="ffmpeg")

        self.assertEqual(captured.get("creationflags"), CREATE_NO_WINDOW)
        self.assertEqual(found, {"libx264", "hevc_amf"})


class TestMagnetProxyEnvIsolation(unittest.TestCase):
    def test_magnet_stream_mux_strips_proxy_env_vars(self) -> None:
        engine = MagnetEngine()
        sess = MuxSession(
            session_id="muxenv",
            info_hash="0" * 40,
            file_index=1,
            mode="external_soft",
            video_local_url="http://127.0.0.1:8090/stream/v.mkv",
        )
        captured_env: dict[str, str] = {}

        async def fake_exec(*args, **kwargs):
            captured_env.update(kwargs.get("env") or {})
            proc = MagicMock()
            proc.returncode = 0
            proc.stdout = MagicMock()
            proc.stdout.read = AsyncMock(side_effect=[b"MKV", b""])
            proc.stderr = MagicMock()
            proc.stderr.readline = AsyncMock(return_value=b"")
            proc.wait = AsyncMock(return_value=0)
            return proc

        async def _consume() -> bytes:
            chunks: list[bytes] = []
            async for ch in engine.stream_mux_session(sess):
                chunks.append(ch)
            return b"".join(chunks)

        with (
            patch.dict(
                os.environ,
                {
                    "HTTP_PROXY": "http://127.0.0.1:7890",
                    "HTTPS_PROXY": "http://127.0.0.1:7890",
                    "ALL_PROXY": "socks5://127.0.0.1:7891",
                    "SNIFFCAST_MUX_KEEP": "yes",
                },
                clear=False,
            ),
            patch.object(engine, "build_session_ffmpeg_cmd", return_value=["ffmpeg", "-version"]),
            patch("backend.core.process.asyncio.create_subprocess_exec", side_effect=fake_exec),
        ):
            out = asyncio.run(_consume())

        self.assertEqual(out, b"MKV")
        lower_keys = {k.lower() for k in captured_env}
        self.assertNotIn("http_proxy", lower_keys)
        self.assertNotIn("https_proxy", lower_keys)
        self.assertNotIn("all_proxy", lower_keys)
        self.assertEqual(captured_env.get("SNIFFCAST_MUX_KEEP"), "yes")

    def test_magnet_torrserver_spawn_strips_proxy_env_vars(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_path = Path(tmpdir) / "TorrServer.exe"
            bin_path.write_bytes(b"MZ" + b"\x00" * 32)
            data_dir = Path(tmpdir) / "data"

            engine = MagnetEngine(torrserver_bin=bin_path, data_dir=data_dir)
            fake_proc = MagicMock()
            fake_proc.poll.return_value = None

            alive_calls = [False, True]

            async def fake_alive() -> bool:
                return alive_calls.pop(0) if alive_calls else True

            captured_env: dict[str, str] = {}

            def fake_popen(cmd, **kwargs):
                captured_env.update(kwargs.get("env") or {})
                return fake_proc

            with (
                patch.dict(
                    os.environ,
                    {
                        "HTTP_PROXY": "http://127.0.0.1:7890",
                        "HTTPS_PROXY": "http://127.0.0.1:7890",
                        "ALL_PROXY": "socks5://127.0.0.1:7891",
                        "http_proxy": "http://127.0.0.1:7890",
                        "https_proxy": "http://127.0.0.1:7890",
                        "all_proxy": "socks5://127.0.0.1:7891",
                        "SNIFFCAST_KEEP_ME": "1",
                    },
                    clear=False,
                ),
                patch.object(engine, "_is_torrserver_alive", side_effect=fake_alive),
                patch.object(engine, "configure_ram_cache", new_callable=AsyncMock),
                patch("backend.magnet.streaming.torrserver.subprocess.Popen", side_effect=fake_popen),
            ):
                asyncio.run(engine.start())

            lower_keys = {k.lower() for k in captured_env}
            self.assertNotIn("http_proxy", lower_keys)
            self.assertNotIn("https_proxy", lower_keys)
            self.assertNotIn("all_proxy", lower_keys)
            self.assertEqual(captured_env.get("SNIFFCAST_KEEP_ME"), "1")


if __name__ == "__main__":
    unittest.main()
