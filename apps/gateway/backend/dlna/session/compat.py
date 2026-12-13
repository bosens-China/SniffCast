"""Backward-compatible single-session property delegation mixin for DLNAController."""

from __future__ import annotations

import asyncio
from typing import Any

from async_upnp_client.profiles.dlna import DmrDevice

from backend.dlna.models import DevicePlaybackSession, DiscoveredDevice, PlaybackMedia


class SessionCompatMixin:
    """Delegates legacy single-device attributes to the currently selected session."""

    def _current_session(self) -> DevicePlaybackSession:  # pragma: no cover - abstract
        raise NotImplementedError

    @property
    def _selected_info(self) -> DiscoveredDevice | None:
        return self._current_session().info

    @_selected_info.setter
    def _selected_info(self, value: DiscoveredDevice | None) -> None:
        self._current_session().info = value

    @property
    def _dmr(self) -> DmrDevice | None:
        return self._current_session().dmr

    @_dmr.setter
    def _dmr(self, value: DmrDevice | None) -> None:
        self._current_session().dmr = value

    @property
    def _media(self) -> PlaybackMedia:
        return self._current_session().media

    @_media.setter
    def _media(self, value: PlaybackMedia) -> None:
        self._current_session().media = value

    @property
    def _resume_task(self) -> asyncio.Task[Any] | None:
        return self._current_session().resume_task

    @_resume_task.setter
    def _resume_task(self, value: asyncio.Task[Any] | None) -> None:
        self._current_session().resume_task = value

    @property
    def resume_failed(self) -> bool:
        return self._current_session().resume_failed

    @resume_failed.setter
    def resume_failed(self, value: bool) -> None:
        self._current_session().resume_failed = value

    @property
    def _play_anchor_monotonic(self) -> float | None:
        return self._current_session().play_anchor_monotonic

    @_play_anchor_monotonic.setter
    def _play_anchor_monotonic(self, value: float | None) -> None:
        self._current_session().play_anchor_monotonic = value

    @property
    def _play_anchor_pos(self) -> float:
        return self._current_session().play_anchor_pos

    @_play_anchor_pos.setter
    def _play_anchor_pos(self, value: float) -> None:
        self._current_session().play_anchor_pos = value

    @property
    def _seek_guard_until(self) -> float:
        return self._current_session().seek_guard_until

    @_seek_guard_until.setter
    def _seek_guard_until(self, value: float) -> None:
        self._current_session().seek_guard_until = value

    @property
    def _seek_guard_target(self) -> float:
        return self._current_session().seek_guard_target

    @_seek_guard_target.setter
    def _seek_guard_target(self, value: float) -> None:
        self._current_session().seek_guard_target = value
