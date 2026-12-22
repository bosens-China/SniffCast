"""DLNA transport operations (cast, poll, playback state transitions) per device session."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any, Awaitable, Callable

from async_upnp_client.exceptions import UpnpConnectionError, UpnpError
from async_upnp_client.profiles.dlna import DmrDevice

from backend.core.http import guess_mime_type
from backend.core.storage import state_store
from backend.dlna.models import (
    DevicePlaybackSession,
    PlaybackMedia,
    inject_duration_into_didl,
    inject_subtitle_into_didl,
)

logger = logging.getLogger("sniffcast.dlna")

_TRANSIENT_CONN_ERRORS = (UpnpConnectionError, OSError, asyncio.TimeoutError)
_CONN_INTERRUPTED_MSG = "与投屏设备的连接被中断，请确认智能电视已开机且网络稳定后重试"
RESUME_MIN_SECONDS = 5.0
RESUME_END_RATIO = 0.95
RESUME_END_TAIL_SECONDS = 30.0


def normalize_resume_position(start_position: float, duration: float | None = None) -> float:
    """Clamp resume position to 0 near the start (<5s) or end (>=95% / <30s left)."""
    pos = max(0.0, float(start_position or 0.0))
    if pos < RESUME_MIN_SECONDS:
        return 0.0
    dur = float(duration or 0.0)
    if dur > 0.0 and (pos / dur >= RESUME_END_RATIO or (dur - pos) < RESUME_END_TAIL_SECONDS):
        return 0.0
    return pos


async def execute_session_cast(
    session: DevicePlaybackSession,
    url: str,
    title: str,
    *,
    mime_type: str | None = None,
    subtitle_url: str | None = None,
    source_type: str = "direct",
    virtual_offset: float = 0.0,
    virtual_duration: float | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    dmr = session.dmr
    if dmr is None:
        raise RuntimeError("尚未连接投屏设备，请先点击扫描并选择电视")
    resolved_mime = guess_mime_type(url, mime_type)

    async with session.lock:
        try:
            if str(dmr.transport_state or "").upper() in ("PLAYING", "PAUSED_PLAYBACK"):
                await dmr.async_stop()
                await asyncio.sleep(0.1)
        except Exception:
            pass

        didl_xml = await dmr.construct_play_media_metadata(
            media_url=url,
            media_title=title or "SniffCast",
            override_mime_type=resolved_mime,
            override_upnp_class="object.item.audioItem.musicTrack" if resolved_mime.startswith("audio/") else "object.item.videoItem",
            override_dlna_features="*",
        )
        if virtual_duration is not None and virtual_duration > 0:
            didl_xml = inject_duration_into_didl(didl_xml, virtual_duration)
        if subtitle_url:
            didl_xml = inject_subtitle_into_didl(didl_xml, subtitle_url)

        logger.info(
            "Casting to %s | mime=%s | url=%s",
            session.info.name if session.info else "TV",
            resolved_mime,
            url,
        )
        try:
            try:
                await dmr.async_set_transport_uri(
                    media_url=url,
                    media_title=title or "SniffCast",
                    meta_data=didl_xml,
                )
            except _TRANSIENT_CONN_ERRORS as exc:
                logger.warning(
                    "DLNA set_transport_uri transient error, retrying once for url=%s: %s",
                    url,
                    exc,
                )
                await asyncio.sleep(0.25)
                await dmr.async_set_transport_uri(
                    media_url=url,
                    media_title=title or "SniffCast",
                    meta_data=didl_xml,
                )
            try:
                await dmr.async_play()
            except Exception:
                await asyncio.sleep(0.2)
                await dmr.async_play()
        except _TRANSIENT_CONN_ERRORS as exc:
            logger.exception("DLNA cast connection interrupted for url=%s", url)
            raise RuntimeError(_CONN_INTERRUPTED_MSG) from exc
        except Exception:
            logger.exception("DLNA cast failed for url=%s", url)
            raise

        # A renderer can still report the previous clip's position on the first polls.
        switching_local = source_type in ("library", "upload") and bool(session.media.url)
        session.media = PlaybackMedia(
            url=url,
            title=title or url,
            source_type=source_type,
            mime_type=resolved_mime,
            subtitle_url=subtitle_url,
            virtual_offset=virtual_offset,
            virtual_duration=virtual_duration,
            extra=extra or {},
        )
        session.connected = True
        session.last_error = None
        session.seek_guard_until = time.monotonic() + 5.0 if switching_local else 0.0
        session.seek_guard_target = virtual_offset
        session.set_play_anchor(virtual_offset, running=True)

    return resolved_mime


async def poll_session_once(session: DevicePlaybackSession) -> None:
    if session.dmr is None:
        return
    try:
        await session.dmr.async_update(do_ping=True)
        session.connected = True
        session.last_error = None
        session.last_poll_ok = time.time()

        state = session.normalized_transport_state()
        prev_state = session.last_polled_state
        session.last_polled_state = state
        raw_tv_pos = session.dmr.media_position
        if raw_tv_pos is not None and float(raw_tv_pos) > 0.0:
            reported_pos = float(raw_tv_pos) + session.media.virtual_offset
            now_mono = time.monotonic()
            if now_mono < session.seek_guard_until:
                if abs(reported_pos - session.seek_guard_target) < 5.0:
                    session.seek_guard_until = 0.0
                    session.set_play_anchor(reported_pos, running=(state == "PLAYING"))
            else:
                session.set_play_anchor(reported_pos, running=(state == "PLAYING"))
        elif state == "PAUSED_PLAYBACK" and session.play_anchor_monotonic is not None:
            elapsed = max(0.0, time.monotonic() - session.play_anchor_monotonic)
            v_dur = session.media.virtual_duration or 0.0
            est = session.play_anchor_pos + (elapsed if elapsed > 2.0 else 0.0)
            if v_dur > 0.0:
                est = min(v_dur, est)
            session.set_play_anchor(est, running=False)
        elif state in ("STOPPED", "NO_MEDIA_PRESENT"):
            session.play_anchor_monotonic = None
        elif (
            state == "PLAYING"
            and prev_state != "PLAYING"
            and session.play_anchor_monotonic is None
            and session.media.url
        ):
            session.play_anchor_monotonic = time.monotonic()

        now = time.time()
        now_mono = time.monotonic()
        pos = session.effective_position()
        dur = session.effective_duration()
        resume_pending = session.resume_task is not None and not session.resume_task.done()
        if (
            session.media.url
            and pos > 2.0
            and not resume_pending
            and now_mono >= session.seek_guard_until
            and now - session.last_history_save >= 5.0
        ):
            state_store.update_history_progress(session.media.url, pos, dur)
            session.last_history_save = now
    except _TRANSIENT_CONN_ERRORS as exc:
        session.connected = False
        session.last_error = _CONN_INTERRUPTED_MSG
        logger.debug(
            "DLNA poll connection interrupted for %s: %s",
            session.info.name if session.info else "TV",
            exc,
        )
    except UpnpError as exc:
        session.connected = False
        session.last_error = f"与投屏设备通信中断: {exc}"
    except Exception as exc:
        session.last_error = str(exc)


async def control_session_play(session: DevicePlaybackSession, dmr: DmrDevice) -> None:
    cur_pos = session.effective_position()
    async with session.lock:
        await dmr.async_play()
        session.set_play_anchor(cur_pos, running=True)


async def control_session_pause(session: DevicePlaybackSession, dmr: DmrDevice) -> None:
    cur_pos = session.effective_position()
    async with session.lock:
        await dmr.async_pause()
        session.set_play_anchor(cur_pos, running=False)
        session.last_polled_state = session.normalized_transport_state()


async def control_session_stop(session: DevicePlaybackSession, dmr: DmrDevice) -> None:
    session.cancel_resume()
    async with session.lock:
        await dmr.async_stop()
        session.seek_guard_until = 0.0
        session.seek_guard_target = 0.0
        session.set_play_anchor(0.0, running=False)
        session.last_polled_state = session.normalized_transport_state()


async def control_session_seek(
    session: DevicePlaybackSession,
    dmr: DmrDevice,
    seconds: float,
    *,
    duration: float,
    transport_state: str,
) -> None:
    session.cancel_resume()
    target = max(0.0, float(seconds))
    if duration > 0:
        target = min(target, max(0.0, duration - 1.0))
    async with session.lock:
        await dmr.async_seek_rel_time(timedelta(seconds=int(round(target))))
        session.seek_guard_target = target
        session.seek_guard_until = time.monotonic() + 3.5
        session.set_play_anchor(target, running=(transport_state == "PLAYING"))


async def control_session_volume(
    session: DevicePlaybackSession,
    dmr: DmrDevice,
    volume_percent: int,
) -> None:
    clamped = max(0, min(100, int(volume_percent)))
    async with session.lock:
        await dmr.async_set_volume_level(clamped / 100.0)


async def control_session_mute(
    session: DevicePlaybackSession,
    dmr: DmrDevice,
    muted: bool,
) -> None:
    async with session.lock:
        await dmr.async_mute_volume(bool(muted))


async def run_deferred_seek(
    session: DevicePlaybackSession,
    target_sec: float,
    expected_url: str,
    *,
    get_state: Callable[[], str],
    do_seek: Callable[[float, str | None], Awaitable[dict[str, Any]]],
    sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> None:
    youtube = session.media.source_type == "youtube"
    attempts, failures = (75 if youtube else 10), 0
    dev_target = session.info.location if session.info else None
    for _ in range(attempts):
        await sleep_fn(0.6)
        if session.dmr is None or session.media.url != expected_url:
            return
        try:
            await session.dmr.async_update(do_ping=True)
        except Exception:
            continue
        if session.media.url != expected_url:
            return
        if get_state() == "PLAYING":
            try:
                await do_seek(target_sec, dev_target)
                return
            except Exception:
                failures += 1
                if youtube and failures >= 3:
                    break
    if youtube and session.media.url == expected_url:
        session.resume_failed = True
        logger.warning("YouTube resume failed | target=%.1f attempts=%d", target_sec, failures)

