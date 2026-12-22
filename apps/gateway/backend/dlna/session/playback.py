"""Playback control, casting, and status polling mixin for DLNAController."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from backend.core.config import config_manager
from backend.dlna.discovery import build_snapshot_key, build_status_dict
from backend.dlna.models import DevicePlaybackSession, StatusListener
from backend.dlna.session.transport import (
    control_session_mute,
    control_session_pause,
    control_session_play,
    control_session_seek,
    control_session_stop,
    control_session_volume,
    execute_session_cast,
    normalize_resume_position,
    poll_session_once,
)
from backend.core.storage import state_store

logger = logging.getLogger("sniffcast.dlna")


class DLNAPlaybackMixin:
    """Playback transport commands, status building, and multi-device polling loop."""

    # Attributes provided by DLNAController
    _devices: dict[str, Any]
    _sessions: dict[str, DevicePlaybackSession]
    _listeners: set[StatusListener]
    _before_cast_hook: Any
    _status_enricher: Any
    _last_snapshot_key: str

    def _current_session(self) -> DevicePlaybackSession:  # pragma: no cover
        raise NotImplementedError

    def _find_session_sync(
        self, device_target: str | None = None
    ) -> DevicePlaybackSession | None:  # pragma: no cover
        raise NotImplementedError

    async def _resolve_session(
        self, device_target: str | None = None
    ) -> DevicePlaybackSession:  # pragma: no cover
        raise NotImplementedError

    def _require_dmr(self, session: DevicePlaybackSession | None = None) -> Any:  # pragma: no cover
        raise NotImplementedError

    async def _deferred_seek(
        self, target_sec: float, expected_url: str, session: DevicePlaybackSession | None = None
    ) -> None:  # pragma: no cover
        raise NotImplementedError

    async def cast_url(
        self,
        url: str,
        title: str = "SniffCast Video",
        *,
        mime_type: str | None = None,
        subtitle_url: str | None = None,
        poster_url: str | None = None,
        source_type: str = "direct",
        start_position: float = 0.0,
        virtual_offset: float = 0.0,
        virtual_duration: float | None = None,
        extra: dict[str, Any] | None = None,
        device_target: str | None = None,
    ) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        self._require_dmr(session)
        session.cancel_resume()
        device_loc = session.info.location if session.info else None
        if self._before_cast_hook is not None:
            try:
                await self._before_cast_hook(source_type, device_loc)
            except Exception as exc:
                logger.debug("before_cast_hook warning: %s", exc)

        await execute_session_cast(
            session,
            url,
            title,
            mime_type=mime_type,
            subtitle_url=subtitle_url,
            source_type=source_type,
            virtual_offset=virtual_offset,
            virtual_duration=virtual_duration,
            extra=extra,
        )
        resume_pos = normalize_resume_position(start_position, virtual_duration)
        state_store.upsert_history(
            url=url,
            title=session.media.title,
            source_type=source_type,
            position=resume_pos,
            duration=virtual_duration or 0.0,
            subtitle_url=subtitle_url,
            poster_url=poster_url,
            extra=extra,
        )
        if resume_pos > 0.0:
            session.resume_task = asyncio.create_task(
                self._deferred_seek(resume_pos, expected_url=url, session=session)
            )
        return await self._finish_control(session)

    async def _finish_control(self, session: DevicePlaybackSession) -> dict[str, Any]:
        await self._safe_poll_once(session)
        if session is self._current_session():
            await self._broadcast_status(force=True)
        return self._status_for_session(session)

    async def play(self, device_target: str | None = None) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        await control_session_play(session, self._require_dmr(session))
        return await self._finish_control(session)

    async def pause(self, device_target: str | None = None) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        await control_session_pause(session, self._require_dmr(session))
        return await self._finish_control(session)

    async def stop_playback(self, device_target: str | None = None) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        await control_session_stop(session, self._require_dmr(session))
        return await self._finish_control(session)

    async def seek(self, seconds: float, device_target: str | None = None) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        duration = (
            self._effective_duration()
            if session is self._current_session()
            else session.effective_duration()
        )
        state = (
            self._normalized_transport_state()
            if session is self._current_session()
            else session.normalized_transport_state()
        )
        await control_session_seek(
            session,
            self._require_dmr(session),
            seconds,
            duration=duration,
            transport_state=state,
        )
        return await self._finish_control(session)

    async def seek_relative(
        self, delta_seconds: float, device_target: str | None = None
    ) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        return await self.seek(
            session.effective_position() + delta_seconds,
            device_target=device_target,
        )

    async def set_volume(
        self, volume_percent: int, device_target: str | None = None
    ) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        await control_session_volume(session, self._require_dmr(session), volume_percent)
        return await self._finish_control(session)

    async def set_mute(self, muted: bool, device_target: str | None = None) -> dict[str, Any]:
        session = await self._resolve_session(device_target)
        await control_session_mute(session, self._require_dmr(session), muted)
        return await self._finish_control(session)

    def active_local_tokens(self) -> set[str]:
        return {
            session.media.url.partition("/media/local/")[2].split("/", 1)[0]
            for session in (self._current_session(), *self._sessions.values())
            if session.media.source_type in ("library", "upload") and session.media.url
            and session.normalized_transport_state() in ("PLAYING", "PAUSED", "PAUSED_PLAYBACK", "TRANSITIONING")
        }

    def _normalized_transport_state(self) -> str:
        return self._current_session().normalized_transport_state()

    def _effective_position(self) -> float:
        return self._current_session().effective_position()

    def _effective_duration(self) -> float:
        return self._current_session().effective_duration()

    def _status_for_session(self, session: DevicePlaybackSession) -> dict[str, Any]:
        if session is self._current_session():
            return self.get_status()
        return build_status_dict(session.info, session)

    def get_status(self, device_target: str | None = None) -> dict[str, Any]:
        session = self._find_session_sync(device_target)
        if session is not None:
            return build_status_dict(session.info, session)
        if device_target:
            clean = device_target.strip()
            for dev in self._devices.values():
                if dev.location == clean or dev.udn == clean:
                    return build_status_dict(dev, DevicePlaybackSession(info=dev))
        return build_status_dict(None, DevicePlaybackSession())

    async def _safe_poll_once(self, session: DevicePlaybackSession | None = None) -> None:
        await poll_session_once(session or self._current_session())

    async def _broadcast_status(self, force: bool = False) -> None:
        if not self._listeners:
            return
        status = self.get_status()
        if self._status_enricher is not None:
            try:
                status = self._status_enricher(status)
            except Exception:
                pass
        snap_key = build_snapshot_key(status)
        if not force and snap_key == self._last_snapshot_key:
            return
        self._last_snapshot_key = snap_key
        dead: list[StatusListener] = []
        for listener in list(self._listeners):
            try:
                await listener(status)
            except Exception:
                dead.append(listener)
        for listener in dead:
            self._listeners.discard(listener)

    async def _poll_loop(self) -> None:
        while True:
            interval = config_manager.config.poll_interval_sec
            selected = self._current_session()
            targets: list[DevicePlaybackSession] = []
            seen: set[int] = set()
            if selected.dmr is not None:
                targets.append(selected)
                seen.add(id(selected))
            for sess in list(self._sessions.values()):
                if sess.dmr is not None and sess.media.url and id(sess) not in seen:
                    targets.append(sess)
                    seen.add(id(sess))
            if targets:
                await asyncio.gather(
                    *(self._safe_poll_once(s) for s in targets),
                    return_exceptions=True,
                )
                await self._broadcast_status(force=False)
                if not any(
                    "PLAYING" in str(s.dmr.transport_state or "").upper()
                    or "TRANSITIONING" in str(s.dmr.transport_state or "").upper()
                    for s in targets
                    if s.dmr is not None
                ):
                    interval = max(2.5, interval)
            else:
                interval = 3.0
            await asyncio.sleep(interval)
