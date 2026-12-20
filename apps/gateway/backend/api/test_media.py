"""Generate local test video & subtitle clips with FFmpeg for 1-click TV verification."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from backend.core.process import CREATE_NO_WINDOW
from backend.core.storage import DATA_DIR

TEST_MEDIA_DIR = DATA_DIR / "test_media"
TEST_MEDIA_DIR.mkdir(parents=True, exist_ok=True)

TEST_MP4 = TEST_MEDIA_DIR / "sniffcast_test.mp4"
TEST_SRT = TEST_MEDIA_DIR / "sniffcast_test.srt"
TEST_MKV = TEST_MEDIA_DIR / "sniffcast_test_softsub.mkv"

SAMPLE_SRT_CONTENT = """1
00:00:00,500 --> 00:00:05,000
SniffCast 嗅投 · 局域网电视联调测试视频

2
00:00:05,500 --> 00:00:12,000
如果你能看到这行中文字幕，说明当前字幕方案可用！

3
00:00:12,500 --> 00:00:20,000
试试在手机/平板遥控台拖动进度条或点 +10s / -10s 快进快退

4
00:00:20,500 --> 00:00:30,000
局域网 5GHz Wi-Fi 6 直连推流测试完成 🎉
"""


async def ensure_test_media(mode: str = "mp4") -> dict[str, Path]:
    """Ensure local 30s test clips exist. Returns paths to mp4, srt, and optionally mkv."""
    if not TEST_SRT.exists():
        TEST_SRT.write_text(SAMPLE_SRT_CONTENT, encoding="utf-8")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("未检测到系统 FFmpeg，无法生成本地测试视频")

    if not TEST_MP4.exists() or TEST_MP4.stat().st_size < 10_000:
        # 30-second 1280x720 H.264 + AAC test clip with moving color pattern & 440Hz soft beep
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=30:duration=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=30",
            "-af",
            "volume=0.08",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(TEST_MP4),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg 生成测试 MP4 失败: {stderr.decode(errors='ignore')[-400:]}")

    if mode == "mkv_softsub" and (not TEST_MKV.exists() or TEST_MKV.stat().st_size < 10_000):
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(TEST_MP4),
            "-i",
            str(TEST_SRT),
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-map",
            "1:0",
            "-c:v",
            "copy",
            "-c:a",
            "copy",
            "-c:s",
            "subrip",
            "-metadata:s:s:0",
            "language=chi",
            "-metadata:s:s:0",
            "title=中文测试字幕",
            "-disposition:s:0",
            "default",
            str(TEST_MKV),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg 生成测试 MKV 失败: {stderr.decode(errors='ignore')[-400:]}")

    return {"mp4": TEST_MP4, "srt": TEST_SRT, "mkv": TEST_MKV}
