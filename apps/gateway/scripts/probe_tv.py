"""Standalone CLI probe to discover the TV over physical LAN and inspect DLNA capabilities."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.config import config_manager, list_ipv4_candidates  # noqa: E402
from backend.dlna.controller import dlna_controller  # noqa: E402


async def main() -> None:
    print("=== Network Candidates ===")
    for c in list_ipv4_candidates():
        tag = "[VIRTUAL]" if c["virtual"] else "[LAN]    "
        print(f"  {tag} {c['ip']:16s} ({c['interface']})")

    lan_ip = config_manager.config.resolved_lan_ip()
    print(f"\nSelected physical LAN IP: {lan_ip}")
    print("Scanning DLNA MediaRenderers (timeout=5s)...")

    devices = await dlna_controller.discover(timeout=5, auto_select=True)
    if not devices:
        print("\n[!] No DLNA MediaRenderer found.")
        print("    Please confirm:")
        print("    1. The TV is powered on and connected to the same Wi-Fi/router.")
        print("    2. Windows Firewall is not blocking Python UDP/SSDP.")
        return

    print(f"\nFound {len(devices)} MediaRenderer(s):")
    for idx, d in enumerate(devices, 1):
        star = "*" if d["preferred"] else " "
        print(f"  [{idx}]{star} {d['name']} | model={d['model_name']} | mfr={d['manufacturer']}")
        print(f"       ip={d['ip']} | location={d['location']}")

    print("\nQuerying GetProtocolInfo on selected device...")
    try:
        caps = await dlna_controller.get_protocol_info(force_refresh=True)
        print(json.dumps(caps["summary"], ensure_ascii=False, indent=2))
        print(f"Total Sink protocols reported: {caps['sink_count']}")
        for line in caps["sink"][:20]:
            print(f"  - {line}")
        if caps["sink_count"] > 20:
            print(f"  ... ({caps['sink_count'] - 20} more)")
    except Exception as exc:
        print(f"[!] GetProtocolInfo failed: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
