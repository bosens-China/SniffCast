"""SniffManager: universal URL classification, Playwright orchestration, private header vault, and casting."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any, Awaitable, Callable

from backend.dlna.controller import DLNAController, dlna_controller
from backend.proxy.manager import ProxyManager, proxy_manager
from backend.sniff.models import (
    AUTH_WINDOW_CONFLICT_MESSAGE,
    PAGE_AUTH_HINT,
    AuthWindowConflictError,
    PrivateMediaRecord,
    SniffJobRecord,
    SsrfBlockedError,
    classify_input_url,
    validate_public_http_url_async,
)
from backend.sniff.providers.auth import BrowserAuthManager
from backend.sniff.providers.chrome import PlaywrightChromeProvider
from backend.sniff.providers.helpers import (
    cast_job_media,
    dedupe_magnets,
    infer_resolution_from_url,
    media_title_from_url,
    merge_sniffed_media,
    parse_magnet_uri,
    populate_direct_media_job,
    populate_youtube_job,
    redact_public_headers,
)

logger = logging.getLogger("sniffcast.sniff")

EventBroadcaster = Callable[[str, dict[str, Any]], Awaitable[None]]


class SniffManager:
    """Coordinates webpage/YouTube/magnet/direct-media sniffing jobs and persistent Chrome auth."""

    def __init__(
        self,
        *,
        auth_manager: BrowserAuthManager | None = None,
        chrome_provider: PlaywrightChromeProvider | None = None,
        allow_local_urls: bool = False,
        max_jobs: int = 32,
        job_ttl_sec: float = 3600.0,
    ) -> None:
        self.auth = auth_manager or BrowserAuthManager()
        self.chrome = chrome_provider or PlaywrightChromeProvider(self.auth)
        self.allow_local_urls = bool(allow_local_urls)
        self._max_jobs = max(4, int(max_jobs))
        self._job_ttl_sec = max(60.0, float(job_ttl_sec))
        self._jobs: dict[str, SniffJobRecord] = {}
        self._broadcaster: EventBroadcaster | None = None

    def set_event_broadcaster(self, broadcaster: EventBroadcaster | None) -> None:
        self._broadcaster = broadcaster

    async def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self._broadcaster is None:
            return
        try:
            await self._broadcaster(event_type, data)
        except Exception as exc:
            logger.debug("WS broadcast skipped for %s: %s", event_type, exc)

    async def _emit_job(self, job: SniffJobRecord) -> None:
        job.updated_at = time.time()
        await self._emit("sniff_job", job.to_snapshot())

    async def _emit_auth(self, status: dict[str, Any]) -> None:
        await self._emit("auth_browser", status)

    def _prune_jobs(self) -> None:
        now = time.time()
        expired = [
            jid
            for jid, j in self._jobs.items()
            if j.status not in ("queued", "running") and (now - j.updated_at) > self._job_ttl_sec
        ]
        for jid in expired:
            self._jobs.pop(jid, None)
        if len(self._jobs) > self._max_jobs:
            removable = sorted(
                (j for j in self._jobs.values() if j.status not in ("queued", "running")),
                key=lambda j: j.updated_at,
            )
            overflow = len(self._jobs) - self._max_jobs
            for job in removable[:overflow]:
                self._jobs.pop(job.job_id, None)

    def _new_job_id(self) -> str:
        return f"sniff_{secrets.token_hex(6)}"

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        self._prune_jobs()
        job = self._jobs.get(job_id)
        return job.to_snapshot() if job is not None else None

    async def create_job(
        self,
        url: str,
        *,
        force_browser: bool = False,
        proxy_mgr: ProxyManager | None = None,
    ) -> dict[str, Any]:
        self._prune_jobs()
        clean = (url or "").strip()
        if not clean:
            raise ValueError("请提供有效的网页地址 (http://、https:// 或 magnet:?)")

        input_kind = classify_input_url(clean, force_browser=force_browser)
        if input_kind == "magnet":
            parsed = parse_magnet_uri(clean, source="manual")
            if parsed is None:
                raise ValueError("无效的磁力链接，未找到有效的 InfoHash")
            job = SniffJobRecord(
                job_id=self._new_job_id(),
                url=clean,
                input_kind="magnet",
                page_title=parsed["displayName"],
                status="completed",
                stage="已解析磁力链接",
                magnets=[parsed],
            )
            self._jobs[job.job_id] = job
            await self._emit_job(job)
            return job.to_snapshot()

        clean = await validate_public_http_url_async(clean, allow_local_urls=self.allow_local_urls)

        if input_kind == "youtube":
            job = SniffJobRecord(
                job_id=self._new_job_id(),
                url=clean,
                input_kind="youtube",
                status="running",
                stage="正在解析 YouTube 视频信息...",
            )
            self._jobs[job.job_id] = job
            await populate_youtube_job(job, cookies_txt=self.auth.load_cookies_txt())
            await self._emit_job(job)
            return job.to_snapshot()

        if input_kind == "direct_media":
            job = SniffJobRecord(
                job_id=self._new_job_id(),
                url=clean,
                input_kind="direct_media",
                status="running",
                stage="正在探测直链媒体信息...",
            )
            self._jobs[job.job_id] = job
            await populate_direct_media_job(job, proxy_mgr=proxy_mgr or proxy_manager)
            await self._emit_job(job)
            return job.to_snapshot()

        if self.auth.is_window_open:
            raise AuthWindowConflictError(AUTH_WINDOW_CONFLICT_MESSAGE)

        job = SniffJobRecord(
            job_id=self._new_job_id(),
            url=clean,
            input_kind="webpage",
            status="running",
            stage="正在打开网页并提取媒体资源...",
        )
        self._jobs[job.job_id] = job
        await self._emit_job(job)
        job.task = asyncio.create_task(self._run_webpage_job(job), name=f"sniff-job-{job.job_id}")
        return job.to_snapshot()

    async def _run_webpage_job(self, job: SniffJobRecord) -> None:
        async def _on_progress(stage: str) -> None:
            if job.cancel_event.is_set():
                return
            job.stage = stage
            await self._emit_job(job)

        async def _on_media(
            public_media: dict[str, Any],
            priv_headers: dict[str, str],
            manifest_text: str | None,
        ) -> None:
            if job.cancel_event.is_set():
                return
            item = dict(public_media)
            if not item.get("title"):
                item["title"] = job.page_title or media_title_from_url(item["url"])
            if job.video_summary.get("hasBlobVideo") and item.get("format") in ("hls", "dash"):
                item["isBlobBacked"] = True
                item["sourceKind"] = "blob_resolved"

            job.media, kept_id = merge_sniffed_media(job.media, item)
            existing_priv = job.private_media.get(kept_id)
            kept_item = next((m for m in job.media if m["id"] == kept_id), item)
            if kept_item["url"] != item["url"]:
                merged_headers = {**priv_headers, **(existing_priv.headers if existing_priv else {})}
                merged_manifest = (existing_priv.manifest_text if existing_priv else None) or kept_item.get("manifestText")
            else:
                merged_headers = {**(existing_priv.headers if existing_priv else {}), **priv_headers}
                prev_manifest = existing_priv.manifest_text if (existing_priv and existing_priv.url == kept_item["url"]) else None
                merged_manifest = manifest_text or prev_manifest
            job.private_media[kept_id] = PrivateMediaRecord(
                media_id=kept_id,
                url=kept_item["url"],
                headers=merged_headers,
                manifest_text=merged_manifest,
            )
            await self._emit_job(job)

        async def _on_dom_context(dom_ctx: dict[str, Any]) -> None:
            if job.cancel_event.is_set():
                return
            if dom_ctx.get("page_title"):
                job.page_title = str(dom_ctx["page_title"])
            if isinstance(dom_ctx.get("video_summary"), dict):
                job.video_summary = dict(dom_ctx["video_summary"])
            if dom_ctx.get("magnets"):
                job.magnets = dedupe_magnets([*job.magnets, *dom_ctx["magnets"]])

            has_blob = bool(job.video_summary.get("hasBlobVideo"))
            for item in job.media:
                if job.page_title and (not item.get("title") or item["title"] == media_title_from_url(item["url"])):
                    item["title"] = job.page_title
                if has_blob and item.get("format") in ("hls", "dash"):
                    item["isBlobBacked"] = True
                    item["sourceKind"] = "blob_resolved"

            for idx, hint in enumerate(dom_ctx.get("discovered_media") or []):
                hint_url = str(hint.get("url") or "")
                if not hint_url:
                    continue
                no_ref = bool(hint.get("noReferrer"))
                priv_h = {} if no_ref else {"Referer": job.url}
                is_blob_stream = bool(has_blob and hint.get("format") in ("hls", "dash"))
                fallback_item: dict[str, Any] = {
                    "id": f"dom_{secrets.token_hex(4)}",
                    "url": hint_url,
                    "title": job.page_title or media_title_from_url(hint_url),
                    "format": str(hint.get("format") or "other"),
                    "sourceKind": "blob_resolved" if is_blob_stream else "direct",
                    "mimeType": hint.get("mimeType"),
                    "sizeBytes": None,
                    "durationSec": job.video_summary.get("durationSec"),
                    "resolution": infer_resolution_from_url(hint_url) or job.video_summary.get("resolution"),
                    "variants": None,
                    "hasAntiLeech": bool(priv_h),
                    "headers": redact_public_headers(priv_h),
                    "isBlobBacked": is_blob_stream,
                    "blobHint": None,
                    "fingerprint": None,
                    "manifestText": None,
                    "pageUrl": job.url,
                    "tabId": 0,
                    "detectedAt": idx + 1,
                }
                job.media, kept_id = merge_sniffed_media(job.media, fallback_item)
                if kept_id not in job.private_media:
                    job.private_media[kept_id] = PrivateMediaRecord(
                        media_id=kept_id,
                        url=hint_url,
                        headers=priv_h,
                    )

            await self._emit_job(job)

        try:
            final_dom = await self.chrome.sniff_page(
                job.url,
                on_progress=_on_progress,
                on_media=_on_media,
                on_dom_context=_on_dom_context,
                cancel_event=job.cancel_event,
                allow_local_urls=self.allow_local_urls,
            )
            if job.cancel_event.is_set() or job.status == "cancelled":
                job.status = "cancelled"
                job.stage = "已取消解析"
            elif not job.media and not job.magnets and bool(final_dom.get("auth_suspected")):
                job.status = "auth_required"
                job.auth_suspected = True
                job.auth_hint = PAGE_AUTH_HINT
                job.stage = "该网页可能需要登录后查看"
            else:
                job.status = "completed"
                job.auth_suspected = bool(final_dom.get("auth_suspected") and not job.media)
                job.auth_hint = PAGE_AUTH_HINT if job.auth_suspected else None
                if job.media or job.magnets:
                    job.stage = f"解析完成：发现 {len(job.media)} 个视频、{len(job.magnets)} 个磁力链接"
                else:
                    job.stage = "解析完成，未发现可投屏媒体资源"
        except asyncio.CancelledError:
            job.status = "cancelled"
            job.stage = "已取消解析"
        except (AuthWindowConflictError, SsrfBlockedError) as exc:
            job.status = "failed"
            job.error = str(exc)
            job.stage = "网页解析受阻"
        except Exception as exc:
            logger.exception("Webpage sniff failed for %s", job.url)
            job.status = "failed"
            job.error = f"网页解析失败: {exc}"
            job.stage = "网页解析失败"
        finally:
            await self._emit_job(job)

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError("解析任务不存在或已过期")
        job.cancel_event.set()
        if job.status in ("queued", "running"):
            job.status = "cancelled"
            job.stage = "已取消解析"
            if job.task is not None and not job.task.done():
                job.task.cancel()
            await self._emit_job(job)
        return job.to_snapshot()

    async def cast_media(
        self,
        *,
        job_id: str,
        media_id: str,
        variant_url: str | None = None,
        title: str = "",
        poster_url: str | None = None,
        start_position: float = 0.0,
        device_target: str | None = None,
        proxy_mgr: ProxyManager | None = None,
        dlna: DLNAController | None = None,
    ) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError("解析任务不存在或已过期")
        return await cast_job_media(
            job,
            media_id=media_id,
            variant_url=variant_url,
            title=title,
            poster_url=poster_url,
            start_position=start_position,
            device_target=device_target,
            allow_local_urls=self.allow_local_urls,
            proxy_mgr=proxy_mgr or proxy_manager,
            dlna=dlna or dlna_controller,
        )

    def get_auth_status(self) -> dict[str, Any]:
        return self.auth.get_status()

    async def open_auth_window(self, url: str = "https://www.youtube.com") -> dict[str, Any]:
        clean = await validate_public_http_url_async(url, allow_local_urls=self.allow_local_urls)
        return await self.auth.open_login_window(
            clean,
            on_before_open=self.chrome.close_context,
            on_status_change=self._emit_auth,
        )

    async def complete_auth(self) -> dict[str, Any]:
        return await self.auth.complete_login(
            on_before_export=self.chrome.close_context,
            on_status_change=self._emit_auth,
        )

    async def clear_auth(self) -> dict[str, Any]:
        return await self.auth.clear_auth(
            on_before_clear=self.chrome.close_context,
            on_status_change=self._emit_auth,
        )

    async def aclose(self) -> None:
        for job in list(self._jobs.values()):
            job.cancel_event.set()
            if job.task is not None and not job.task.done():
                job.task.cancel()
        tasks = [j.task for j in self._jobs.values() if j.task is not None and not j.task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.chrome.close_context()
        await self.auth.aclose()


sniff_manager = SniffManager()


def get_sniff_manager() -> SniffManager:
    """FastAPI dependency returning the process-wide SniffManager (patchable in tests)."""
    return sniff_manager
