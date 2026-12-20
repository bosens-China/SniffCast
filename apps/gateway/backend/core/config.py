"""Configuration management, gateway logging setup, and physical LAN IP auto-detection."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from backend.core.process import CREATE_NO_WINDOW
from backend.core.storage import DATA_DIR, read_json, write_json_atomic

CONFIG_FILE = DATA_DIR / "config.json"
LOG_FILE = DATA_DIR / "logs" / "sniffcast.log"


def configure_gateway_logging() -> Path:
    """Install rotating file + console handlers once and return the log file path."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    if not any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
        file_handler = RotatingFileHandler(
            LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(log_fmt)
        root_logger.addHandler(file_handler)
    daemon_mode = os.getenv("SNIFFCAST_DAEMON_MODE", "").strip() == "1"
    if (
        not daemon_mode
        and sys.stderr is not None
        and not any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
            for h in root_logger.handlers
        )
    ):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(log_fmt)
        root_logger.addHandler(stream_handler)
    return LOG_FILE

VIRTUAL_IFACE_KEYWORDS = (
    "tun",
    "tap",
    "cfw",
    "clash",
    "mihomo",
    "vethernet",
    "hyper-v",
    "wsl",
    "vmware",
    "virtualbox",
    "vbox",
    "docker",
    "zerotier",
    "tailscale",
    "wireguard",
    "wg",
    "loopback",
    "bluetooth",
    "蓝牙",
)


def _is_virtual_iface_name(name: str) -> bool:
    lower = name.lower()
    return any(kw in lower for kw in VIRTUAL_IFACE_KEYWORDS)


def _ip_priority(ip_str: str, iface_name: str = "") -> tuple[int, int]:
    """Lower tuple = higher priority for choosing the physical LAN IP."""
    try:
        ip = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return (99, 99)

    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return (90, 90)

    is_virtual = _is_virtual_iface_name(iface_name)
    # Clash/Mihomo TUN typically uses 198.18.0.0/15 or 172.19.0.0/16
    if ip in ipaddress.IPv4Network("198.18.0.0/15") or ip in ipaddress.IPv4Network("172.19.0.0/16"):
        is_virtual = True

    iface_lower = iface_name.lower()
    prefer_bonus = 0
    if any(k in iface_lower for k in ("wlan", "wi-fi", "wifi", "ethernet", "以太网")):
        prefer_bonus = -1

    # Standard home router subnets
    if ip in ipaddress.IPv4Network("192.168.0.0/16"):
        net_rank = 1
    elif ip in ipaddress.IPv4Network("10.0.0.0/8"):
        net_rank = 2
    elif ip in ipaddress.IPv4Network("172.16.0.0/12"):
        net_rank = 3
    else:
        net_rank = 4

    return (10 if is_virtual else 0, net_rank + prefer_bonus)


def list_ipv4_candidates() -> list[dict[str, Any]]:
    """Return IPv4 interface candidates sorted from most likely physical LAN to virtual."""
    candidates: list[dict[str, Any]] = []
    seen_ips: set[str] = set()

    if platform.system() == "Windows":
        try:
            ps_cmd = (
                "Get-NetIPAddress -AddressFamily IPv4 | "
                "Where-Object { $_.IPAddress -ne '127.0.0.1' -and $_.AddressState -eq 'Preferred' } | "
                "Select-Object InterfaceAlias, IPAddress | ConvertTo-Json -Compress"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = json.loads(proc.stdout)
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw:
                    ip = str(item.get("IPAddress", "")).strip()
                    iface = str(item.get("InterfaceAlias", "")).strip()
                    if ip and ip not in seen_ips:
                        seen_ips.add(ip)
                        candidates.append(
                            {
                                "ip": ip,
                                "interface": iface,
                                "virtual": _is_virtual_iface_name(iface)
                                or ip.startswith("172.19.")
                                or ip.startswith("198.18.")
                                or ip.startswith("169.254."),
                                "priority": _ip_priority(ip, iface),
                            }
                        )
        except Exception:
            pass

    if not candidates:
        # Cross-platform fallback via hostname & UDP probe
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = str(info[4][0])
                if ip and ip != "127.0.0.1" and ip not in seen_ips:
                    seen_ips.add(ip)
                    candidates.append(
                        {
                            "ip": ip,
                            "interface": "unknown",
                            "virtual": ip.startswith("172.19.") or ip.startswith("169.254."),
                            "priority": _ip_priority(ip, ""),
                        }
                    )
        except Exception:
            pass

        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.168.1.1", 80))
                ip = s.getsockname()[0]
                if ip and ip != "127.0.0.1" and ip not in seen_ips:
                    seen_ips.add(ip)
                    candidates.append(
                        {
                            "ip": ip,
                            "interface": "route-probe",
                            "virtual": False,
                            "priority": _ip_priority(ip, ""),
                        }
                    )
        except Exception:
            pass

    candidates.sort(key=lambda c: c["priority"])
    for c in candidates:
        c.pop("priority", None)
    return candidates


def detect_lan_ip() -> str:
    """Detect the best physical LAN IPv4 address for TV & mobile access."""
    env_ip = os.getenv("SNIFFCAST_LAN_IP", "").strip()
    if env_ip:
        return env_ip

    candidates = list_ipv4_candidates()
    for c in candidates:
        if not c["virtual"] and not c["ip"].startswith("169.254."):
            return c["ip"]
    if candidates:
        return candidates[0]["ip"]
    return "127.0.0.1"


# Windows interface discovery launches PowerShell. Keep it off the playback
# poll path after initial discovery and share a single refresh between callers.
_lan_cache: tuple[str, float] | None = None
_lan_refresh: asyncio.Task | None = None


def _refresh_lan_ip() -> str:
    global _lan_cache
    address = detect_lan_ip()
    _lan_cache = address, time.monotonic()
    return address


def _cached_lan_ip() -> str:
    global _lan_refresh
    env_ip = os.getenv("SNIFFCAST_LAN_IP", "").strip()
    if env_ip:
        return env_ip
    if platform.system() != "Windows":
        return detect_lan_ip()
    if _lan_cache is None:
        return _refresh_lan_ip()
    address, checked = _lan_cache
    if time.monotonic() - checked >= 15 and (_lan_refresh is None or _lan_refresh.done()):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return _refresh_lan_ip()
        _lan_refresh = loop.create_task(asyncio.to_thread(_refresh_lan_ip))
    return address


def resolve_env_port(default_port: int = 8000) -> int:
    """Parse `SNIFFCAST_PORT` safely, falling back to `default_port` when unset or invalid."""
    raw = os.getenv("SNIFFCAST_PORT", "").strip()
    if not raw:
        return default_port
    try:
        port = int(raw)
    except ValueError:
        return default_port
    return port if 1 <= port <= 65535 else default_port


class AppConfig(BaseModel):
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)
    lan_ip: str = Field(default="")
    proxy_url: str = Field(default="")
    preferred_device_keywords: list[str] = Field(
        default_factory=lambda: [
            "TV",
            "电视",
            "客厅",
            "Sony",
            "BRAVIA",
            "LG",
            "Samsung",
            "TCL",
            "FFALCON",
            "Hisense",
            "海信",
            "Xiaomi",
            "小米",
            "Skyworth",
            "创维",
            "Kodi",
        ]
    )
    torrserver_port: int = Field(default=8090)
    torrserver_cache_mb: int = Field(default=1024)
    ssdp_timeout: int = Field(default=4)
    poll_interval_sec: float = Field(default=1.0)
    catalog_4kvm_url: str = Field(default="https://www.4kvm.net")
    catalog_cilixiong_url: str = Field(default="https://www.cilixiong.org")

    def resolved_lan_ip(self) -> str:
        if self.lan_ip and re.match(r"^\d{1,3}(\.\d{1,3}){3}$", self.lan_ip.strip()):
            return self.lan_ip.strip()
        return _cached_lan_ip()

    def resolved_port(self) -> int:
        return resolve_env_port(self.port)

    def base_url(self) -> str:
        return f"http://{self.resolved_lan_ip()}:{self.resolved_port()}"


class ConfigManager:
    def __init__(self) -> None:
        self._config = self._load()

    def _load(self) -> AppConfig:
        data = read_json(CONFIG_FILE, None)
        if isinstance(data, dict):
            try:
                return AppConfig(**data)
            except Exception:
                pass
        cfg = AppConfig()
        self._save(cfg)
        return cfg

    def _save(self, cfg: AppConfig) -> None:
        write_json_atomic(CONFIG_FILE, cfg.model_dump())

    @property
    def config(self) -> AppConfig:
        return self._config

    def update(self, patch: dict[str, Any]) -> AppConfig:
        current = self._config.model_dump()
        for k, v in patch.items():
            if k in current and v is not None:
                current[k] = v
        self._config = AppConfig(**current)
        self._save(self._config)
        return self._config


config_manager = ConfigManager()
