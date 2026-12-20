"""DLNA SSDP discovery, location probing, and protocol capability parsing."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from async_upnp_client.client_factory import UpnpFactory
from async_upnp_client.profiles.dlna import DmrDevice
from async_upnp_client.utils import CaseInsensitiveDict

from backend.core.config import config_manager
from backend.dlna.models import (
    COMMON_DLNA_ENDPOINTS,
    IPV4_HOST_RE,
    SEARCH_TARGETS,
    DiscoveredDevice,
)
from backend.core.storage import state_store

logger = logging.getLogger("sniffcast.dlna")

InspectFn = Callable[[str], Awaitable[tuple[DiscoveredDevice, DmrDevice] | None]]


def is_saved_manual(location: str, udn: str) -> bool:
    for item in state_store.list_saved_devices():
        if (location and item.get("location") == location) or (
            udn and item.get("udn") == udn
        ):
            return True
    return False


def is_preferred_device(name: str, model: str, manufacturer: str) -> bool:
    haystack = f"{name} {model} {manufacturer}".lower()
    return any(
        kw.lower() in haystack
        for kw in config_manager.config.preferred_device_keywords
    )


async def inspect_upnp_location(
    factory: UpnpFactory,
    location: str,
) -> tuple[DiscoveredDevice, DmrDevice] | None:
    try:
        upnp_device = await factory.async_create_device(location)
    except Exception as exc:
        logger.debug("Skipping non-device or unreachable location %s: %s", location, exc)
        return None

    dmr = DmrDevice(upnp_device, event_handler=None)
    has_avt = any("AVTransport" in st for st in upnp_device.services.keys())
    if not has_avt:
        return None

    has_rc = any("RenderingControl" in st for st in upnp_device.services.keys())
    parsed = urlparse(location)
    name = upnp_device.friendly_name or upnp_device.name or parsed.hostname or "Unknown TV"
    model = upnp_device.model_name or ""
    manufacturer = upnp_device.manufacturer or ""
    udn = upnp_device.udn or location
    info = DiscoveredDevice(
        udn=udn,
        name=name,
        model_name=model,
        manufacturer=manufacturer,
        location=location,
        ip=parsed.hostname or "",
        has_av_transport=has_avt,
        has_rendering_control=has_rc,
        preferred=is_preferred_device(name, model, manufacturer),
        manual=is_saved_manual(location, udn),
    )
    return info, dmr


async def probe_candidates(
    inspect_fn: InspectFn,
    candidates: list[str],
    *,
    timeout: float = 1.5,
) -> tuple[DiscoveredDevice, DmrDevice] | None:
    async def _probe_one(url: str) -> tuple[DiscoveredDevice, DmrDevice] | None:
        try:
            return await asyncio.wait_for(inspect_fn(url), timeout=timeout)
        except Exception:
            return None

    results = await asyncio.gather(*(_probe_one(u) for u in candidates))
    for item in results:
        if isinstance(item, tuple):
            return item
    return None


async def ssdp_find_by_ip(
    search_fn: Callable[..., Awaitable[Any]],
    inspect_fn: InspectFn,
    target_ip: str,
    timeout: int = 2,
) -> tuple[DiscoveredDevice, DmrDevice] | None:
    lan_ip = config_manager.config.resolved_lan_ip()
    matched_locations: set[str] = set()

    async def _on_response(headers: CaseInsensitiveDict) -> None:
        loc = headers.get("location")
        if loc:
            loc_str = str(loc).strip()
            if urlparse(loc_str).hostname == target_ip:
                matched_locations.add(loc_str)

    tasks = [
        search_fn(
            _on_response,
            timeout=timeout,
            search_target=st,
            source=(lan_ip, 0),
        )
        for st in SEARCH_TARGETS
    ]
    await asyncio.gather(*tasks, return_exceptions=True)

    if not matched_locations:
        return None
    return await probe_candidates(inspect_fn, sorted(matched_locations), timeout=2.0)


async def resolve_manual_device_target(
    raw: str,
    existing_devices: dict[str, DiscoveredDevice],
    inspect_fn: InspectFn,
    ssdp_find_fn: Callable[[str, int], Awaitable[tuple[DiscoveredDevice, DmrDevice] | None]],
) -> tuple[DiscoveredDevice, DmrDevice]:
    if not raw:
        raise ValueError("请输入电视 IP 地址或 DLNA 设备描述 XML URL")

    if raw.startswith("http://") or raw.startswith("https://"):
        result = await inspect_fn(raw)
        if result is None:
            raise ValueError(f"无法连接该 DLNA 设备或设备不支持 AVTransport: {raw}")
        return result

    match = IPV4_HOST_RE.match(raw)
    if not match:
        raise ValueError(f"无效的设备地址，请输入电视 IP（如 192.168.31.207）或完整 URL: {raw}")

    ip_str, port_str = match.group(1), match.group(2)
    try:
        ipaddress.IPv4Address(ip_str)
    except ValueError as exc:
        raise ValueError(f"无效的 IPv4 地址: {ip_str}") from exc

    result = None
    if port_str is not None:
        port_num = int(port_str)
        if not (1 <= port_num <= 65535):
            raise ValueError(f"无效的端口号: {port_str}")
        port_candidates = [
            f"http://{ip_str}:{port_num}",
            f"http://{ip_str}:{port_num}/description.xml",
            f"http://{ip_str}:{port_num}/rootDesc.xml",
        ]
        result = await probe_candidates(inspect_fn, port_candidates, timeout=1.5)

    if result is None:
        for dev in list(existing_devices.values()):
            if dev.ip == ip_str:
                result = await inspect_fn(dev.location)
                if result is not None:
                    break

    if result is None:
        common_urls = [tmpl.format(ip=ip_str) for tmpl in COMMON_DLNA_ENDPOINTS]
        result = await probe_candidates(inspect_fn, common_urls, timeout=1.5)

    if result is None:
        result = await ssdp_find_fn(ip_str, 2)

    if result is None:
        raise ValueError(
            f"未在 {raw} 发现可用的 DLNA 投屏设备，请确认电视已开机且在同一局域网，或填写完整设备描述 XML URL"
        )
    return result


async def fetch_protocol_info(
    dmr: DmrDevice,
    info: DiscoveredDevice | None,
) -> dict[str, Any]:
    raw = await dmr.async_get_protocol_info()
    sink_list = list(raw.get("sink", []))
    joined = " ".join(sink_list).lower()

    def _has(*tokens: str) -> bool:
        return any(t in joined for t in tokens)

    summary = {
        "mp4": _has("video/mp4"),
        "mkv": _has("matroska", "video/mkv"),
        "hls_m3u8": _has("mpegurl", "m3u8", "vnd.apple.mpegurl"),
        "mpeg_ts": _has("video/mp2t", "mpeg_ts", "video/vnd.dlna.mpeg-tts"),
        "webm": _has("video/webm"),
        "flv": _has("x-flv", "flv"),
        "hevc_h265": _has("hevc", "h265", "h.265"),
        "vp9": _has("vp9"),
        "av1": _has("av01", "av1"),
        "subtitle_srt": _has("text/srt", "x-subrip", "srt"),
        "subtitle_ass": _has("x-ssa", "x-ass"),
        "subtitle_vtt": _has("text/vtt"),
    }
    return {
        "device": info.to_dict() if info else None,
        "summary": summary,
        "sink_count": len(sink_list),
        "sink": sink_list,
        "source": list(raw.get("source", [])),
    }


def build_status_dict(session_info: DiscoveredDevice | None, session: Any) -> dict[str, Any]:
    dmr = session.dmr
    media = session.media
    media_payload = {
        "url": media.url,
        "upstream_url": media.extra.get("upstream_url") or media.url,
        "title": media.title,
        "source_type": media.source_type,
        "mime_type": media.mime_type,
        "subtitle_url": media.subtitle_url,
    }
    if dmr is None:
        return {
            "connected": False,
            "device": session_info.to_dict() if session_info else None,
            "transport_state": "DISCONNECTED",
            "position": 0.0,
            "duration": 0.0,
            "volume": 0,
            "muted": False,
            "media": media_payload,
            "lan_ip": config_manager.config.resolved_lan_ip(),
            "base_url": config_manager.config.base_url(),
            "error": session.last_error,
        }

    raw_state = session.normalized_transport_state()
    raw_vol = dmr.volume_level
    vol_pct = int(round(float(raw_vol) * 100)) if raw_vol is not None else 0

    return {
        "connected": session.connected,
        "device": session_info.to_dict() if session_info else None,
        "transport_state": raw_state,
        "position": round(session.effective_position(), 1),
        "duration": round(session.effective_duration(), 1),
        "volume": max(0, min(100, vol_pct)),
        "muted": bool(dmr.is_volume_muted) if dmr.is_volume_muted is not None else False,
        "media": media_payload,
        "lan_ip": config_manager.config.resolved_lan_ip(),
        "base_url": config_manager.config.base_url(),
        "error": session.last_error,
    }


def build_snapshot_key(status: dict[str, Any]) -> str:
    sh = status.get("stream_health")
    if isinstance(sh, dict):
        health_key = (
            f"{sh.get('status')}|{sh.get('buffer_pct')}|"
            f"{sh.get('buffer_sec')}|{sh.get('prefetch_paused')}|{sh.get('complete')}|"
            f"{int(float(sh.get('speed_bps') or 0))}|"
            f"{sh.get('reconnects')}|{sh.get('hint')}"
        )
    else:
        health_key = ""

    ms = status.get("magnet_stats")
    if isinstance(ms, dict):
        magnet_key = (
            f"{int(float(ms.get('downloadSpeedBytes') or 0) // 50000)}|"
            f"{ms.get('peers')}|{int(float(ms.get('preloadPercent') or 0))}"
        )
    else:
        magnet_key = ""

    cc = status.get("catalog_context")
    catalog_key = (
        f"{cc.get('series_key')}|{cc.get('episode_url')}|{cc.get('detail_url')}"
        if isinstance(cc, dict)
        else ""
    )

    return (
        f"{status['connected']}|{status['transport_state']}|"
        f"{int(status['position'])}|{int(status['duration'])}|"
        f"{status['volume']}|{status['muted']}|"
        f"{status['media']['url']}|{status['error']}|"
        f"{health_key}|{magnet_key}|{catalog_key}"
    )


async def collect_ssdp_locations(
    async_search_fn: Any,
    lan_ip: str,
    search_timeout: int,
    selected_location: str | None = None,
) -> set[str]:
    """Run SSDP search and merge saved/known device locations."""
    locations: set[str] = set()

    async def _on_response(headers: CaseInsensitiveDict) -> None:
        loc = headers.get("location")
        if loc:
            locations.add(str(loc).strip())

    logger.info("Running SSDP discovery bound to LAN IP %s (timeout=%ss)", lan_ip, search_timeout)
    tasks = [
        async_search_fn(_on_response, timeout=search_timeout, search_target=st, source=(lan_ip, 0))
        for st in SEARCH_TARGETS
    ]
    await asyncio.gather(*tasks, return_exceptions=True)

    if selected_location:
        locations.add(selected_location)
    last = state_store.get_last_device()
    if last and last.get("location"):
        locations.add(last["location"])
    for saved_dev in state_store.list_saved_devices():
        saved_loc = str(saved_dev.get("location", "")).strip()
        if saved_loc:
            locations.add(saved_loc)
    return locations
