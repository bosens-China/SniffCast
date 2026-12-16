"""Cross-platform development entrypoint for SniffCast Gateway (API-only dev mode)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn


def main() -> None:
    gateway_dir = Path(__file__).resolve().parents[1]
    gateway_str = str(gateway_dir)
    os.chdir(gateway_dir)
    if gateway_str not in sys.path:
        sys.path.insert(0, gateway_str)
    existing_pypath = os.environ.get("PYTHONPATH", "")
    pypath_parts = [p for p in existing_pypath.split(os.pathsep) if p]
    if gateway_str not in pypath_parts:
        os.environ["PYTHONPATH"] = os.pathsep.join([gateway_str, *pypath_parts])
    os.environ.setdefault("SNIFFCAST_DEV_MODE", "1")
    uvicorn.run(
        "backend.main:app",
        host=os.getenv("SNIFFCAST_HOST", "0.0.0.0"),
        port=int(os.getenv("SNIFFCAST_PORT", "8000")),
        reload=True,
        reload_excludes=["static/*", "data/*", "bin/*"],
    )


if __name__ == "__main__":
    main()
