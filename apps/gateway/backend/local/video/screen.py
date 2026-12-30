"""Adapt mobile video to a 16:9 TV using independently seekable HLS segments."""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import subprocess

from fastapi import HTTPException, Response

from backend.core.config import config_manager
from backend.core.http import HLS_MIME_TYPE, dlna_headers
from backend.core.process import (
    close_pipes,
    env_without_proxy,
    returncode,
    spawn,
    terminate,
)
from backend.local.video.compatibility import Presentation, presentation

SECONDS = 6
workers = asyncio.Semaphore(2)
VIDEO_FILTER = (
    "scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
    "pad=1280:720:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
)


def source(token: str) -> list[str]:
    # Only open our byte endpoint. Playlist demuxers and file protocols are not allowed.
    return [
        "-protocol_whitelist",
        "http,tcp",
        "-format_whitelist",
        "mov,matroska,webm,avi,mpegts,flv",
        "-i",
        f"http://127.0.0.1:{config_manager.config.resolved_port()}/media/local/{token}",
    ]


async def run(cmd: list[str], timeout: float) -> bytes:
    async with workers:
        proc = await spawn(cmd, stdout_pipe=True, env=env_without_proxy())
        try:
            if isinstance(proc, subprocess.Popen):
                stdout, _ = await asyncio.wait_for(asyncio.to_thread(proc.communicate), timeout=timeout)
            else:
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError as exc:
            raise subprocess.TimeoutExpired(cmd, timeout) from exc
        finally:
            await terminate(proc)
            close_pipes(proc)
        code = returncode(proc)
        if code != 0:
            raise subprocess.CalledProcessError(code if code is not None else -1, cmd, output=stdout)
        return stdout or b""


def video_filter(plan: Presentation) -> str:
    if not plan.hdr:
        return VIDEO_FILTER
    # Fit first to keep linear-light tone mapping affordable for 4K input.
    scale, pad = VIDEO_FILTER.split(",pad=")
    return (
        f"{scale},zscale=pin=bt2020:min=bt2020nc:tin={plan.hdr}:t=linear:npl=100,"
        "format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=2,"
        f"zscale=t=bt709:m=bt709:r=limited,format=yuv420p,pad={pad}"
    )


async def inspect(token: str) -> Presentation | None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return None
    try:
        data = await run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,pix_fmt,color_transfer,width,height,sample_aspect_ratio:"
                "stream_tags=rotate:stream_side_data=rotation:stream_disposition=attached_pic:"
                "format=duration:format_tags=major_brand",
                "-of",
                "json",
                *source(token),
            ],
            8,
        )
        return presentation(token, json.loads(data))
    except (OSError, subprocess.SubprocessError, KeyError, IndexError, ValueError, TypeError, OverflowError):
        return None


def playlist(duration: float) -> Response:
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{SECONDS}",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-INDEPENDENT-SEGMENTS",
    ]
    for index in range(math.ceil(duration / SECONDS)):
        seconds = min(SECONDS, duration - index * SECONDS)
        lines += [f"#EXTINF:{seconds:.3f},", f"{index}.ts"]
    lines.append("#EXT-X-ENDLIST")
    return Response("\n".join(lines) + "\n", media_type=HLS_MIME_TYPE, headers=dlna_headers())


async def segment(token: str, index: int, plan: Presentation | None) -> bytes:
    start = index * SECONDS
    if not plan or not 0 <= start < plan.duration:
        raise HTTPException(404, "视频片段不存在")
    try:
        data = await run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostdin",
                "-loglevel",
                "error",
                "-ss",
                str(start),
                *source(token),
                "-t",
                str(SECONDS),
                "-map",
                "0:V:0",
                "-map",
                "0:a:0?",
                "-vf",
                video_filter(plan),
                *(["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"] if plan.hdr else []),
                "-fpsmax",
                "30",
                "-c:v",
                "libx264",
                "-threads",
                "3",
                "-preset",
                "veryfast",
                "-bf",
                "0",
                "-crf",
                "21",
                "-pix_fmt",
                "yuv420p",
                "-maxrate",
                "6M",
                "-bufsize",
                "8M",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-ac",
                "2",
                "-output_ts_offset",
                str(start + 0.1),
                "-muxdelay",
                "0",
                "-f",
                "mpegts",
                "pipe:1",
            ],
            35,
        )
        if data:
            return data
    except (OSError, subprocess.SubprocessError):
        pass
    raise HTTPException(502, "无法转换视频，请关闭自动适配后重试")
