"""CLI helper to download the official TorrServer binary for the current OS into apps/gateway/bin/."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.magnet.installer import (  # noqa: E402
    download_torrserver_binary,
    resolve_torrserver_platform,
)

DEFAULT_TARGET = resolve_torrserver_platform()
DEFAULT_DEST = ROOT / "bin" / DEFAULT_TARGET.binary_name


def download_torrserver(
    dest: Path | None = None,
    proxy_url: str | None = None,
    force: bool = False,
) -> Path:
    tgt = resolve_torrserver_platform()
    if not tgt.supported:
        raise RuntimeError(f"Unsupported platform for TorrServer auto-download: {tgt.platform_label}")

    target_path = Path(dest) if dest is not None else (ROOT / "bin" / tgt.binary_name)
    if not force and target_path.exists() and target_path.stat().st_size > 0:
        size_mb = target_path.stat().st_size / (1024 * 1024)
        print(f"[TorrServer] Already present, skipping download: {target_path} ({size_mb:.2f} MB)")
        return target_path

    last_stage = ""

    async def _log_progress(stage: str, _version: str, _downloaded: int, _total: int) -> None:
        nonlocal last_stage
        if stage != last_stage:
            last_stage = stage
            print(f"[TorrServer] {stage}")

    written, tag = asyncio.run(
        download_torrserver_binary(
            target_path,
            target=tgt,
            proxy_url=proxy_url,
            on_progress=_log_progress,
        )
    )
    size_mb = written / (1024 * 1024)
    print(f"[TorrServer] Downloaded {tgt.asset_name} ({tag}): {target_path} ({size_mb:.2f} MB)")
    return target_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Download official TorrServer binary for current OS")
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
