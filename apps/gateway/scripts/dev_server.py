"""Cross-platform development entrypoint for SniffCast Gateway."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn


def main() -> None:
    gateway_dir = Path(__file__).resolve().parents[1]
    os.chdir(gateway_dir)
    os.environ.setdefault("SNIFFCAST_DEV_REMOTE_URL", "http://127.0.0.1:5173")
    uvicorn.run(
        "backend.main:app",
        host=os.getenv("SNIFFCAST_HOST", "0.0.0.0"),
        port=int(os.getenv("SNIFFCAST_PORT", "8000")),
        reload=True,
        reload_excludes=["static/*", "data/*", "bin/*"],
    )


if __name__ == "__main__":
    main()
