"""Data models and URL helpers for built-in movie catalog feeds and dual-source search."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import quote, urlparse

from pydantic import BaseModel, Field

DEFAULT_4KVM_URL = "https://www.4kvm.net"
DEFAULT_CILIXIONG_URL = "https://www.cilixiong.org"

CatalogFeedKind = Literal["douban_top250", "imdb_top250", "monthly_hot", "hot", "latest_movies", "latest_tv"]
CatalogResolveMode = Literal["aggregate", "source_only"]
CatalogSourceKind = Literal["4kvm", "cilixiong"]
CatalogMediaKind = Literal["movie", "drama", "unknown"]

_ROMAN_TRANSLATIONS = str.maketrans({"Ⅰ": "1", "Ⅱ": "2", "Ⅲ": "3", "Ⅳ": "4", "Ⅴ": "5"})
_PUNCT_RE = re.compile(r"[\s\-_:：·,，.。!?！？/\\()（）\[\]【】'\"`]+")
_SEASON_TOKEN_PATTERN = r"(?:第\s*[一二三四五六七八九十\d]+\s*季|(?<![A-Za-z0-9])(?:season\s*\d+|s0?\d+))"
_SEASON_SUFFIX_RE = re.compile(
    rf"[\s\-_:：·/]*(?:"
    rf"\(\s*{_SEASON_TOKEN_PATTERN}\s*\)"
    rf"|（\s*{_SEASON_TOKEN_PATTERN}\s*）"
    rf"|\[\s*{_SEASON_TOKEN_PATTERN}\s*\]"
    rf"|【\s*{_SEASON_TOKEN_PATTERN}\s*】"
    rf"|{_SEASON_TOKEN_PATTERN}"
    rf")\s*$",
    re.IGNORECASE,
)


def _format_origin(scheme: str, hostname: str, port: int | None) -> str:
    host = f"[{hostname}]" if ":" in hostname else hostname
    default_port = 443 if scheme == "https" else 80
    if port is not None and port != default_port:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def parse_site_origin(raw: str | None) -> str | None:
    """Parse a user-supplied site URL into a credential-free scheme://host[:port] origin, or None."""
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        return None
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    return _format_origin(scheme, parsed.hostname.lower(), port)


def normalize_site_url(raw: str | None, default_url: str) -> str:
    """Normalize a configured catalog site origin (scheme + host[:port])."""
    return parse_site_origin(raw) or default_url


def url_matches_origin(url: str, origin: str) -> bool:
    """Return True if `url` shares scheme, hostname, and effective port with `origin`."""
    parsed_url = urlparse((url or "").strip())
    parsed_origin = urlparse((origin or "").strip())
    if not parsed_url.hostname or not parsed_origin.hostname:
        return False
    if parsed_url.scheme.lower() != parsed_origin.scheme.lower():
        return False
    if parsed_url.hostname.lower() != parsed_origin.hostname.lower():
        return False
    url_port = parsed_url.port or (443 if parsed_url.scheme.lower() == "https" else 80)
    origin_port = parsed_origin.port or (443 if parsed_origin.scheme.lower() == "https" else 80)
    return url_port == origin_port


def proxy_poster_url(raw_url: str | None) -> str:
    """Wrap a remote http(s) poster URL behind the gateway poster proxy endpoint."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return f"/api/catalog/poster?url={quote(cleaned, safe='')}"


def normalize_title_for_match(title: str) -> str:
    """Normalize movie/drama titles for loose cross-site matching."""
    text = (title or "").strip().translate(_ROMAN_TRANSLATIONS).lower()
    text = re.sub(r"\bii\b", "2", text)
    text = re.sub(r"\biii\b", "3", text)
    return _PUNCT_RE.sub("", text)


def strip_season_suffix(title: str) -> str:
    """Strip a trailing seasonal suffix (e.g. '第二季', 'Season 2', 'S02') from a drama title."""
    cleaned = (title or "").strip()
    if not cleaned:
        return ""
    return _SEASON_SUFFIX_RE.sub("", cleaned).strip()


def title_match_score(target_title: str, candidate_title: str, target_year: str = "", candidate_year: str = "") -> int:
    """Score how closely a candidate title matches the target title (higher is better)."""
    a = normalize_title_for_match(target_title)
    b = normalize_title_for_match(candidate_title)
    if not a or not b:
        return 0

    score = 0
    if a == b:
        score = 100
    elif b.startswith(a) or a.startswith(b):
        score = 70 - min(25, abs(len(a) - len(b)) * 3)
    elif a in b or b in a:
        score = 50 - min(20, abs(len(a) - len(b)) * 2)
    else:
        shared = sum(1 for ch in set(a) if ch in b)
        ratio = shared / max(len(set(a)), 1)
        if ratio >= 0.6:
            score = int(ratio * 35)

    if score > 0 and target_year and candidate_year:
        if target_year.strip() == candidate_year.strip():
            score += 18
        else:
            score -= 6
    return max(0, score)


class CatalogCard(BaseModel):
    id: str
    source: CatalogSourceKind
    title: str
    year: str = ""
    rating: str = ""
    badge: str = ""
    poster_url: str = ""
    detail_url: str
    media_kind: CatalogMediaKind = "unknown"


class CatalogMagnetItem(BaseModel):
    uri: str
    info_hash: str
    display_name: str
    size_label: str = ""


class CatalogYouTubeItem(BaseModel):
    id: str
    title: str
    channel: str = ""
    duration_sec: int = 0
    view_count: int = 0
    thumbnail_url: str = ""
    url: str
    is_playlist: bool = False
    playlist_count: int = 0


class CatalogEpisodeItem(BaseModel):
    id: str
    season: int = 1
    episode: int = 0
    label: str
    url: str


class CatalogWatchedProgress(BaseModel):
    series_key: str
    watched_urls: list[str] = Field(default_factory=list)
    last_episode_url: str = ""
    last_episode_label: str = ""
    updated_at: float = 0.0


class CatalogWatchedRequest(BaseModel):
    series_key: str = Field(min_length=1, max_length=300)
    episode_url: str = Field(min_length=1, max_length=1500)
    episode_label: str = Field(default="", max_length=120)
    watched: bool = True


def build_series_key(primary_4kvm_url: str, title: str, fallback_url: str = "") -> str:
    """Compute a stable cross-entry series key for watched episode persistence."""
    clean_4kvm = (primary_4kvm_url or "").strip()
    if clean_4kvm:
        return f"4kvm:{clean_4kvm}"
    norm_title = normalize_title_for_match(title)
    if norm_title:
        return f"title:{norm_title}"
    clean_fallback = (fallback_url or "").strip()
    return f"url:{clean_fallback}" if clean_fallback else ""


def validate_watched_episode_url(raw_url: str) -> str:
    """Validate an episode URL stored for watched-progress markers (no SSRF fetch)."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise ValueError("剧集链接不能为空")
    if cleaned.startswith("/") and not cleaned.startswith("//"):
        return cleaned
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("剧集链接必须为有效的 http(s) 地址")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("剧集链接不能包含账号凭据")
    return cleaned


def rank_catalog_matches(
    target_title: str,
    target_year: str,
    items: list[CatalogCard],
    *,
    limit: int = 6,
    min_score: int = 1,
) -> list[CatalogCard]:
    """Rank candidate cards by title/year similarity score preserving tie order."""
    scored = [
        (score, -idx, item)
        for idx, item in enumerate(items)
        if (score := title_match_score(target_title, item.title, target_year, item.year)) >= min_score
    ]
    scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    return [entry[2] for entry in scored[:limit]]


def pick_best_synopsis(cili_synopsis: str, kvm_synopsis: str) -> str:
    if cili_synopsis and len(cili_synopsis) >= len(kvm_synopsis):
        return cili_synopsis
    return kvm_synopsis or cili_synopsis


def infer_detail_media_kind(
    episodes: list[CatalogEpisodeItem],
    matched_kind: CatalogMediaKind,
    online_items: list[CatalogCard],
    magnet_links: list[CatalogMagnetItem],
) -> CatalogMediaKind:
    if len(episodes) > 1:
        return "drama"
    if matched_kind != "unknown":
        return matched_kind
    return "movie" if (online_items or magnet_links) else "unknown"


def build_cached_feed_response(
    feed: CatalogFeedKind,
    safe_page: int,
    payload: dict[str, object],
    torr_ready: bool,
    *,
    error: str | None = None,
) -> CatalogFeedResponse:
    has_more = bool(payload.get("has_more", False))
    raw_total = payload.get("total_pages")
    total = int(raw_total) if isinstance(raw_total, (int, float, str)) and raw_total else (safe_page + 1 if has_more else safe_page)
    raw_items = payload.get("items")
    cards = [CatalogCard(**item) for item in raw_items] if isinstance(raw_items, list) else []
    return CatalogFeedResponse(
        feed=feed,
        page=safe_page,
        total_pages=max(safe_page, total),
        has_more=has_more,
        items=cards,
        cached=True,
        error=error,
        torrserver_available=torr_ready,
    )


class CatalogFeedResponse(BaseModel):
    feed: CatalogFeedKind
    page: int = 1
    total_pages: int = 1
    has_more: bool = False
    items: list[CatalogCard] = Field(default_factory=list)
    cached: bool = False
    error: str | None = None
    torrserver_available: bool = False


class CatalogSearchResponse(BaseModel):
    query: str
    online_items: list[CatalogCard] = Field(default_factory=list)
    magnet_items: list[CatalogCard] = Field(default_factory=list)
    youtube_items: list[CatalogYouTubeItem] = Field(default_factory=list)
    youtube_has_more: bool = False
    errors: dict[str, str] = Field(default_factory=dict)
    torrserver_available: bool = False


class CatalogYouTubePageResponse(BaseModel):
    query: str
    offset: int = 0
    limit: int = 18
    items: list[CatalogYouTubeItem] = Field(default_factory=list)
    has_more: bool = False
    error: str | None = None


class CatalogSearchHistoryItem(BaseModel):
    query: str
    updated_at: float = 0.0


class CatalogSearchHistoryResponse(BaseModel):
    items: list[CatalogSearchHistoryItem] = Field(default_factory=list)


def resolve_catalog_source_origin(
    clean_title: str, clean_url: str, raw_source: str, url_4kvm: str, url_cilixiong: str
) -> str:
    """Infer and validate the configured catalog source origin for a detail request."""
    resolved = raw_source.strip()
    if clean_url:
        if not resolved:
            resolved = (
                "4kvm"
                if url_matches_origin(clean_url, url_4kvm)
                else "cilixiong"
                if url_matches_origin(clean_url, url_cilixiong)
                else ""
            )
        if resolved == "4kvm" and not url_matches_origin(clean_url, url_4kvm):
            raise ValueError("详情链接域名与已配置的 4k影视 站点不一致")
        if resolved == "cilixiong" and not url_matches_origin(clean_url, url_cilixiong):
            raise ValueError("详情链接域名与已配置的磁力熊站点不一致")
    if not clean_title and not (resolved in ("4kvm", "cilixiong") and clean_url):
        raise ValueError("请提供影片标题或已配置站点的有效详情链接")
    return resolved


def build_youtube_page_response(
    query: str,
    all_items: list[CatalogYouTubeItem],
    *,
    offset: int,
    limit: int,
    exhausted: bool,
    max_results: int,
) -> CatalogYouTubePageResponse:
    target_end = min(max_results, offset + limit)
    sliced = all_items[offset:target_end]
    has_more = (not exhausted or len(all_items) > target_end) and target_end < max_results
    return CatalogYouTubePageResponse(
        query=query, offset=offset, limit=limit, items=sliced, has_more=has_more
    )


class CatalogDetailResponse(BaseModel):
    title: str
    year: str = ""
    rating: str = ""
    poster_url: str = ""
    series_key: str = ""
    media_kind: CatalogMediaKind = "unknown"
    synopsis: str = ""
    release_date: str = ""
    aliases: str = ""
    cast: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    episodes: list[CatalogEpisodeItem] = Field(default_factory=list)
    seasons: list[int] = Field(default_factory=list)
    watched_episode_urls: list[str] = Field(default_factory=list)
    last_watched_episode_url: str = ""
    last_watched_episode_label: str = ""
    online_items: list[CatalogCard] = Field(default_factory=list)
    magnet_links: list[CatalogMagnetItem] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)
    torrserver_available: bool = False


class CatalogSiteConnectivityStatus(BaseModel):
    id: Literal["4kvm", "cilixiong", "youtube"]
    label: str
    url: str
    ok: bool
    status_code: int | None = None
    latency_ms: float | None = None
    route: Literal["direct", "proxy"] = "direct"
    error: str | None = None


class CatalogConnectivityResponse(BaseModel):
    checked_at: float
    system_proxy: str | None = None
    all_ok: bool
    sources: list[CatalogSiteConnectivityStatus] = Field(default_factory=list)
