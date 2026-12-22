"""Headless persistent Playwright Chrome provider for webpage media & magnet sniffing."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from backend.sniff.models import (
    AUTH_WINDOW_CONFLICT_MESSAGE,
    AuthWindowConflictError,
)
from backend.sniff.providers.auth import BrowserAuthManager
from backend.sniff.providers.dom import (
    PageSsrfGuard,
    collect_page_frames_context,
    trigger_muted_playback,
)
from backend.sniff.providers.helpers import (
    build_captured_media_item,
    should_capture_media_request,
)

logger = logging.getLogger("sniffcast.sniff.chrome")

_CHROME_HEADLESS_ARGS = [
    "--autoplay-policy=no-user-gesture-required",
    "--mute-audio",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-dev-shm-usage",
]


def _headless_launch_args() -> list[str]:
    args = list(_CHROME_HEADLESS_ARGS)
    no_sandbox_env = os.getenv("SNIFFCAST_CHROME_NO_SANDBOX", "").strip().lower() in ("1", "true", "yes")
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    if no_sandbox_env or is_root:
        args.extend(["--no-sandbox", "--disable-setuid-sandbox"])
    return args

OnProgressFn = Callable[[str], Awaitable[None]]
OnMediaFn = Callable[[dict[str, Any], dict[str, str], str | None], Awaitable[None]]
OnDomContextFn = Callable[[dict[str, Any]], Awaitable[None]]


def _safe_int_header(headers: dict[str, str], key: str) -> int | None:
    raw = headers.get(key)
    if not raw:
        return None
    try:
        val = int(raw.strip())
        return val if val >= 0 else None
    except ValueError:
        return None


class PlaywrightChromeProvider:
    """Lazy persistent headless Chrome context with bounded concurrency and idle auto-shutdown."""

    def __init__(
        self,
        auth_manager: BrowserAuthManager,
        *,
        max_concurrency: int = 2,
        idle_timeout_sec: float = 300.0,
        navigation_timeout_ms: int = 20_000,
        settle_timeout_sec: float = 4.5,
        blob_settle_timeout_sec: float | None = None,
    ) -> None:
        self._auth = auth_manager
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        self._idle_timeout_sec = max(1.0, float(idle_timeout_sec))
        self._navigation_timeout_ms = navigation_timeout_ms
        self._settle_timeout_sec = settle_timeout_sec
        self._blob_settle_timeout_sec = (
            max(settle_timeout_sec, float(blob_settle_timeout_sec))
            if blob_settle_timeout_sec is not None
            else settle_timeout_sec * 2.0
        )

        self._ctx_lock = asyncio.Lock()
        self._pw: Any = None
        self._context: Any = None
        self._active_pages = 0
        self._idle_task: asyncio.Task[None] | None = None

    @property
    def profile_dir(self) -> Path:
        return self._auth.profile_dir

    async def _ensure_context(self) -> Any:
        if self._auth.is_window_open:
            raise AuthWindowConflictError(AUTH_WINDOW_CONFLICT_MESSAGE)

        async with self._ctx_lock:
            if self._auth.is_window_open:
                raise AuthWindowConflictError(AUTH_WINDOW_CONFLICT_MESSAGE)
            self._cancel_idle_timer_locked()
            if self._context is not None:
                return self._context

            from playwright.async_api import async_playwright

            self.profile_dir.mkdir(parents=True, exist_ok=True)
            pw = await async_playwright().start()
            try:
                launch_args = _headless_launch_args()
                try:
                    ctx = await pw.chromium.launch_persistent_context(
                        user_data_dir=str(self.profile_dir),
                        channel="chrome",
                        headless=True,
                        args=launch_args,
                    )
                except Exception as chrome_exc:
                    logger.info("System Chrome unavailable (%s); falling back to Playwright Chromium", chrome_exc)
                    ctx = await pw.chromium.launch_persistent_context(
                        user_data_dir=str(self.profile_dir),
                        headless=True,
                        args=launch_args,
                    )
            except Exception:
                try:
                    await pw.stop()
                except Exception:
                    pass
                raise

            self._pw = pw
            self._context = ctx
            return ctx

    def _cancel_idle_timer_locked(self) -> None:
        if self._idle_task is not None and not self._idle_task.done():
            self._idle_task.cancel()
        self._idle_task = None

    def _schedule_idle_shutdown_locked(self) -> None:
        self._cancel_idle_timer_locked()
        if self._active_pages > 0 or self._context is None:
            return

        async def _idle_wait() -> None:
            try:
                await asyncio.sleep(self._idle_timeout_sec)
            except asyncio.CancelledError:
                return
            await self.close_if_idle()

        self._idle_task = asyncio.create_task(_idle_wait(), name="sniff-chrome-idle-shutdown")

    async def close_if_idle(self) -> None:
        async with self._ctx_lock:
            if self._active_pages > 0:
                return
            await self._close_context_locked()

    async def close_context(self) -> None:
        """Force-close the headless Playwright context (e.g., before opening visible login Chrome)."""
        async with self._ctx_lock:
            self._cancel_idle_timer_locked()
            await self._close_context_locked()

    async def _close_context_locked(self) -> None:
        ctx, pw = self._context, self._pw
        self._context = None
        self._pw = None
        if ctx is not None:
            try:
                await ctx.close()
            except Exception:
                pass
        if pw is not None:
            try:
                await pw.stop()
            except Exception:
                pass

    async def sniff_page(
        self,
        url: str,
        *,
        on_progress: OnProgressFn,
        on_media: OnMediaFn,
        on_dom_context: OnDomContextFn,
        cancel_event: asyncio.Event,
        allow_local_urls: bool = False,
    ) -> dict[str, Any]:
        """Open `url` in a fresh page of the persistent headless context and stream findings."""
        if self._auth.is_window_open:
            raise AuthWindowConflictError(AUTH_WINDOW_CONFLICT_MESSAGE)

        async with self._sem:
            if cancel_event.is_set():
                return {"cancelled": True}

            context = await self._ensure_context()
            async with self._ctx_lock:
                self._active_pages += 1
                self._cancel_idle_timer_locked()

            page = None
            pending_tasks: set[asyncio.Task[Any]] = set()
            media_captured = asyncio.Event()
            last_media_at = 0.0
            ssrf_guard: PageSsrfGuard | None = None
            handled_urls: set[str] = set()

            try:
                page = await context.new_page()

                if not allow_local_urls:
                    ssrf_guard = PageSsrfGuard(page, pending_tasks)
                    await ssrf_guard.install()

                async def _handle_response(response: Any) -> None:
                    nonlocal last_media_at
                    if cancel_event.is_set() or (ssrf_guard is not None and ssrf_guard.error is not None):
                        return
                    try:
                        resp_url = str(response.url or "")
                        if not resp_url.startswith(("http://", "https://")):
                            return
                        if ssrf_guard is not None and await ssrf_guard.check_response_server_addr(response):
                            return
                        resp_headers = {k.lower(): v for k, v in (response.headers or {}).items()}
                        ct = resp_headers.get("content-type", "")
                        ok, fmt, eff_size, _reason = should_capture_media_request(
                            resp_url,
                            content_type=ct,
                            content_length=_safe_int_header(resp_headers, "content-length"),
                            content_range=resp_headers.get("content-range"),
                            status_code=int(response.status),
                            page_url=url,
                        )
                        if not ok or not fmt:
                            handled_urls.add(resp_url)
                            return

                        req_headers_raw = await response.request.all_headers()
                        hls_body = ""
                        if fmt == "hls":
                            try:
                                hls_body = await response.text()
                            except Exception:
                                hls_body = ""

                        built = build_captured_media_item(
                            resp_url=resp_url,
                            page_url=url,
                            fmt=fmt,
                            content_type=ct,
                            eff_size=eff_size,
                            req_headers_raw=req_headers_raw,
                            hls_body=hls_body,
                        )
                        handled_urls.add(resp_url)
                        if built is None:
                            return
                        media_item, priv_headers, manifest_text = built
                        last_media_at = time.monotonic()
                        media_captured.set()
                        await on_media(media_item, priv_headers, manifest_text)
                    except Exception as exc:
                        logger.debug("Response inspection skipped: %s", exc)

                def _on_response(response: Any) -> None:
                    t = asyncio.create_task(_handle_response(response))
                    pending_tasks.add(t)
                    t.add_done_callback(pending_tasks.discard)

                page.on("response", _on_response)

                await on_progress("正在打开网页并监听媒体请求...")
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=self._navigation_timeout_ms)
                except Exception as goto_exc:
                    if ssrf_guard is not None and ssrf_guard.error is not None:
                        raise ssrf_guard.error from goto_exc
                    if not media_captured.is_set():
                        logger.debug("page.goto warning for %s: %s", url, goto_exc)

                if ssrf_guard is not None and ssrf_guard.error is not None:
                    raise ssrf_guard.error
                if cancel_event.is_set():
                    return {"cancelled": True}

                await on_progress("正在扫描页面视频流与磁力链接...")
                await self._sleep_or_cancel(1.2, cancel_event)
                if ssrf_guard is not None and ssrf_guard.error is not None:
                    raise ssrf_guard.error
                if cancel_event.is_set():
                    return {"cancelled": True}

                def _filter_dom_ctx(ctx: dict[str, Any]) -> dict[str, Any]:
                    raw_disc = ctx.get("discovered_media") or []
                    return {
                        **ctx,
                        "discovered_media": [d for d in raw_disc if str(d.get("url") or "") not in handled_urls],
                    }

                dom_ctx = _filter_dom_ctx(await collect_page_frames_context(page, url))
                await on_dom_context(dom_ctx)

                if not media_captured.is_set() and not cancel_event.is_set():
                    await on_progress("正在尝试触发播放器以捕获媒体流...")
                    await trigger_muted_playback(page)

                has_blob = bool((dom_ctx.get("video_summary") or {}).get("hasBlobVideo"))
                settle_sec = (
                    self._blob_settle_timeout_sec
                    if (has_blob and not media_captured.is_set())
                    else self._settle_timeout_sec
                )
                deadline = time.monotonic() + settle_sec
                while (
                    time.monotonic() < deadline
                    and not cancel_event.is_set()
                    and (ssrf_guard is None or ssrf_guard.error is None)
                ):
                    if media_captured.is_set() and (time.monotonic() - last_media_at) >= 1.0:
                        break
                    await self._sleep_or_cancel(0.35, cancel_event)

                if ssrf_guard is not None and ssrf_guard.error is not None:
                    raise ssrf_guard.error
                if cancel_event.is_set():
                    return {"cancelled": True}

                if pending_tasks:
                    await asyncio.gather(*list(pending_tasks), return_exceptions=True)

                if ssrf_guard is not None and ssrf_guard.error is not None:
                    raise ssrf_guard.error
                final_dom = _filter_dom_ctx(await collect_page_frames_context(page, url))
                await on_dom_context(final_dom)
                return final_dom
            finally:
                for t in list(pending_tasks):
                    if not t.done():
                        t.cancel()
                if pending_tasks:
                    await asyncio.gather(*list(pending_tasks), return_exceptions=True)
                if page is not None:
                    try:
                        await page.close()
                    except Exception:
                        pass
                async with self._ctx_lock:
                    self._active_pages = max(0, self._active_pages - 1)
                    self._schedule_idle_shutdown_locked()

    @staticmethod
    async def _sleep_or_cancel(seconds: float, cancel_event: asyncio.Event) -> None:
        try:
            await asyncio.wait_for(cancel_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
