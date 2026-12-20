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

    from backend.core.config import resolve_env_port
    from backend.service.runtime import get_active_service_runtime

    host = os.getenv("SNIFFCAST_HOST", "0.0.0.0").strip() or "0.0.0.0"
    port = resolve_env_port(8000)

    active_bg = get_active_service_runtime()
    if active_bg is not None and active_bg.port == port:
        sys.stderr.write(
            f"[SniffCast] 检测到后台常驻服务正在占用端口 {port}（PID {active_bg.pid}）。\n"
            "[SniffCast] 请先执行 `pnpm run service:stop` 临时停用后台服务，"
            "开发调试结束后再执行 `pnpm run service:start` 恢复常驻。\n"
        )
        raise SystemExit(1)

    os.environ.setdefault("SNIFFCAST_DEV_MODE", "1")
    uvicorn.run(
        "backend.main:app",
        host=host,
        port=port,
        reload=True,
        reload_excludes=["static/*", "data/*", "bin/*"],
    )


if __name__ == "__main__":
    main()
