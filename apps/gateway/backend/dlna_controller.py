"""DLNA MediaRenderer discovery, multi-device session management, and playback control."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from async_upnp_client.aiohttp import AiohttpRequester
from async_upnp_client.client_factory import UpnpFactory
from async_upnp_client.profiles.dlna import DmrDevice
from async_upnp_client.search import async_search
from async_upnp_client.utils import CaseInsensitiveDict

from backend.config import config_manager
from backend.dlna_compat import SessionCompatMixin
from backend.dlna_discovery import (
    collect_ssdp_locations,
    fetch_protocol_info,
    inspect_upnp_location,
    is_saved_manual,
    resolve_manual_device_target,
    ssdp_find_by_ip,
)
from backend.dlna_models import (
    COMMON_DLNA_ENDPOINTS,
    MIME_MAP,
    SEARCH_TARGETS,
    DevicePlaybackSession,
    DiscoveredDevice,
    PlaybackMedia,
    StatusListener,
    format_didl_duration as _format_didl_duration,
    guess_mime_type,
    inject_duration_into_didl,
    inject_subtitle_into_didl,
)
from backend.dlna_playback import DLNAPlaybackMixin
from backend.dlna_transport import run_deferred_seek
from backend.storage import state_store

__all__ = [
    "COMMON_DLNA_ENDPOINTS",
    "DLNAController",
    "DevicePlaybackSession",
    "DiscoveredDevice",
    "MIME_MAP",
    "PlaybackMedia",
    "SEARCH_TARGETS",
    "StatusListener",
    "_format_didl_duration",
    "dlna_controller",
    "guess_mime_type",
    "inject_duration_into_didl",
    "inject_subtitle_into_didl",
]

logger = logging.getLogger("sniffcast.dlna")
BeforeCastHook = Callable[[str, str | None], Awaitable[None]]


class DLNAController(SessionCompatMixin, DLNAPlaybackMixin):
    def __init__(self) -> None:
        self._requester = AiohttpRequester(timeout=6)
        self._factory = UpnpFactory(self._requester, non_strict=True)
        self._devices: dict[str, DiscoveredDevice] = {}
        self._sessions: dict[str, DevicePlaybackSession] = {}
        self._selected_location: str | None = None
        self._fallback_session = DevicePlaybackSession()

        self._lock = asyncio.Lock()
        self._poll_task: asyncio.Task[None] | None = None
        self._listeners: set[StatusListener] = set()
        self._before_cast_hook: BeforeCastHook | None = None
        self._status_enricher: Callable[[dict[str, Any]], dict[str, Any]] | None = None
        self._last_snapshot_key: str = ""

    def _current_session(self) -> DevicePlaybackSession:
        if self._selected_location and self._selected_location in self._sessions:
            return self._sessions[self._selected_location]
        return self._fallback_session

    def set_before_cast_hook(self, hook: BeforeCastHook | None) -> None:
        self._before_cast_hook = hook

    def set_status_enricher(
        self,
        enricher: Callable[[dict[str, Any]], dict[str, Any]] | None,
    ) -> None:
        self._status_enricher = enricher

    def add_listener(self, listener: StatusListener) -> None:
        self._listeners.add(listener)

    def remove_listener(self, listener: StatusListener) -> None:
        self._listeners.discard(listener)

    def has_other_device_with_source_type(
        self,
        source_type: str,
        exclude_location: str | None = None,
    ) -> bool:
        for loc, session in self._sessions.items():
            if exclude_location and loc == exclude_location:
                continue
            if (
                session.dmr is not None
                and session.media.url
                and session.media.source_type == source_type
                and session.normalized_transport_state()
                not in ("STOPPED", "NO_MEDIA_PRESENT", "DISCONNECTED")
            ):
                return True
        return False

    def is_resume_failed(self, device_target: str | None = None) -> bool:
        session = self._find_session_sync(device_target)
        return bool(session and session.resume_failed)

    async def start(self) -> None:
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = asyncio.create_task(self._poll_loop(), name="dlna-poll")
        saved = state_store.list_saved_devices()
        last = state_store.get_last_device()
        restored = False
        if last and last.get("location"):
            try:
                await self.connect_location(last["location"])
                restored = True
            except Exception as exc:
                logger.warning("Could not restore cached TV at %s: %s", last["location"], exc)
        if saved:
            await self._probe_saved_devices(saved, auto_select=not restored)
            if self._dmr is not None:
                restored = True
        if not restored:
            asyncio.create_task(self._startup_discover(), name="dlna-startup-discover")

    async def _probe_saved_devices(
        self, saved_devices: list[dict[str, Any]], *, auto_select: bool = False
    ) -> None:
        locations = [
            str(d["location"]).strip()
            for d in saved_devices
            if isinstance(d, dict) and d.get("location")
        ]
        if not locations:
            return

        async def _safe_probe(loc: str) -> tuple[DiscoveredDevice, DmrDevice] | None:
            try:
                return await asyncio.wait_for(self._inspect_location(loc), timeout=2.0)
            except Exception:
                return None

        results = await asyncio.gather(*(_safe_probe(loc) for loc in locations))
        first_candidate: tuple[DiscoveredDevice, DmrDevice] | None = None
        for item in results:
            if isinstance(item, tuple):
                info, dmr = item
                info.manual = True
                self._devices[info.location] = info
                self._ensure_session_entry(info, dmr)
                if first_candidate is None:
                    first_candidate = (info, dmr)
        if auto_select and self._dmr is None and first_candidate is not None:
            await self._activate_device(*first_candidate)

    async def _startup_discover(self) -> None:
        try:
            devices = await self.discover(auto_select=True)
            logger.info("Startup SSDP discovered %d MediaRenderer(s)", len(devices))
        except Exception as exc:
            logger.warning("Startup SSDP discovery error: %s", exc)

    async def stop(self) -> None:
        self._fallback_session.cancel_resume()
        for session in self._sessions.values():
            session.cancel_resume()
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass

    async def _inspect_location(self, location: str) -> tuple[DiscoveredDevice, DmrDevice] | None:
        return await inspect_upnp_location(self._factory, location)

    async def _ssdp_find_by_ip(
        self, target_ip: str, timeout: int = 2
    ) -> tuple[DiscoveredDevice, DmrDevice] | None:
        return await ssdp_find_by_ip(async_search, self._inspect_location, target_ip, timeout=timeout)

    def _ensure_session_entry(self, info: DiscoveredDevice, dmr: DmrDevice) -> DevicePlaybackSession:
        existing = self._sessions.get(info.location)
        if existing is not None:
            existing.info = info
            existing.dmr = dmr
            existing.connected = True
            existing.last_error = None
            return existing
        session = DevicePlaybackSession(info=info, dmr=dmr, connected=True)
        self._sessions[info.location] = session
        return session

    async def discover(self, timeout: int | None = None, auto_select: bool = True) -> list[dict[str, Any]]:
        lan_ip = config_manager.config.resolved_lan_ip()
        search_timeout = timeout or config_manager.config.ssdp_timeout
        locations = await collect_ssdp_locations(
            async_search,
            lan_ip,
            search_timeout,
            self._selected_info.location if self._selected_info else None,
        )

        inspected = await asyncio.gather(
            *(self._inspect_location(loc) for loc in sorted(locations)),
            return_exceptions=True,
        )
        found: dict[str, DiscoveredDevice] = {}
        dmr_map: dict[str, DmrDevice] = {}
        for item in inspected:
            if isinstance(item, tuple):
                info, dmr = item
                if is_saved_manual(info.location, info.udn):
                    info.manual = True
                found[info.location] = info
                dmr_map[info.location] = dmr
                self._ensure_session_entry(info, dmr)

        self._devices = found
        ordered = sorted(found.values(), key=lambda d: (not d.preferred, d.name.lower()))
        if auto_select and self._dmr is None and ordered:
            await self._activate_device(ordered[0], dmr_map[ordered[0].location])
        await self._broadcast_status(force=True)
        return [d.to_dict() for d in ordered]

    async def _activate_device(self, info: DiscoveredDevice, dmr: DmrDevice) -> None:
        async with self._lock:
            session = self._ensure_session_entry(info, dmr)
            session.protocol_info = None
            self._selected_location = info.location
            state_store.save_last_device(info.to_dict())
        try:
            await dmr.async_update(do_ping=True)
            session.last_poll_ok = time.time()
        except Exception as exc:
            logger.warning("Initial update failed for %s: %s", info.name, exc)
        try:
            await self.get_protocol_info(force_refresh=True, device_target=info.location)
        except Exception:
            pass
        await self._broadcast_status(force=True)

    async def connect_location(self, location: str) -> dict[str, Any]:
        result = await self._inspect_location(location)
        if result is None:
            raise ValueError(f"无法连接该 DLNA 设备或设备不支持 AVTransport: {location}")
        info, dmr = result
        if is_saved_manual(info.location, info.udn):
            info.manual = True
        self._devices[info.location] = info
        await self._activate_device(info, dmr)
        return info.to_dict()

    async def add_device(self, target: str) -> dict[str, Any]:
        info, dmr = await resolve_manual_device_target(
            target.strip(), self._devices, self._inspect_location, self._ssdp_find_by_ip
        )
        info.manual = True
        self._devices[info.location] = info
        state_store.upsert_saved_device(info.to_dict())
        await self._activate_device(info, dmr)
        return info.to_dict()

    async def remove_device(self, target: str) -> bool:
        clean = target.strip()
        if not clean:
            return False
        removed_saved = state_store.remove_saved_device(clean)
        removed_keys = [
            loc for loc, dev in self._devices.items() if dev.location == clean or dev.udn == clean
        ]
        for loc in removed_keys:
            self._devices.pop(loc, None)
            removed_session = self._sessions.pop(loc, None)
            if removed_session is not None:
                removed_session.cancel_resume()
        if not removed_saved and not removed_keys:
            return False

        was_selected = self._selected_location is not None and (
            self._selected_location in removed_keys
            or (
                self._selected_info is not None
                and (self._selected_info.location == clean or self._selected_info.udn == clean)
            )
        )
        if was_selected:
            async with self._lock:
                self._selected_location = None
                state_store.clear_last_device()
            for rem in self.list_devices():
                try:
                    await self.connect_location(rem["location"])
                    break
                except Exception:
                    pass
            await self._broadcast_status(force=True)
        return True

    async def select_device(self, location_or_udn: str) -> dict[str, Any]:
        for dev in self._devices.values():
            if dev.location == location_or_udn or dev.udn == location_or_udn:
                return await self.connect_location(dev.location)
        if location_or_udn.startswith(("http://", "https://")):
            return await self.connect_location(location_or_udn)
        raise ValueError(f"未找到指定设备: {location_or_udn}")

    def list_devices(self) -> list[dict[str, Any]]:
        ordered = sorted(self._devices.values(), key=lambda d: (not d.preferred, d.name.lower()))
        return [d.to_dict() for d in ordered]

    def _find_session_sync(self, device_target: str | None = None) -> DevicePlaybackSession | None:
        if not device_target or not device_target.strip():
            return self._current_session()
        clean = device_target.strip()
        for session in self._sessions.values():
            if session.info and (session.info.location == clean or session.info.udn == clean):
                return session
        if self._fallback_session.info and (
            self._fallback_session.info.location == clean or self._fallback_session.info.udn == clean
        ):
            return self._fallback_session
        return None

    async def _resolve_session(self, device_target: str | None = None) -> DevicePlaybackSession:
        existing = self._find_session_sync(device_target)
        if existing is not None:
            return existing
        assert device_target is not None
        clean = device_target.strip()
        target_loc = next(
            (d.location for d in self._devices.values() if d.location == clean or d.udn == clean),
            clean if clean.startswith(("http://", "https://")) else None,
        )
        if target_loc is None:
            raise ValueError(f"未找到指定设备: {clean}")
        inspected = await self._inspect_location(target_loc)
        if inspected is None:
            raise ValueError(f"无法连接该 DLNA 设备或设备不支持 AVTransport: {target_loc}")
        info, dmr = inspected
        if is_saved_manual(info.location, info.udn):
            info.manual = True
        self._devices[info.location] = info
        session = self._ensure_session_entry(info, dmr)
        if self._selected_location is None:
            self._selected_location = info.location
        return session

    def _require_dmr(self, session: DevicePlaybackSession | None = None) -> DmrDevice:
        target = session or self._current_session()
        if target.dmr is None:
            raise RuntimeError("尚未连接雷鸟电视，请先点击扫描并选择设备")
        return target.dmr

    async def get_protocol_info(
        self, force_refresh: bool = False, device_target: str | None = None
    ) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        if session.dmr is None:
            raise RuntimeError("尚未连接任何 DLNA 电视设备")
        if session.protocol_info is not None and not force_refresh:
            return session.protocol_info
        session.protocol_info = await fetch_protocol_info(session.dmr, session.info)
        return session.protocol_info

    async def _deferred_seek(
        self, target_sec: float, expected_url: str, session: DevicePlaybackSession | None = None
    ) -> None:
        target = session or self._current_session()
        await run_deferred_seek(
            target,
            target_sec,
            expected_url,
            get_state=(
                self._normalized_transport_state
                if target is self._current_session()
                else target.normalized_transport_state
            ),
            do_seek=lambda sec, dev: self.seek(sec, device_target=dev),
            sleep_fn=asyncio.sleep,
        )


dlna_controller = DLNAController()
