"""HLS (.m3u8) rewriting, caching, duration probing, and inspection mixin."""

from __future__ import annotations

import logging
import re
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

import httpx
from fastapi import HTTPException

from backend.core.config import config_manager
from backend.network.cache import invalidate_http_route
from backend.network.router import select_http_route
from backend.network.system_proxy import is_local_or_lan_url
from backend.proxy.models import (
    _BANDWIDTH_RE,
    _PLAYLIST_URI_TAGS,
    _RESOLUTION_RE,
    _TAG_URI_RE,
    _TARGET_DURATION_RE,
    INITIAL_PLAYLIST_PREFETCH_SEGMENTS,
    PREFETCH_AHEAD_SEGMENTS,
    ROUTE_FAILOVER_STATUSES,
    StreamSession,
    _is_hls_url,
    calculate_m3u8_duration,
    normalize_upstream_headers,
)

logger = logging.getLogger("sniffcast.proxy")

_MAX_INSPECT_MANIFEST_CHARS = 1_048_576
_SEPARATE_AUDIO_RE = re.compile(r"#EXT-X-MEDIA:[^\r\n]*TYPE=AUDIO", re.IGNORECASE)


def _hls_http_exception(exc: httpx.HTTPError) -> HTTPException:
    if isinstance(exc, httpx.TimeoutException):
        return HTTPException(status_code=504, detail=f"上游 HLS 请求超时: {exc}")
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        snippet = (exc.response.text or "").strip().replace("\n", " ")[:160]
        return HTTPException(
            status_code=status if 400 <= status < 600 else 502,
            detail=f"上游 HLS 返回错误 HTTP {status}{f' ({snippet})' if snippet else ''}",
        )
    return HTTPException(status_code=502, detail=f"上游 HLS 连接失败: {exc}")


class ProxyM3u8Mixin:
    if TYPE_CHECKING:
        def _build_client(
            self,
            target_url: str,
            *,
            timeout: float | None = None,
            proxy_url: str | None = None,
        ) -> httpx.AsyncClient: ...
        async def _send_with_redirects(
            self,
            client: httpx.AsyncClient,
            method: str,
            url: str,
            headers: dict[str, str],
            *,
            stream: bool = False,
            max_redirects: int = 8,
        ) -> httpx.Response: ...
        async def _resolve_session_proxy(
            self, session: StreamSession, target_url: str | None = None
        ) -> str | None: ...

    def rewrite_m3u8(
        self,
        session: StreamSession,
        playlist_text: str,
        base_url: str,
        proxy_base_url: str | None = None,
    ) -> str:
        """Rewrite every URI inside an HLS playlist to short local proxy sub-URLs."""
        playlist_text = playlist_text.lstrip("\ufeff")
        proxy_base = (proxy_base_url or config_manager.config.base_url()).rstrip("/")

        def _make_proxy_sub(raw_uri: str, *, is_playlist: bool = False) -> tuple[str, str, bool]:
            trimmed = raw_uri.strip()
            if not trimmed or trimmed.lower().startswith("data:"):
                return raw_uri, "", False
            resolved = urljoin(base_url, trimmed)
            playlist_flag = is_playlist or _is_hls_url(resolved)
            sub_id = session.register_sub_url(resolved, is_playlist=playlist_flag)
            return f"{proxy_base}/proxy/{session.stream_id}/sub/{sub_id}", sub_id, playlist_flag

        out_lines: list[str] = []
        init_asset_ids: list[str] = []
        media_seg_ids: list[str] = []
        expect_playlist_uri = False

        for raw_line in playlist_text.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                out_lines.append(raw_line)
                continue

            if stripped.startswith("#"):
                upper = stripped.upper()
                if upper.startswith("#EXT-X-STREAM-INF:"):
                    expect_playlist_uri = True
                    out_lines.append(raw_line)
                    continue

                if "URI=" in upper:
                    tag_is_playlist = any(upper.startswith(tag) for tag in _PLAYLIST_URI_TAGS)

                    def _replace_attr(
                        match: re.Match[str],
                        _is_playlist: bool = tag_is_playlist,
                    ) -> str:
                        prefix, quote, uri_val = match.group(1), match.group(2), match.group(3)
                        rewritten, attr_sub_id, attr_is_playlist = _make_proxy_sub(
                            uri_val,
                            is_playlist=_is_playlist,
                        )
                        if (
                            attr_sub_id
                            and not attr_is_playlist
                            and attr_sub_id not in init_asset_ids
                        ):
                            init_asset_ids.append(attr_sub_id)
                        return f"{prefix}{quote}{rewritten}{quote}"

                    out_lines.append(_TAG_URI_RE.sub(_replace_attr, raw_line))
                else:
                    out_lines.append(raw_line)
                continue

            # Non-comment URI line (segment or variant playlist)
            rewritten_line, seg_sub_id, seg_is_playlist = _make_proxy_sub(
                stripped,
                is_playlist=expect_playlist_uri,
            )
            expect_playlist_uri = False
            if seg_sub_id and not seg_is_playlist:
                media_seg_ids.append(seg_sub_id)
            out_lines.append(rewritten_line)

        if media_seg_ids:
            session.playlist_lead_segments[base_url] = tuple(
                [*init_asset_ids[:2], *media_seg_ids[:INITIAL_PLAYLIST_PREFETCH_SEGMENTS]]
            )
            for idx, sid in enumerate(media_seg_ids):
                while len(session.next_segments) >= session.MAX_SUB_RESOURCES and sid not in session.next_segments:
                    session.next_segments.pop(next(iter(session.next_segments)), None)
                session.next_segments[sid] = tuple(
                    media_seg_ids[idx + 1 : idx + 1 + PREFETCH_AHEAD_SEGMENTS]
                )

        result = "\n".join(out_lines)
        if playlist_text.endswith("\n"):
            result += "\n"
        return result

    async def fetch_text(
        self,
        url: str,
        headers: dict[str, str],
        *,
        timeout: float | None = None,
        proxy_url: str | None = None,
    ) -> tuple[str, str, int]:
        """Fetch an upstream text resource (playlist) with anti-leech headers."""
        req_headers = {**headers, "Accept-Encoding": "identity"}
        async with self._build_client(url, timeout=timeout, proxy_url=proxy_url) as client:
            resp = await self._send_with_redirects(client, "GET", url, req_headers, stream=False)
            resp.raise_for_status()
            return resp.text, str(resp.url), resp.status_code

    @staticmethod
    def _is_cacheable_static_playlist(playlist_text: str) -> bool:
        """Return True for VOD playlists and Master playlists that do not change across HEAD/GET retries."""
        upper = playlist_text.upper()
        return (
            "#EXT-X-ENDLIST" in upper
            or "#EXT-X-PLAYLIST-TYPE:VOD" in upper
            or "#EXT-X-STREAM-INF:" in upper
        )

    async def _fetch_text_with_route_failover(
        self,
        target_url: str,
        headers: dict[str, str],
        *,
        timeout: float | None = None,
        explicit_proxy: str | None = None,
        session: StreamSession | None = None,
    ) -> tuple[str, str, str | None]:
        """Fetch playlist text with 2-attempt route failover on 403/5xx/transport errors."""
        async def _pick_proxy() -> str | None:
            if session is not None:
                return await self._resolve_session_proxy(session, target_url)
            if is_local_or_lan_url(target_url):
                return None
            if explicit_proxy is not None:
                return explicit_proxy
            decision = await select_http_route(target_url, headers=headers, prefer_direct=True)
            return decision.proxy_url if decision.use_proxy else None

        route_proxy = await _pick_proxy()
        for attempt in range(2):
            try:
                text, final_url, _ = await self.fetch_text(target_url, headers, timeout=timeout, proxy_url=route_proxy)
                return text, final_url, route_proxy
            except httpx.HTTPError as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                can_failover = (
                    attempt == 0
                    and explicit_proxy is None
                    and not is_local_or_lan_url(target_url)
                    and (status is None or status in ROUTE_FAILOVER_STATUSES)
                )
                if can_failover and invalidate_http_route(target_url, prefer_direct=True) > 0:
                    new_proxy = await _pick_proxy()
                    if new_proxy != route_proxy:
                        route_proxy = new_proxy
                        continue
                raise
        raise AssertionError("unreachable")  # pragma: no cover

    async def fetch_and_rewrite_m3u8(
        self,
        session: StreamSession,
        target_url: str,
        *,
        proxy_base_url: str | None = None,
    ) -> tuple[str, str]:
        """Fetch an upstream m3u8 playlist and rewrite all URIs (serving cached static VOD/Master in <1ms)."""
        if (
            target_url == session.upstream_url
            and session.cached_manifest
            and self._is_cacheable_static_playlist(session.cached_manifest)
        ):
            base = session.cached_manifest_url or target_url
            return self.rewrite_m3u8(session, session.cached_manifest, base_url=base, proxy_base_url=proxy_base_url), base

        text: str | None = None
        final_url = target_url
        try:
            text, final_url, _ = await self._fetch_text_with_route_failover(target_url, session.headers, session=session)
            if target_url == session.upstream_url and text.strip():
                session.cached_manifest = text
                session.cached_manifest_url = final_url
                session.cached_manifest_at = time.time()
        except httpx.HTTPError as exc:
            logger.warning("Upstream HLS error for stream=%s url=%s: %s", session.stream_id, target_url[:120], exc)
            if target_url == session.upstream_url and session.cached_manifest:
                logger.info("Falling back to cached m3u8 manifest for stream=%s (len=%d)", session.stream_id, len(session.cached_manifest))
                text, final_url = session.cached_manifest, session.cached_manifest_url or target_url
            else:
                raise _hls_http_exception(exc) from exc

        return self.rewrite_m3u8(session, text or "", base_url=final_url, proxy_base_url=proxy_base_url), final_url

    async def inspect_hls(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        *,
        timeout: float = 8.0,
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        """Fetch and inspect an HLS playlist (resolving first variant if Master Playlist)."""
        norm_headers = normalize_upstream_headers(headers)
        text, final_url, _ = await self._fetch_text_with_route_failover(
            url, norm_headers, timeout=timeout, explicit_proxy=proxy_url
        )
        text = text.lstrip("\ufeff")

        variants: list[dict[str, Any]] = []
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.upper().startswith("#EXT-X-STREAM-INF:"):
                bw_match, res_match = _BANDWIDTH_RE.search(line), _RESOLUTION_RE.search(line)
                j = i + 1
                while j < len(lines) and (not lines[j].strip() or lines[j].strip().startswith("#")):
                    j += 1
                if j < len(lines):
                    variants.append(
                        {
                            "uri": urljoin(final_url, lines[j].strip()),
                            "bandwidth": int(bw_match.group(1)) if bw_match else None,
                            "resolution": res_match.group(1) if res_match else None,
                        }
                    )
                    i = j
            i += 1

        is_master = len(variants) > 0
        media_text, media_url = text, final_url
        if is_master:
            try:
                media_text, media_url, _ = await self._fetch_text_with_route_failover(
                    variants[0]["uri"], norm_headers, timeout=timeout, explicit_proxy=proxy_url
                )
            except Exception as exc:
                logger.debug("Could not inspect master variant %s: %s", variants[0]["uri"], exc)
                media_text = ""

        duration = calculate_m3u8_duration(media_text) if media_text else 0.0
        media_lines = media_text.splitlines()
        segment_count = sum(1 for ln in media_lines if ln.strip().upper().startswith("#EXTINF:"))
        target_duration: float | None = None
        for ln in media_lines:
            m = _TARGET_DURATION_RE.match(ln.strip())
            if m:
                target_duration = float(m.group(1))
                break

        encrypted = any(
            ln.strip().upper().startswith("#EXT-X-KEY:") and "METHOD=NONE" not in ln.upper() for ln in media_lines
        )
        is_live = bool(media_text) and "#EXT-X-ENDLIST" not in media_text.upper()

        return {
            "url": final_url,
            "media_playlist_url": media_url,
            "is_master": is_master,
            "duration": duration,
            "segment_count": segment_count,
            "target_duration": target_duration,
            "encrypted": encrypted,
            "is_live": is_live,
            "variants": variants,
            "manifest_text": text if len(text) <= _MAX_INSPECT_MANIFEST_CHARS else None,
            "has_separate_audio": bool(_SEPARATE_AUDIO_RE.search(text)),
        }

    async def probe_hls_duration(self, session: StreamSession, *, timeout: float = 2.5) -> float | None:
        """Best-effort HLS duration probe for DLNA seek/progress metadata (prefers cached manifest)."""
        if session.cached_manifest:
            dur = calculate_m3u8_duration(session.cached_manifest)
            if dur > 0:
                session.duration = dur
                return dur

        try:
            route_proxy = await self._resolve_session_proxy(session)
            info = await self.inspect_hls(session.upstream_url, session.headers, timeout=timeout, proxy_url=route_proxy)
            dur = float(info.get("duration") or 0.0)
            if dur > 0:
                session.duration = dur
                return dur
        except Exception as exc:
            logger.warning("HLS duration probe skipped for %s: %s", session.stream_id, exc)
        return None
