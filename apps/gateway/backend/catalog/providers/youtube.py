"""YouTube catalog search provider powered by yt-dlp flat extraction."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import yt_dlp

from backend.catalog.models import CatalogYouTubeItem, proxy_poster_url
from backend.network.cache import invalidate_http_route
from backend.youtube.extract.extractor import _resolve_youtube_route
from backend.youtube.models import YOUTUBE_ROUTE_PROBE_URL

_YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_CHANNEL_URL_MARKERS = ("/channel/", "/c/", "/user/", "youtube.com/@")

YOUTUBE_SEARCH_TIMEOUT_SEC = 12.0
YOUTUBE_SEARCH_RETRY_TIMEOUT_SEC = 8.0
YOUTUBE_DEFAULT_PAGE_SIZE = 18
YOUTUBE_MAX_RESULTS = 72
YOUTUBE_FETCH_BUFFER = 8


def _safe_int(value: Any) -> int:
    try:
        if value is None or isinstance(value, bool):
            return 0
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def _is_channel_entry(raw_url: str, vid: str, ie_key: str, is_playlist: bool) -> bool:
    lower_url = raw_url.lower()
    if any(marker in lower_url for marker in _CHANNEL_URL_MARKERS):
        return True
    if not is_playlist and ie_key == "youtubetab":
        return True
    if not is_playlist and bool(_YOUTUBE_CHANNEL_ID_RE.fullmatch(vid)):
        return True
    return False


def _pick_thumbnail_url(entry: dict[str, Any], video_id: str) -> str:
    thumbnails = entry.get("thumbnails")
    if isinstance(thumbnails, list):
        for item in reversed(thumbnails):
            if isinstance(item, dict):
                candidate = str(item.get("url") or "").strip()
                if candidate.startswith(("http://", "https://")):
                    return candidate
    raw_thumb = str(entry.get("thumbnail") or "").strip()
    if raw_thumb.startswith(("http://", "https://")):
        return raw_thumb
    if _YOUTUBE_VIDEO_ID_RE.fullmatch(video_id):
        return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return ""


def parse_youtube_search_entries(entries: list[Any], *, limit: int = 12) -> list[CatalogYouTubeItem]:
    """Normalize yt-dlp flat search entries into castable single-video CatalogYouTubeItem records."""
    items: list[CatalogYouTubeItem] = []
    seen_urls: set[str] = set()
    safe_limit = max(1, int(limit))

    for raw in entries:
        if not isinstance(raw, dict):
            continue
        vid = str(raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        if not title:
            continue

        ie_key = str(raw.get("ie_key") or "").lower()
        entry_type = str(raw.get("_type") or "").lower()
        raw_url = str(raw.get("url") or raw.get("webpage_url") or "").strip()
        is_playlist = (
            entry_type == "playlist"
            or "playlist" in ie_key
            or ("youtube.com/playlist" in raw_url.lower() and "list=" in raw_url.lower())
        )
        if is_playlist or _is_channel_entry(raw_url, vid, ie_key, is_playlist):
            continue
        if not _YOUTUBE_VIDEO_ID_RE.fullmatch(vid):
            continue

        url = raw_url if raw_url.startswith(("http://", "https://")) else f"https://www.youtube.com/watch?v={vid}"
        if url in seen_urls:
            continue
        seen_urls.add(url)

        channel = str(raw.get("channel") or raw.get("uploader") or "").strip()
        thumb_raw = _pick_thumbnail_url(raw, vid)
        items.append(
            CatalogYouTubeItem(
                id=vid,
                title=title,
                channel=channel,
                duration_sec=_safe_int(raw.get("duration")),
                view_count=_safe_int(raw.get("view_count")),
                thumbnail_url=proxy_poster_url(thumb_raw),
                url=url,
                is_playlist=False,
                playlist_count=0,
            )
        )
        if len(items) >= safe_limit:
            break

    return items


def _search_youtube_sync(query: str, limit: int, proxy_url: str | None) -> list[Any]:
    clean_proxy = (proxy_url or "").strip()
    ydl_opts: dict[str, Any] = {
        "extract_flat": "in_playlist",
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "socket_timeout": 10,
        "retries": 1,
        "proxy": clean_proxy,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    if not isinstance(info, dict):
        return []
    entries = info.get("entries")
    return list(entries) if isinstance(entries, list) else []


async def search_youtube(query: str, *, limit: int = YOUTUBE_DEFAULT_PAGE_SIZE) -> list[CatalogYouTubeItem]:
    """Search YouTube via yt-dlp extract_flat with bounded timeout and route invalidation retry."""
    clean_q = (query or "").strip()
    if not clean_q:
        return []
    safe_limit = max(1, min(YOUTUBE_MAX_RESULTS + 1, int(limit)))
    fetch_count = min(YOUTUBE_MAX_RESULTS + YOUTUBE_FETCH_BUFFER, safe_limit + YOUTUBE_FETCH_BUFFER)
    timeout_sec = YOUTUBE_SEARCH_TIMEOUT_SEC + (4.0 if fetch_count > 30 else 0.0)
    proxy_url, _route = await _resolve_youtube_route()
    try:
        entries = await asyncio.wait_for(
            asyncio.to_thread(_search_youtube_sync, clean_q, fetch_count, proxy_url),
            timeout=timeout_sec,
        )
    except Exception:
        invalidate_http_route(YOUTUBE_ROUTE_PROBE_URL, prefer_direct=False)
        next_proxy, _next_route = await _resolve_youtube_route()
        if next_proxy == proxy_url:
            raise
        entries = await asyncio.wait_for(
            asyncio.to_thread(_search_youtube_sync, clean_q, fetch_count, next_proxy),
            timeout=YOUTUBE_SEARCH_RETRY_TIMEOUT_SEC + (3.0 if fetch_count > 30 else 0.0),
        )
    return parse_youtube_search_entries(entries, limit=safe_limit)
