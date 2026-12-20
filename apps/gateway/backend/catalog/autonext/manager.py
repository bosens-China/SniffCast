"""Background playback context tracker and seamless auto-next episode engine."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Coroutine

from backend.catalog.autonext.models import (
    END_NEAR_PLAYING_SECONDS,
    END_STOPPED_MARGIN_SECONDS,
    END_STOPPED_RATIO,
    MIN_AUTO_NEXT_DURATION_SEC,
    PREFETCH_LEAD_SECONDS,
    PREFETCH_WAIT_TIMEOUT_SEC,
    ActiveCatalogPlayback,
    CatalogPlaybackContextRequest,
    should_advance_next,
    should_prefetch_next,
)
from backend.core.storage import state_store

__all__ = [
    "END_NEAR_PLAYING_SECONDS",
    "END_STOPPED_MARGIN_SECONDS",
    "END_STOPPED_RATIO",
    "MIN_AUTO_NEXT_DURATION_SEC",
    "PREFETCH_LEAD_SECONDS",
    "PREFETCH_WAIT_TIMEOUT_SEC",
    "ActiveCatalogPlayback",
    "AutoNextManager",
    "CatalogPlaybackContextRequest",
    "auto_next_manager",
    "should_advance_next",
    "should_prefetch_next",
]

logger = logging.getLogger("sniffcast.autonext")


class AutoNextManager:
    """Tracks per-device catalog detail context and silently pre-sniffs & advances episodes."""

    def __init__(self) -> None:
        self._contexts: dict[str, ActiveCatalogPlayback] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._gen = 0
        self._sniff_mgr: Any = None
        self._proxy_mgr: Any = None
        self._dlna: Any = None
        self._mark_watched_fn: Callable[..., Any] | None = None
        self._broadcast_fn: Callable[[], Awaitable[None]] | None = None

    def configure(
        self,
        *,
        sniff_mgr: Any,
        proxy_mgr: Any,
        dlna: Any,
        mark_watched_fn: Callable[..., Any] | None = None,
        broadcast_fn: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._sniff_mgr = sniff_mgr
        self._proxy_mgr = proxy_mgr
        self._dlna = dlna
        self._mark_watched_fn = mark_watched_fn
        self._broadcast_fn = broadcast_fn

    def _track_task(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _cancel_job_best_effort(self, job_id: str | None) -> None:
        if not job_id or self._sniff_mgr is None:
            return
        cancel_fn = getattr(self._sniff_mgr, "cancel_job", None)
        if callable(cancel_fn):
            async def _run() -> None:
                try:
                    await cancel_fn(job_id)
                except Exception:
                    pass

            self._track_task(_run())

    def set_context(
        self,
        req: CatalogPlaybackContextRequest,
        *,
        device_location: str,
    ) -> dict[str, Any]:
        clean_loc = device_location.strip()
        if not clean_loc:
            raise ValueError("当前未连接投屏设备")

        prev = self._contexts.get(clean_loc)
        if prev is not None and prev.prefetch_job_id:
            self._cancel_job_best_effort(prev.prefetch_job_id)

        self._gen += 1
        ep_idx = req.episode_index
        if ep_idx < 0 and req.episode_url and req.episodes:
            ep_idx = next(
                (i for i, ep in enumerate(req.episodes) if ep.url == req.episode_url),
                -1,
            )

        ctx = ActiveCatalogPlayback(
            device_location=clean_loc,
            media_url=req.media_url.strip(),
            source=req.source.strip(),
            detail_url=req.detail_url.strip(),
            title=req.title.strip(),
            year=req.year.strip(),
            rating=req.rating.strip(),
            poster_url=req.poster_url.strip(),
            media_kind=req.media_kind,
            badge=req.badge.strip(),
            series_key=req.series_key.strip(),
            episodes=list(req.episodes),
            episode_index=ep_idx,
            episode_url=req.episode_url.strip(),
            episode_label=req.episode_label.strip(),
            total_episodes=req.total_episodes,
            generation=self._gen,
        )
        self._contexts[clean_loc] = ctx
        public_ctx = ctx.to_public_dict()
        try:
            state_store.attach_history_catalog_context(ctx.media_url, public_ctx)
        except Exception:
            pass
        return public_ctx

    def clear_device(self, device_location: str | None) -> None:
        clean_loc = (device_location or "").strip()
        if not clean_loc:
            return
        prev = self._contexts.pop(clean_loc, None)
        if prev is not None and prev.prefetch_job_id:
            self._cancel_job_best_effort(prev.prefetch_job_id)

    def get_context_for_status(self, status: dict[str, Any]) -> dict[str, Any] | None:
        dev = status.get("device")
        dev_loc = str(dev.get("location") or "").strip() if isinstance(dev, dict) else ""
        if not dev_loc:
            return None
        ctx = self._contexts.get(dev_loc)
        if ctx is None:
            return None
        media = status.get("media")
        cur_url = str(media.get("url") or "").strip() if isinstance(media, dict) else ""
        if not ctx.casting_next and cur_url and cur_url != ctx.media_url:
            self.clear_device(dev_loc)
            return None
        return ctx.to_public_dict()

    async def on_status_update(self, status: dict[str, Any]) -> None:
        dev = status.get("device")
        dev_loc = str(dev.get("location") or "").strip() if isinstance(dev, dict) else ""
        if not dev_loc:
            return
        ctx = self._contexts.get(dev_loc)
        if ctx is None:
            return

        media = status.get("media")
        cur_url = str(media.get("url") or "").strip() if isinstance(media, dict) else ""
        if not ctx.casting_next and cur_url and cur_url != ctx.media_url:
            self.clear_device(dev_loc)
            return

        state = str(status.get("transport_state") or "").upper()
        pos = max(0.0, float(status.get("position") or 0.0))
        dur = max(0.0, float(status.get("duration") or 0.0))

        if dur >= MIN_AUTO_NEXT_DURATION_SEC:
            ctx.last_duration = dur
        if state == "PLAYING" and pos > 0.0:
            ctx.saw_playing = True
            ctx.last_active_pos = pos

        if should_prefetch_next(ctx, state, pos, dur):
            next_idx = ctx.episode_index + 1
            ctx.prefetch_target_idx = next_idx
            self._track_task(self._prefetch_next_episode(ctx, next_idx))

        if should_advance_next(ctx, state, pos, dur):
            next_idx = ctx.episode_index + 1
            ctx.advancing = True
            self._track_task(self._advance_to_next_episode(ctx, next_idx))

    async def _prefetch_next_episode(self, ctx: ActiveCatalogPlayback, next_idx: int) -> None:
        if self._sniff_mgr is None or next_idx >= len(ctx.episodes):
            return
        next_ep = ctx.episodes[next_idx]
        gen = ctx.generation
        try:
            snap = await self._sniff_mgr.create_job(next_ep.url, proxy_mgr=self._proxy_mgr)
            if self._contexts.get(ctx.device_location) is not ctx or ctx.generation != gen:
                self._cancel_job_best_effort(str(snap.get("job_id") or ""))
                return
            ctx.prefetch_job_id = str(snap.get("job_id") or "")
            logger.info(
                "Pre-sniffing next episode silently: %s · %s (job=%s)",
                ctx.title,
                next_ep.label,
                ctx.prefetch_job_id,
            )
        except Exception as exc:
            logger.warning("Pre-sniff next episode failed (%s): %s", next_ep.url, exc)
            if ctx.prefetch_target_idx == next_idx:
                ctx.prefetch_target_idx = None

    async def _wait_for_sniff_media(self, job_id: str, timeout_sec: float) -> dict[str, Any] | None:
        if self._sniff_mgr is None:
            return None
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            snap = self._sniff_mgr.get_job(job_id)
            if not isinstance(snap, dict):
                return None
            status = str(snap.get("status") or "")
            if status == "completed":
                media = snap.get("media")
                if isinstance(media, list) and media:
                    return snap
                return None
            if status in ("failed", "cancelled", "auth_required"):
                return None
            await asyncio.sleep(0.4)
        return None

    async def _advance_to_next_episode(self, ctx: ActiveCatalogPlayback, next_idx: int) -> None:
        if self._sniff_mgr is None or self._dlna is None or next_idx >= len(ctx.episodes):
            ctx.advancing = False
            try:
                state_store.attach_history_catalog_context(ctx.media_url, ctx.to_public_dict())
            except Exception:
                pass
            return
        next_ep = ctx.episodes[next_idx]
        gen = ctx.generation
        try:
            snap: dict[str, Any] | None = None
            if ctx.prefetch_job_id and ctx.prefetch_target_idx == next_idx:
                snap = await self._wait_for_sniff_media(ctx.prefetch_job_id, PREFETCH_WAIT_TIMEOUT_SEC)

            if snap is None:
                if self._contexts.get(ctx.device_location) is not ctx or ctx.generation != gen:
                    return
                created = await self._sniff_mgr.create_job(next_ep.url, proxy_mgr=self._proxy_mgr)
                job_id = str(created.get("job_id") or "")
                snap = await self._wait_for_sniff_media(job_id, PREFETCH_WAIT_TIMEOUT_SEC)

            if self._contexts.get(ctx.device_location) is not ctx or ctx.generation != gen:
                return

            if snap is None or not snap.get("media"):
                logger.warning("Auto-next found no stream for %s · %s", ctx.title, next_ep.label)
                ctx.prefetch_failed_idx = next_idx
                ctx.advancing = False
                return

            get_status_fn = getattr(self._dlna, "get_status", None)
            if callable(get_status_fn):
                cur_status = get_status_fn(ctx.device_location)
                if isinstance(cur_status, dict):
                    cur_media = cur_status.get("media")
                    cur_url = str(cur_media.get("url") or "").strip() if isinstance(cur_media, dict) else ""
                    if cur_url and cur_url != ctx.media_url:
                        logger.info(
                            "Auto-next aborted: device switched media (%s -> %s)",
                            ctx.media_url,
                            cur_url,
                        )
                        self.clear_device(ctx.device_location)
                        return

            best = snap["media"][0]
            cast_title = f"{ctx.title} · {next_ep.label}" if ctx.title else next_ep.label
            ctx.casting_next = True
            try:
                new_status = await self._sniff_mgr.cast_media(
                    job_id=str(snap["job_id"]),
                    media_id=str(best["id"]),
                    variant_url=None,
                    title=cast_title,
                    poster_url=ctx.poster_url or None,
                    device_target=ctx.device_location,
                    proxy_mgr=self._proxy_mgr,
                    dlna=self._dlna,
                )
            finally:
                ctx.casting_next = False
            if self._contexts.get(ctx.device_location) is not ctx or ctx.generation != gen:
                return

            new_media = new_status.get("media") if isinstance(new_status, dict) else {}
            new_url = str(new_media.get("url") or "") if isinstance(new_media, dict) else ""
            ctx.media_url = new_url or ctx.media_url
            ctx.episode_index = next_idx
            ctx.episode_url = next_ep.url
            ctx.episode_label = next_ep.label
            ctx.saw_playing = False
            ctx.last_active_pos = 0.0
            ctx.last_duration = 0.0
            ctx.prefetch_job_id = None
            ctx.prefetch_target_idx = None
            ctx.prefetch_failed_idx = None
            ctx.advancing = False
            try:
                state_store.attach_history_catalog_context(ctx.media_url, ctx.to_public_dict())
            except Exception:
                pass

            if self._mark_watched_fn and ctx.series_key:
                try:
                    self._mark_watched_fn(
                        series_key=ctx.series_key,
                        episode_url=next_ep.url,
                        episode_label=next_ep.label,
                        watched=True,
                    )
                except Exception:
                    pass
            logger.info("Auto-next seamlessly cast %s", cast_title)
            if self._broadcast_fn is not None:
                await self._broadcast_fn()
        except Exception as exc:
            logger.warning("Auto-next advance failed for %s: %s", next_ep.url, exc)
            ctx.prefetch_failed_idx = next_idx
            ctx.advancing = False
            try:
                state_store.attach_history_catalog_context(ctx.media_url, ctx.to_public_dict())
            except Exception:
                pass

    async def aclose(self) -> None:
        self._contexts.clear()
        tasks = list(self._tasks)
        self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


auto_next_manager = AutoNextManager()
