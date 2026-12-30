"""yt-dlp metadata extraction with route racing, TTL caching, and SponsorBlock fetching."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
import yt_dlp

from backend.network.cache import invalidate_http_route
from backend.network.router import select_http_route
from backend.sniff.models import validate_public_http_url_async
from backend.youtube.extract.formats import (
    _has_audio,
    _has_video,
    _normalized_tier_height,
    _safe_float,
    _safe_int,
    extract_youtube_video_id,
    select_best_streams,
)
from backend.youtube.extract.sponsorblock import parse_sponsorblock_segments
from backend.youtube.models import (
    DEFAULT_SPONSORBLOCK_CATEGORIES,
    SPONSORBLOCK_API_URL,
    YOUTUBE_EXTRACT_TIMEOUT_SEC,
    YOUTUBE_INFO_CACHE_MAX_SIZE,
    YOUTUBE_INFO_CACHE_TTL_SEC,
    YOUTUBE_ROUTE_PROBE_URL,
    SponsorSegment,
    YouTubeVideoInfo,
    _CachedVideoInfo,
)

logger = logging.getLogger("sniffcast.youtube")

_ALLOWED_YOUTUBE_HOSTS = frozenset({
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "music.youtube.com",
    "youtube-nocookie.com",
})

_extract_info_cache: dict[tuple[str, str], _CachedVideoInfo] = {}
_extract_info_inflight: dict[tuple[str, str], asyncio.Task[dict[str, Any]]] = {}


def is_valid_youtube_url(url: str) -> bool:
    """Return True when `url` is an http(s) URL hosted on an official YouTube domain."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host in _ALLOWED_YOUTUBE_HOSTS


async def validate_youtube_url_async(url: str) -> str:
    """Validate that `url` is a public http(s) YouTube URL (SSRF + host allowlist)."""
    clean = await validate_public_http_url_async(url)
    if not is_valid_youtube_url(clean):
        raise ValueError("仅支持有效的 YouTube 视频链接 (youtube.com / youtu.be)")
    return clean


def clear_extract_info_cache() -> None:
    """Clear yt-dlp raw info cache and in-flight map (mainly for tests)."""
    _extract_info_cache.clear()
    _extract_info_inflight.clear()


async def _resolve_youtube_route(
    explicit_proxy: str | None = None,
) -> tuple[str | None, Literal["direct", "proxy"]]:
    """Resolve YouTube route via network_router (or honor explicit proxy override in tests)."""
    if explicit_proxy is not None:
        clean = explicit_proxy.strip() or None
        return clean, ("proxy" if clean else "direct")

    try:
        decision = await select_http_route(YOUTUBE_ROUTE_PROBE_URL, prefer_direct=False)
        if decision.use_proxy and decision.proxy_url:
            clean = decision.proxy_url.strip() or None
            return clean, ("proxy" if clean else "direct")
        return None, "direct"
    except Exception as exc:
        logger.debug("YouTube route selection failed, defaulting to direct: %s", exc)
        return None, "direct"


def _extract_info_sync(
    url: str,
    proxy_url: str | None,
    cookies_txt: str | None = None,
) -> dict[str, Any]:
    node_bin = shutil.which("node")
    js_runtimes: dict[str, dict[str, Any]] = {"node": {"path": node_bin} if node_bin else {}}

    clean_proxy = (proxy_url or "").strip()
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "noplaylist": True,
        "skip_download": True,
        "check_formats": False,
        "socket_timeout": 15,
        "retries": 2,
        "js_runtimes": js_runtimes,
        # Explicitly pass "" on direct route so yt-dlp does not silently inherit OS system proxy
        "proxy": clean_proxy,
    }

    temp_cookie_path: str | None = None
    try:
        if cookies_txt and cookies_txt.strip():
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".txt",
                delete=False,
            ) as tmp_cookie:
                tmp_cookie.write(cookies_txt)
                temp_cookie_path = tmp_cookie.name
            ydl_opts["cookiefile"] = temp_cookie_path

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    finally:
        if temp_cookie_path:
            try:
                Path(temp_cookie_path).unlink(missing_ok=True)
            except OSError:
                pass

    if not isinstance(info, dict):
        raise ValueError("yt-dlp 未返回有效的视频信息")

    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        if not entries:
            raise ValueError("该链接播放列表为空，无法提取视频流")
        info = entries[0]

    return info


async def _fetch_raw_video_info_cached(
    clean_url: str,
    resolved_proxy: str | None,
    cookies_txt: str | None,
    *,
    bypass_cache: bool = False,
    timeout: float = YOUTUBE_EXTRACT_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Run yt-dlp extraction with 5-min TTL cache, in-flight deduplication, and bounded timeout."""
    video_key = extract_youtube_video_id(clean_url) or clean_url
    route_key = (resolved_proxy or "").strip() or "direct"
    cache_key = (video_key, route_key)
    now = time.monotonic()

    if not bypass_cache:
        cached = _extract_info_cache.get(cache_key)
        if cached is not None:
            if now < cached.expires_at:
                return cached.info
            _extract_info_cache.pop(cache_key, None)

        inflight = _extract_info_inflight.get(cache_key)
        if inflight is not None and not inflight.done():
            try:
                return await asyncio.wait_for(asyncio.shield(inflight), timeout=timeout)
            except asyncio.TimeoutError as exc:
                raise TimeoutError("YouTube 视频解析超时，请检查网络连接或稍后重试") from exc

    async def _run_extract() -> dict[str, Any]:
        raw = await asyncio.to_thread(_extract_info_sync, clean_url, resolved_proxy, cookies_txt)
        _extract_info_cache[cache_key] = _CachedVideoInfo(
            info=raw,
            expires_at=time.monotonic() + YOUTUBE_INFO_CACHE_TTL_SEC,
        )
        while len(_extract_info_cache) > YOUTUBE_INFO_CACHE_MAX_SIZE:
            oldest_k = next(iter(_extract_info_cache))
            _extract_info_cache.pop(oldest_k, None)
        return raw

    task: asyncio.Task[dict[str, Any]] = asyncio.create_task(
        _run_extract(),
        name=f"yt-extract-{video_key[:11]}",
    )
    if not bypass_cache:
        _extract_info_inflight[cache_key] = task

    def _cleanup_inflight(done_task: asyncio.Task[dict[str, Any]]) -> None:
        if _extract_info_inflight.get(cache_key) is done_task:
            _extract_info_inflight.pop(cache_key, None)
        if not done_task.cancelled():
            # Retrieve exception to avoid "Task exception was never retrieved" warnings if waiter timed out
            try:
                done_task.exception()
            except Exception:
                pass

    task.add_done_callback(_cleanup_inflight)

    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except asyncio.TimeoutError as exc:
        if _extract_info_inflight.get(cache_key) is task:
            _extract_info_inflight.pop(cache_key, None)
        raise TimeoutError("YouTube 视频解析超时，请检查网络连接或稍后重试") from exc


async def extract_video_info(
    url: str,
    quality: str = "4k",
    *,
    proxy_url: str | None = None,
    prefer_fmp4: bool = False,
    cookies_txt: str | None = None,
    bypass_cache: bool = False,
    extract_timeout: float = YOUTUBE_EXTRACT_TIMEOUT_SEC,
) -> YouTubeVideoInfo:
    """Extract ad-free YouTube stream URLs in a worker thread using yt-dlp."""
    clean_url = await validate_youtube_url_async(url)

    resolved_proxy, _route = await _resolve_youtube_route(proxy_url)
    try:
        info = await _fetch_raw_video_info_cached(
            clean_url,
            resolved_proxy,
            cookies_txt,
            bypass_cache=bypass_cache,
            timeout=extract_timeout,
        )
    except Exception:
        if proxy_url is None and invalidate_http_route(YOUTUBE_ROUTE_PROBE_URL, prefer_direct=False) > 0:
            new_proxy, _ = await _resolve_youtube_route(None)
            if new_proxy != resolved_proxy:
                info = await _fetch_raw_video_info_cached(
                    clean_url,
                    new_proxy,
                    cookies_txt,
                    bypass_cache=True,
                    timeout=extract_timeout,
                )
            else:
                raise
        else:
            raise
    streams = select_best_streams(info, quality=quality, prefer_fmp4=prefer_fmp4)

    available = [
        f for f in (info.get("formats") or [])
        if isinstance(f, dict) and str(f.get("url") or "").startswith(("https://", "http://"))
    ]
    has_audio_only = any(_has_audio(f) and not _has_video(f) for f in available)
    heights = sorted(
        {
            tier_h
            for f in available
            if _has_video(f) and (has_audio_only or _has_audio(f))
            and (tier_h := _normalized_tier_height(_safe_int(f.get("width")), _safe_int(f.get("height")))) > 0
        },
        reverse=True,
    )

    video_id = str(info.get("id") or extract_youtube_video_id(clean_url) or "")
    return YouTubeVideoInfo(
        video_id=video_id,
        url=str(info.get("webpage_url") or clean_url),
        title=str(info.get("title") or "YouTube Video"),
        uploader=str(info.get("uploader") or info.get("channel") or ""),
        duration=_safe_float(info.get("duration"), 0.0),
        thumbnail=str(info.get("thumbnail") or ""),
        requested_quality=(quality or "4k").lower(),
        streams=streams,
        available_heights=heights,
        is_live=bool(info.get("is_live")),
    )


async def fetch_sponsorblock_segments(
    video_id: str,
    *,
    categories: tuple[str, ...] = DEFAULT_SPONSORBLOCK_CATEGORIES,
    proxy_url: str | None = None,
    timeout: float = 5.0,
) -> list[SponsorSegment]:
    """Query SponsorBlock for skippable segments. Never raises; returns [] on 404/error."""
    clean_id = (video_id or "").strip()
    if not clean_id:
        return []

    resolved_proxy, _route = await _resolve_youtube_route(proxy_url)
    clean_proxy = (resolved_proxy or "").strip() or None
    params = {
        "videoID": clean_id,
        "categories": json.dumps(list(categories), separators=(",", ":")),
    }

    try:
        async with httpx.AsyncClient(
            proxy=clean_proxy,
            trust_env=False,
            timeout=timeout,
            follow_redirects=True,
        ) as client:
            resp = await client.get(SPONSORBLOCK_API_URL, params=params)
        if resp.status_code == 404:
            return []
        if resp.status_code != 200:
            logger.debug("SponsorBlock HTTP %s for %s", resp.status_code, clean_id)
            return []
        return parse_sponsorblock_segments(resp.json())
    except Exception as exc:
        logger.debug("SponsorBlock lookup skipped for %s: %s", clean_id, exc)
        return []
