"""Single-flight auto-discovery mixin, known-device fast probe, and payload builder."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any, Iterable

from async_upnp_client.profiles.dlna import DmrDevice

from backend.core.config import config_manager
from backend.core.storage import state_store
from backend.dlna.discovery import InspectFn, collect_ssdp_locations, is_saved_manual
from backend.dlna.models import DevicePlaybackSession, DiscoveredDevice

logger = logging.getLogger("sniffcast.dlna")

AUTO_SCAN_CONNECTED_COOLDOWN_SEC = 15.0
AUTO_SCAN_EMPTY_COOLDOWN_SEC = 3.0
KNOWN_PROBE_TIMEOUT_SEC = 1.5
FULL_INSPECT_TIMEOUT_SEC = 6.0


def build_devices_payload(
    ctrl: Any,
    devices: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    resolved = ctrl.list_devices() if devices is None else devices
    status = ctrl.get_status()
    return {
        "devices": resolved,
        "selected": status["device"],
        "connected": status["connected"],
        "locked_single_device": len(resolved) == 1,
    }


def collect_known_locations(selected_location: str | None = None) -> list[str]:
    """Return ordered, deduplicated known device XML locations for fast probing."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(raw: Any) -> None:
        loc = str(raw or "").strip()
        if loc and loc not in seen:
            seen.add(loc)
            ordered.append(loc)

    _add(selected_location)
    last = state_store.get_last_device()
    if isinstance(last, dict):
        _add(last.get("location"))
    for saved in state_store.list_saved_devices():
        if isinstance(saved, dict):
            _add(saved.get("location"))
    return ordered


async def probe_locations(
    inspect_fn: InspectFn,
    locations: Iterable[str],
    *,
    timeout: float = FULL_INSPECT_TIMEOUT_SEC,
) -> tuple[dict[str, DiscoveredDevice], dict[str, DmrDevice]]:
    """Concurrently inspect UPnP device locations and collect reachable MediaRenderers."""
    targets = list(locations)
    if not targets:
        return {}, {}

    async def _probe_one(loc: str) -> tuple[DiscoveredDevice, DmrDevice] | None:
        try:
            return await asyncio.wait_for(inspect_fn(loc), timeout=timeout)
        except Exception:
            return None

    inspected = await asyncio.gather(*(_probe_one(loc) for loc in targets))
    found: dict[str, DiscoveredDevice] = {}
    dmr_map: dict[str, DmrDevice] = {}
    for item in inspected:
        if isinstance(item, tuple):
            info, dmr = item
            if is_saved_manual(info.location, info.udn):
                info.manual = True
            found[info.location] = info
            dmr_map[info.location] = dmr
    return found, dmr_map


def pick_auto_select_device(
    ordered: list[DiscoveredDevice],
) -> DiscoveredDevice | None:
    """Choose a device to auto-activate after discovery.

    - Single discovered device: always select it.
    - Multiple devices: prefer a previously connected `last_device` (by UDN or location).
    - Multiple unfamiliar devices: return None so the user explicitly chooses instead of
      blind-casting to the wrong TV.
    """
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0]

    last = state_store.get_last_device()
    if isinstance(last, dict):
        last_loc = str(last.get("location") or "").strip()
        last_udn = str(last.get("udn") or "").strip()
        for dev in ordered:
            if (last_udn and dev.udn == last_udn) or (last_loc and dev.location == last_loc):
                return dev

    return None


class DLNADiscoveryMixin:
    """Single-flight SSDP discovery, known-device fast probe, and background refresh."""

    if TYPE_CHECKING:
        _devices: dict[str, DiscoveredDevice]
        _selected_location: str | None
        _discover_task: asyncio.Task[list[dict[str, Any]]] | None
        _discover_is_full: bool
        _bg_ssdp_task: asyncio.Task[Any] | None
        _last_scan_at: float

        @property
        def _dmr(self) -> DmrDevice | None: ...

        @property
        def _selected_info(self) -> DiscoveredDevice | None: ...

        def _current_session(self) -> DevicePlaybackSession: ...

        def _get_search_fn(self) -> Any: ...

        def list_devices(self) -> list[dict[str, Any]]: ...

        @staticmethod
        def _ordered(devices: Iterable[DiscoveredDevice]) -> list[DiscoveredDevice]: ...

        async def _inspect_location(
            self, location: str
        ) -> tuple[DiscoveredDevice, DmrDevice] | None: ...

        def _ensure_session_entry(
            self, info: DiscoveredDevice, dmr: DmrDevice
        ) -> DevicePlaybackSession: ...

        async def _activate_device(self, info: DiscoveredDevice, dmr: DmrDevice) -> None: ...

        async def _broadcast_devices(self) -> None: ...

        async def _broadcast_status(self, force: bool = False) -> None: ...

    def _has_live_dmr(self) -> bool:
        return self._dmr is not None and self._current_session().connected

    def _cancel_background_ssdp(self) -> None:
        bg = self._bg_ssdp_task
        self._bg_ssdp_task = None
        if bg is not None and not bg.done():
            bg.cancel()

    async def discover(
        self,
        timeout: int | None = None,
        auto_select: bool = True,
        *,
        auto: bool = False,
    ) -> list[dict[str, Any]]:
        if auto and self._last_scan_at > 0:
            elapsed = time.monotonic() - self._last_scan_at
            cooldown = (
                AUTO_SCAN_CONNECTED_COOLDOWN_SEC
                if self._has_live_dmr()
                else AUTO_SCAN_EMPTY_COOLDOWN_SEC
            )
            if elapsed < cooldown:
                return self.list_devices()

        while True:
            existing = self._discover_task
            if existing is None or existing.done():
                break
            if auto or self._discover_is_full:
                return await asyncio.shield(existing)
            try:
                await asyncio.shield(existing)
            except Exception:
                pass

        if not auto:
            self._cancel_background_ssdp()

        task = asyncio.create_task(
            self._run_discover(timeout=timeout, auto_select=auto_select, auto=auto),
            name="dlna-discover",
        )
        self._discover_task = task
        self._discover_is_full = not auto

        def _on_discover_done(done_task: asyncio.Task[list[dict[str, Any]]]) -> None:
            if self._discover_task is done_task:
                self._discover_task = None
                self._discover_is_full = False
            if done_task.cancelled():
                return
            try:
                exc = done_task.exception()
            except Exception:
                return
            if exc is not None:
                logger.warning("DLNA discovery task failed: %s", exc)

        task.add_done_callback(_on_discover_done)
        return await asyncio.shield(task)

    def _schedule_background_ssdp(self, timeout: int | None) -> None:
        if self._bg_ssdp_task is not None and not self._bg_ssdp_task.done():
            return

        async def _bg() -> None:
            try:
                await self._run_full_ssdp(
                    timeout=timeout,
                    auto_select=True,
                    merge_existing=True,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Background SSDP refresh warning: %s", exc)

        bg_task = asyncio.create_task(_bg(), name="dlna-bg-ssdp")
        self._bg_ssdp_task = bg_task

        def _on_bg_done(done_task: asyncio.Task[Any]) -> None:
            if self._bg_ssdp_task is done_task:
                self._bg_ssdp_task = None

        bg_task.add_done_callback(_on_bg_done)

    async def _run_discover(
        self,
        *,
        timeout: int | None,
        auto_select: bool,
        auto: bool,
    ) -> list[dict[str, Any]]:
        if auto and not self._has_live_dmr():
            known = collect_known_locations(self._selected_location)
            if known:
                found, dmr_map = await probe_locations(
                    self._inspect_location, known, timeout=KNOWN_PROBE_TIMEOUT_SEC
                )
                if found:
                    has_live_dmr = self._has_live_dmr()
                    for info in found.values():
                        self._devices[info.location] = info
                        self._ensure_session_entry(info, dmr_map[info.location])
                    ordered = self._ordered(self._devices.values())
                    activated = False
                    if auto_select and not has_live_dmr:
                        chosen = pick_auto_select_device(ordered)
                        if chosen is not None and chosen.location in dmr_map:
                            await self._activate_device(chosen, dmr_map[chosen.location])
                            activated = True
                    self._last_scan_at = time.monotonic()
                    if not activated:
                        await self._broadcast_devices()
                        await self._broadcast_status(force=True)
                    self._schedule_background_ssdp(timeout)
                    return [d.to_dict() for d in ordered]
        return await self._run_full_ssdp(
            timeout=timeout,
            auto_select=auto_select,
            merge_existing=False,
        )

    async def _run_full_ssdp(
        self,
        *,
        timeout: int | None,
        auto_select: bool,
        merge_existing: bool = False,
    ) -> list[dict[str, Any]]:
        lan_ip = config_manager.config.resolved_lan_ip()
        search_timeout = timeout or config_manager.config.ssdp_timeout
        locations = await collect_ssdp_locations(
            self._get_search_fn(),
            lan_ip,
            search_timeout,
            self._selected_info.location if self._selected_info else None,
        )
        found, dmr_map = await probe_locations(self._inspect_location, sorted(locations))
        has_live_dmr = self._has_live_dmr()
        for info in found.values():
            self._ensure_session_entry(info, dmr_map[info.location])

        if merge_existing:
            self._devices.update(found)
        else:
            merged = dict(found)
            selected = self._selected_info
            if has_live_dmr and selected is not None and selected.location not in merged:
                merged[selected.location] = selected
            self._devices = merged

        ordered = self._ordered(self._devices.values())
        activated = False
        if auto_select and not has_live_dmr and ordered:
            chosen = pick_auto_select_device(ordered)
            if chosen is not None and chosen.location in dmr_map:
                await self._activate_device(chosen, dmr_map[chosen.location])
                activated = True
        self._last_scan_at = time.monotonic()
        if not activated:
            await self._broadcast_devices()
            await self._broadcast_status(force=True)
        return [d.to_dict() for d in ordered]
