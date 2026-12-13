"""Cross-platform subprocess spawn, teardown, and pipe reading (asyncio with Windows Popen fallback).

Windows `uvicorn --reload` runs on a SelectorEventLoop where `asyncio.create_subprocess_exec`
raises NotImplementedError, so every helper transparently supports `subprocess.Popen` too.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import Callable
from typing import IO, Any, TypeAlias, TypeGuard

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
_POPEN_TYPE = subprocess.Popen

AnyProcess: TypeAlias = asyncio.subprocess.Process | subprocess.Popen[bytes]


def env_without_proxy() -> dict[str, str]:
    """Current environment minus HTTP(S)/ALL proxy variables (case-insensitive)."""
    blocked = {k.lower() for k in PROXY_ENV_KEYS}
    return {k: v for k, v in os.environ.items() if k.lower() not in blocked}


def ffmpeg_env(proxy_url: str | None) -> dict[str, str] | None:
    """Strip proxy env vars when running direct so FFmpeg obeys route decisions strictly."""
    return None if (proxy_url or "").strip() else env_without_proxy()


def is_popen(proc: Any) -> TypeGuard[subprocess.Popen[bytes]]:
    return isinstance(proc, _POPEN_TYPE)


def is_running(proc: AnyProcess | None) -> bool:
    if proc is None:
        return False
    if is_popen(proc):
        return proc.poll() is None
    return proc.returncode is None


def returncode(proc: AnyProcess | None) -> int | None:
    if proc is None:
        return None
    if is_popen(proc):
        return proc.poll()
    return proc.returncode


async def spawn(
    cmd: list[str],
    *,
    stdout_pipe: bool = True,
    env: dict[str, str] | None = None,
) -> AnyProcess:
    """Spawn a windowless child with piped stderr (and optionally stdout)."""
    try:
        return await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE if stdout_pipe else asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
            env=env,
        )
    except NotImplementedError:
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE if stdout_pipe else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
            env=env,
        )


async def _wait(proc: Any, timeout: float) -> None:
    if is_popen(proc):
        await asyncio.to_thread(proc.wait, timeout)
    else:
        await asyncio.wait_for(proc.wait(), timeout=timeout)


async def terminate(proc: AnyProcess | None, *, timeout: float = 2.0) -> None:
    """terminate -> wait(timeout) -> kill -> wait(timeout); tolerant of already-exited children."""
    if proc is None or not is_running(proc):
        return
    raw: Any = proc
    try:
        raw.terminate()
    except ProcessLookupError:
        return
    except Exception:
        pass
    try:
        await _wait(raw, timeout)
    except (asyncio.TimeoutError, subprocess.TimeoutExpired):
        try:
            raw.kill()
        except ProcessLookupError:
            return
        except Exception:
            pass
        try:
            await _wait(raw, timeout)
        except Exception:
            pass
    except asyncio.CancelledError:
        try:
            raw.kill()
        except Exception:
            pass
        raise
    except ProcessLookupError:
        pass


def close_pipes(proc: AnyProcess | None) -> None:
    """Close Popen stdout/stderr handles (asyncio transports close themselves)."""
    if proc is None or not is_popen(proc):
        return
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass


async def read_chunk(proc: AnyProcess, size: int) -> bytes:
    """Read up to `size` currently-available stdout bytes (b"" at EOF)."""
    stream: Any = proc.stdout
    if stream is None:
        return b""
    if is_popen(proc):
        data: bytes = await asyncio.to_thread(stream.read1, size)
        return data
    return await stream.read(size)


async def drain_stderr(proc: AnyProcess, on_line: Callable[[str], None]) -> None:
    """Continuously drain stderr so the Windows pipe buffer never fills and deadlocks."""
    stream: IO[bytes] | asyncio.StreamReader | None = proc.stderr
    if stream is None:
        return
    raw: Any = stream
    threaded = is_popen(proc)
    try:
        while True:
            line: bytes = await asyncio.to_thread(raw.readline) if threaded else await raw.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if text:
                on_line(text)
    except asyncio.CancelledError:
        raise
    except Exception:
        pass
