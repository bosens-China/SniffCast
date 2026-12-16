"""Data models and URL helpers for built-in movie catalog feeds and dual-source search."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import quote, urlparse

from pydantic import BaseModel, Field

DEFAULT_4KVM_URL = "https://www.4kvm.net"
DEFAULT_CILIXIONG_URL = "https://www.cilixiong.org"

CatalogFeedKind = Literal["douban_top250", "hot"]
CatalogSourceKind = Literal["4kvm", "cilixiong"]
CatalogMediaKind = Literal["movie", "drama", "unknown"]

_ROMAN_TRANSLATIONS = str.maketrans({"Ⅰ": "1", "Ⅱ": "2", "Ⅲ": "3", "Ⅳ": "4", "Ⅴ": "5"})
_PUNCT_RE = re.compile(r"[\s\-_:：·,，.。!?！？/\\()（）\[\]【】'\"`]+")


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
    errors: dict[str, str] = Field(default_factory=dict)
    torrserver_available: bool = False


class CatalogDetailResponse(BaseModel):
    title: str
    year: str = ""
    rating: str = ""
    poster_url: str = ""
    online_items: list[CatalogCard] = Field(default_factory=list)
    magnet_links: list[CatalogMagnetItem] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)
    torrserver_available: bool = False
