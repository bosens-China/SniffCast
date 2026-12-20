"""CLI entrypoint for managing the SniffCast Windows background service and logs."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def _prepare_gateway_import() -> None:
    gateway_dir = Path(__file__).resolve().parents[1]
    gateway_str = str(gateway_dir)
    os.chdir(gateway_dir)
    if gateway_str not in sys.path:
        sys.path.insert(0, gateway_str)


def _configure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sniffcast-service",
        description="管理 SniffCast Windows 本地后台常驻网关、开机自动恢复与运行日志。",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install", help="注册 Windows 登录自启计划任务并立即在后台启动网关")
    sub.add_parser("uninstall", help="停止后台网关并移除 Windows 开机自启计划任务")
    sub.add_parser("start", help="在后台无窗口启动网关")
    sub.add_parser("stop", help="优雅停止后台网关（保留开机自启配置）")
    sub.add_parser("restart", help="重启后台网关以加载最新后端代码")
    sub.add_parser("status", help="查看后台运行状态、开机自启状态与局域网 H5 地址")

    logs_parser = sub.add_parser("logs", help="查看或实时追踪网关运行日志")
    logs_parser.add_argument(
        "-n",
        "--lines",
        type=int,
        default=100,
        help="输出末尾日志行数（默认 100）",
    )
    logs_parser.add_argument(
        "-f",
        "--follow",
        action="store_true",
        help="持续实时追踪新增日志输出（Ctrl+C 退出）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_console()
    _prepare_gateway_import()
    from backend.service.manager import ServiceManager

    args = build_parser().parse_args(argv)
    manager = ServiceManager()
    cmd = str(args.command)
    try:
        if cmd == "install":
            return manager.install()
        if cmd == "uninstall":
            return manager.uninstall()
        if cmd == "start":
            return manager.start()
        if cmd == "stop":
            return manager.stop()
        if cmd == "restart":
            return manager.restart()
        if cmd == "status":
            return manager.status()
        if cmd == "logs":
            return manager.logs(lines=max(1, int(args.lines)), follow=bool(args.follow))
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        sys.stderr.write(f"[SniffCast] {exc}\n")
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
