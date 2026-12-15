"""Cross-platform TorrServer binary target resolution and verified download helper."""

from __future__ import annotations

import logging
import os
import platform
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from backend.core.config import config_manager
from backend.network.system_proxy import discover_system_proxy

logger = logging.getLogger("sniffcast.magnet.installer")

GITHUB_LATEST_API = "https://api.github.com/repos/YouROK/TorrServer/releases/latest"
GITHUB_DIRECT_PREFIX = "https://github.com/YouROK/TorrServer/releases/latest/download"

ProgressCallback = Callable[[str, str, int, int], Awaitable[None]]

_PE_MAGICS: tuple[bytes, ...] = (b"MZ",)
_MACHO_MAGICS: tuple[bytes, ...] = (
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xfe\xed\xfa\xce",
    b"\xca\xfe\xba\xbe",
)
_ELF_MAGICS: tuple[bytes, ...] = (b"\x7fELF",)


@dataclass(frozen=True)
class TorrServerPlatformTarget:
    supported: bool
    platform_key: str
    platform_label: str
    asset_name: str
    binary_name: str
    expected_magics: tuple[bytes, ...]


def resolve_torrserver_platform(
    system_name: str | None = None,
    machine_name: str | None = None,
) -> TorrServerPlatformTarget:
    """Map current (or given) OS + CPU architecture to official YouROK/TorrServer release asset."""
    sys_raw = (system_name or platform.system()).strip().lower()
    mach_raw = (machine_name or platform.machine()).strip().lower()

    if mach_raw in ("amd64", "x86_64", "x64"):
        arch = "amd64"
    elif mach_raw in ("arm64", "aarch64"):
        arch = "arm64"
    elif mach_raw in ("x86", "i386", "i686"):
        arch = "386"
    else:
        arch = mach_raw or "unknown"

    if sys_raw.startswith("darwin") or sys_raw == "macos":
        if arch == "arm64":
            return TorrServerPlatformTarget(
                True, "darwin-arm64", "macOS (Apple Silicon)", "TorrServer-darwin-arm64", "TorrServer", _MACHO_MAGICS
            )
        if arch == "amd64":
            return TorrServerPlatformTarget(
                True, "darwin-amd64", "macOS (Intel)", "TorrServer-darwin-amd64", "TorrServer", _MACHO_MAGICS
            )
    elif sys_raw.startswith("win"):
        if arch == "amd64":
            return TorrServerPlatformTarget(
                True, "windows-amd64", "Windows (x64)", "TorrServer-windows-amd64.exe", "TorrServer.exe", _PE_MAGICS
            )
        if arch == "386":
            return TorrServerPlatformTarget(
                True, "windows-386", "Windows (x86)", "TorrServer-windows-386.exe", "TorrServer.exe", _PE_MAGICS
            )
    elif sys_raw.startswith("linux"):
        if arch == "amd64":
            return TorrServerPlatformTarget(
                True, "linux-amd64", "Linux (x64)", "TorrServer-linux-amd64", "TorrServer", _ELF_MAGICS
            )
        if arch == "arm64":
            return TorrServerPlatformTarget(
                True, "linux-arm64", "Linux (ARM64)", "TorrServer-linux-arm64", "TorrServer", _ELF_MAGICS
            )
        if arch == "386":
            return TorrServerPlatformTarget(
                True, "linux-386", "Linux (x86)", "TorrServer-linux-386", "TorrServer", _ELF_MAGICS
            )

    return TorrServerPlatformTarget(
        False,
        f"{sys_raw or 'unknown'}-{arch}",
        f"{system_name or platform.system()} ({machine_name or platform.machine()})",
        "",
        "TorrServer.exe" if sys_raw.startswith("win") else "TorrServer",
        (),
    )


def validate_executable_magic(file_path: Path, expected_magics: tuple[bytes, ...]) -> bool:
    if not expected_magics:
        return True
    max_len = max(len(m) for m in expected_magics)
    with file_path.open("rb") as fh:
        header = fh.read(max_len)
    return any(header.startswith(magic) for magic in expected_magics)


def collect_download_proxies(override_proxy: str | None = None) -> list[str | None]:
    """Build ordered proxy attempts: direct first, then override/configured proxy, then OS system proxy."""
    attempts: list[str | None] = [None]
    candidates = [
        (override_proxy or "").strip(),
        (config_manager.config.proxy_url or "").strip(),
        (discover_system_proxy() or "").strip(),
    ]
    for proxy in candidates:
        if proxy and proxy not in attempts:
            attempts.append(proxy)
    return attempts


async def _resolve_release_asset_url(
    client: httpx.AsyncClient,
    asset_name: str,
) -> tuple[str, str]:
    fallback = f"{GITHUB_DIRECT_PREFIX}/{asset_name}"
    try:
        resp = await client.get(
            GITHUB_LATEST_API,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "SniffCast/0.1"},
            timeout=12.0,
        )
        resp.raise_for_status()
        data = resp.json()
        tag = str(data.get("tag_name") or "latest")
        for asset in data.get("assets", []):
            if str(asset.get("name") or "") == asset_name and asset.get("browser_download_url"):
                return str(asset["browser_download_url"]), tag
    except Exception:
        pass
    return fallback, "latest"


async def _download_single_attempt(
    tgt: TorrServerPlatformTarget,
    part_path: Path,
    *,
    proxy: str | None,
    via: str,
    on_progress: ProgressCallback | None = None,
) -> tuple[int, str]:
    timeout = httpx.Timeout(connect=12.0, read=90.0, write=20.0, pool=12.0)
    async with httpx.AsyncClient(
        follow_redirects=True,
        trust_env=False,
        proxy=proxy,
        timeout=timeout,
    ) as client:
        download_url, tag = await _resolve_release_asset_url(client, tgt.asset_name)
        stage = f"正在下载 {tgt.asset_name} ({tag} · {via})..."
        if on_progress is not None:
            await on_progress(stage, tag, 0, 0)

        last_emit = time.monotonic()
        written = 0
        total_bytes = 0
        async with client.stream("GET", download_url, headers={"User-Agent": "SniffCast/0.1"}) as resp:
            resp.raise_for_status()
            total_bytes = int(resp.headers.get("content-length") or 0)
            with part_path.open("wb") as fh:
                async for chunk in resp.aiter_bytes(chunk_size=131072):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    written += len(chunk)
                    now = time.monotonic()
                    if on_progress is not None and now - last_emit >= 0.25:
                        last_emit = now
                        await on_progress(stage, tag, written, total_bytes)

        if written <= 0:
            raise RuntimeError("下载的文件为空")
        if total_bytes > 0 and written < total_bytes:
            raise RuntimeError(f"下载不完整 ({written}/{total_bytes} 字节)")
        if on_progress is not None:
            await on_progress(stage, tag, written, total_bytes)
        return written, tag


async def download_torrserver_binary(
    dest: Path,
    *,
    target: TorrServerPlatformTarget | None = None,
    proxy_url: str | None = None,
    on_progress: ProgressCallback | None = None,
) -> tuple[int, str]:
    """Download, verify magic bytes, and atomically install TorrServer binary to `dest`."""
    tgt = target or resolve_torrserver_platform()
    if not tgt.supported:
        raise RuntimeError(f"暂不支持当前系统 ({tgt.platform_label}) 自动安装")

    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_name(dest.name + ".part")
    last_error: Exception | None = None
    written = 0
    tag = "latest"

    try:
        downloaded = False
        for idx, proxy in enumerate(collect_download_proxies(proxy_url)):
            via = "代理" if proxy else "直连"
            if on_progress is not None:
                await on_progress(f"正在连接 GitHub（{via}）解析 {tgt.asset_name}...", "", 0, 0)
            try:
                written, tag = await _download_single_attempt(
                    tgt, part_path, proxy=proxy, via=via, on_progress=on_progress
                )
                downloaded = True
                break
            except Exception as exc:
                last_error = exc
                logger.warning("TorrServer download attempt %d (%s) failed: %s", idx + 1, via, exc)
                part_path.unlink(missing_ok=True)

        if not downloaded:
            raise RuntimeError(f"下载 TorrServer 失败：{last_error or '请检查网络或代理设置'}")

        if not validate_executable_magic(part_path, tgt.expected_magics):
            raise RuntimeError("下载的安装包校验失败，文件格式与当前系统不匹配")

        os.replace(part_path, dest)
        if not tgt.platform_key.startswith("windows"):
            os.chmod(dest, 0o755)
        return written, tag
    except Exception:
        part_path.unlink(missing_ok=True)
        raise
