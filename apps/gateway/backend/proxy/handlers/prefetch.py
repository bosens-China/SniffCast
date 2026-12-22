"""Sliding-window HLS segment prefetcher and bounded in-memory segment cache for ProxyManager.

AGENTS.md invariant: `#EXT-X-KEY` / `#EXT-X-MAP` init assets and the opening media segments
(`INITIAL_PLAYLIST_PREFETCH_SEGMENTS`) are warmed as soon as the TV fetches a playlist, then a
`PREFETCH_AHEAD_SEGMENTS` window is kept ahead of playback in a bounded LRU cache.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

import httpx
from fastapi import Request
from fastapi.responses import Response

from backend.core.http import DLNA_CONTENT_FEATURES, bytes_response, pick_media_type
from backend.network.system_proxy import is_local_or_lan_url
from backend.proxy.handlers.ts_unwrap import unwrap_disguised_ts_bytes
from backend.proxy.models import (
    CACHED_SEGMENT_TTL_SEC,
    MAX_CACHED_SEGMENT_SINGLE_BYTES,
    CachedSegment,
    StreamSession,
    _is_playlist_content_type,
)

logger = logging.getLogger("sniffcast.proxy.prefetch")


class ProxyPrefetchMixin:
    if TYPE_CHECKING:
        _prefetch_ahead: int
        _prefetch_local: bool

        async def _send_with_route_failover(
            self, session: StreamSession, target_url: str, headers: dict[str, str]
        ) -> httpx.Response: ...

    def _should_prefetch_url(self, url: str) -> bool:
        if self._prefetch_ahead <= 0:
            return False
        return self._prefetch_local or not is_local_or_lan_url(url)

    def trigger_playlist_lead_prefetch(self, session: StreamSession, playlist_url: str) -> None:
        """Warm the opening segments of a media playlist as soon as the TV fetches the m3u8."""
        lead_ids = session.playlist_lead_segments.get(playlist_url)
        if lead_ids:
            self._schedule_sub_prefetches(session, lead_ids)

    def trigger_ahead_prefetch(self, session: StreamSession, current_sub_id: str) -> None:
        """Prefetch the next N segments ahead of `current_sub_id` concurrently."""
        ahead_ids = session.next_segments.get(current_sub_id)
        if ahead_ids:
            self._schedule_sub_prefetches(session, ahead_ids[: self._prefetch_ahead])

    def _schedule_sub_prefetches(self, session: StreamSession, sub_ids: tuple[str, ...]) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        for sid in sub_ids:
            sub = session.get_sub(sid)
            if sub is None or sub.is_playlist or not self._should_prefetch_url(sub.url):
                continue
            if session.get_cached_segment(sid, ttl=CACHED_SEGMENT_TTL_SEC) is not None:
                continue
            existing = session.inflight_prefetches.get(sid)
            if existing is not None and not existing.done():
                continue

            task = loop.create_task(
                self._prefetch_sub_segment(session, sid, sub.url),
                name=f"proxy-prefetch-{session.stream_id}-{sid}",
            )
            session.inflight_prefetches[sid] = task

            def _cleanup(done_task: asyncio.Task[CachedSegment | None], _sid: str = sid) -> None:
                if session.inflight_prefetches.get(_sid) is done_task:
                    session.inflight_prefetches.pop(_sid, None)

            task.add_done_callback(_cleanup)

    async def _prefetch_sub_segment(
        self,
        session: StreamSession,
        sub_id: str,
        target_url: str,
    ) -> CachedSegment | None:
        cached = session.get_cached_segment(sub_id, ttl=CACHED_SEGMENT_TTL_SEC)
        if cached is not None:
            return cached

        upstream_headers = {**session.headers, "Accept-Encoding": "identity"}
        try:
            resp = await self._send_with_route_failover(session, target_url, upstream_headers)
        except asyncio.CancelledError:
            raise
        except httpx.HTTPError as exc:
            logger.debug("HLS segment prefetch skipped for %s/%s: %s", session.stream_id, sub_id, exc)
            return None
        except Exception:
            return None

        try:
            ct = resp.headers.get("content-type") or ""
            cl = resp.headers.get("content-length")
            if (
                resp.status_code != 200
                or _is_playlist_content_type(ct)
                or (cl and cl.isdigit() and int(cl) > MAX_CACHED_SEGMENT_SINGLE_BYTES)
            ):
                return None

            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_CACHED_SEGMENT_SINGLE_BYTES:
                    return None
                chunks.append(chunk)
        except asyncio.CancelledError:
            raise
        except Exception:
            return None
        finally:
            await resp.aclose()

        if total == 0:
            return None
        data, ct, prefix_len = unwrap_disguised_ts_bytes(b"".join(chunks), ct)
        sub = session.get_sub(sub_id)
        if sub is not None:
            sub.ts_prefix_len = prefix_len
        if prefix_len > 0:
            session.has_disguised_image_ts = True
        entry = CachedSegment(
            data=data,
            content_type=ct,
            extra_headers={h: v for h in ("ETag", "Last-Modified") if (v := resp.headers.get(h))},
        )
        session.put_cached_segment(sub_id, entry)
        return entry

    def build_cached_segment_response(
        self,
        request: Request,
        entry: CachedSegment,
        *,
        target_url: str,
        fallback_mime: str | None,
    ) -> Response:
        """Serve a prefetched HLS segment from RAM with HEAD and Range (206/416) support."""
        headers = {
            "transferMode.dlna.org": "Streaming",
            "contentFeatures.dlna.org": DLNA_CONTENT_FEATURES,
            "Access-Control-Allow-Origin": "*",
            **entry.extra_headers,
        }
        media_type = pick_media_type(entry.content_type, target_url, fallback_mime)
        return bytes_response(request, entry.data, media_type, headers)
