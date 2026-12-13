"""Download official TorrServer Windows amd64 binary into backend/bin/TorrServer.exe."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import config_manager  # noqa: E402

GITHUB_LATEST_API = "https://api.github.com/repos/YouROK/TorrServer/releases/latest"
GITHUB_DIRECT_FALLBACK = (
    "https://github.com/YouROK/TorrServer/releases/latest/download/TorrServer-windows-amd64.exe"
)
TARGET_ASSET_NAME = "TorrServer-windows-amd64.exe"
DEFAULT_DEST = ROOT / "backend" / "bin" / "TorrServer.exe"


def _resolve_download_url(client: httpx.Client) -> tuple[str, str]:
    """Query GitHub latest release API for Windows amd64 asset; fallback to direct latest URL."""
    try:
        resp = client.get(
            GITHUB_LATEST_API,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "SniffCast/0.1"},
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        tag = str(data.get("tag_name") or "latest")
        for asset in data.get("assets", []):
            name = str(asset.get("name") or "")
            if name == TARGET_ASSET_NAME and asset.get("browser_download_url"):
                return str(asset["browser_download_url"]), tag
    except Exception:
        pass
    return GITHUB_DIRECT_FALLBACK, "latest"


def _stream_download(url: str, dest: Path, proxy: str | None) -> int:
    """Download URL to dest atomically via a .part temp file. Returns bytes written."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_suffix(dest.suffix + ".part")

    client_kwargs: dict = {
        "follow_redirects": True,
        "timeout": httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0),
    }
    if proxy:
        client_kwargs["proxy"] = proxy

    try:
        with httpx.Client(**client_kwargs) as client:
            download_url, tag = _resolve_download_url(client) if url == GITHUB_LATEST_API else (url, "latest")
            via = f"via proxy {proxy}" if proxy else "direct"
            print(f"[TorrServer] Downloading {tag} ({via}): {download_url}")

            total_written = 0
            with client.stream(
                "GET",
                download_url,
                headers={"User-Agent": "SniffCast/0.1"},
            ) as resp:
                resp.raise_for_status()
                total_size = int(resp.headers.get("content-length") or 0)
                with part_path.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        total_written += len(chunk)

            if total_written <= 0:
                raise RuntimeError("Downloaded file is empty (0 bytes)")
            if total_size > 0 and total_written < total_size:
                raise RuntimeError(f"Incomplete download: {total_written}/{total_size} bytes")

            # Basic PE header sanity check ("MZ") for Windows .exe
            with part_path.open("rb") as fh:
                magic = fh.read(2)
            if magic != b"MZ":
                raise RuntimeError(f"Downloaded file is not a valid Windows executable (magic={magic!r})")

            os.replace(part_path, dest)
            return total_written
    except Exception:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise


def download_torrserver(
    dest: Path | None = None,
    proxy_url: str | None = None,
    force: bool = False,
) -> Path:
    """Ensure TorrServer.exe exists at dest. Tries direct GitHub first, then local proxy."""
    target = Path(dest) if dest is not None else DEFAULT_DEST
    if not force and target.exists() and target.stat().st_size > 0:
        size_mb = target.stat().st_size / (1024 * 1024)
        print(f"[TorrServer] Already present, skipping download: {target} ({size_mb:.2f} MB)")
        return target

    resolved_proxy = (
        proxy_url if proxy_url is not None else (config_manager.config.proxy_url or "").strip()
    )

    attempts: list[str | None] = [None]
    if resolved_proxy:
        attempts.append(resolved_proxy)

    last_error: Exception | None = None
    for proxy in attempts:
        try:
            written = _stream_download(GITHUB_LATEST_API, target, proxy=proxy)
            size_mb = written / (1024 * 1024)
            print(f"[TorrServer] Downloaded successfully: {target} ({size_mb:.2f} MB)")
            return target
        except Exception as exc:
            last_error = exc
            mode = f"proxy ({proxy})" if proxy else "direct"
            print(f"[TorrServer] {mode} attempt failed: {exc}", file=sys.stderr)

    raise RuntimeError(f"Failed to download TorrServer.exe: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download TorrServer Windows amd64 binary")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Destination executable path")
    parser.add_argument("--proxy", type=str, default=None, help="Override fallback HTTP proxy URL")
    parser.add_argument("--force", action="store_true", help="Re-download even if file already exists")
    args = parser.parse_args()

    try:
        download_torrserver(dest=args.dest, proxy_url=args.proxy, force=args.force)
        return 0
    except Exception as exc:
        print(f"[TorrServer] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
