"""4kvm catalog provider: homepage hot list and keyword search HTML parsers."""

from __future__ import annotations

import html
import re
from urllib.parse import urljoin

from backend.catalog.models import CatalogCard, CatalogMediaKind, proxy_poster_url
from backend.catalog.providers.http import fetch_html

_ANCHOR_PLAY_RE = re.compile(
    r'<a\b[^>]*href=["\'](/play/([A-Za-z0-9_-]+))["\'][^>]*>(.*?)</a>',
    re.S | re.I,
)
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.S | re.I)
_ATTR_DATA_SRC_RE = re.compile(r'data-src=["\']([^"\']+)["\']', re.I)
_ATTR_SRC_RE = re.compile(r'(?<!data-)src=["\']([^"\']+)["\']', re.I)
_ATTR_ALT_RE = re.compile(r'alt=["\']([^"\']+)["\']', re.I)
_H3_RE = re.compile(r"<h3\b[^>]*>(.*?)</h3>", re.S | re.I)
_YEAR_RE = re.compile(r">\s*((?:19|20)\d{2})\s*<")
_EPISODE_RE = re.compile(r">\s*((?:更新至|全|第)\s*\d+\s*(?:集|期)[^<]{0,10}|HD|TC|BD|4K|超清|高清)\s*<", re.I)
_VIP_RE = re.compile(r">\s*VIP\s*<", re.I)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG_STRIP_RE.sub("", raw or ""))).strip()


def _extract_poster(block: str, base_url: str) -> tuple[str, str]:
    img_match = _IMG_TAG_RE.search(block)
    if not img_match:
        return "", ""
    tag = img_match.group(0)
    alt_m = _ATTR_ALT_RE.search(tag)
    alt = _clean_text(alt_m.group(1)) if alt_m else ""

    raw_src = ""
    for pattern in (_ATTR_DATA_SRC_RE, _ATTR_SRC_RE):
        src_m = pattern.search(tag)
        if src_m:
            candidate = html.unescape(src_m.group(1)).strip()
            if candidate and "placeholder" not in candidate.lower():
                raw_src = candidate
                break
    if not raw_src:
        return "", alt
    if raw_src.startswith("//"):
        raw_src = f"https:{raw_src}"
    elif raw_src.startswith("/"):
        raw_src = urljoin(f"{base_url}/", raw_src)
    return proxy_poster_url(raw_src), alt


def _parse_cards_from_html(
    page_html: str,
    base_url: str,
    *,
    limit: int = 24,
) -> list[CatalogCard]:
    cards: list[CatalogCard] = []
    seen: set[str] = set()

    for match in _ANCHOR_PLAY_RE.finditer(page_html):
        rel_href = match.group(1)
        play_id = match.group(2)
        if play_id in seen:
            continue

        inner = match.group(3)
        poster_url, alt_title = _extract_poster(inner, base_url)
        h3_m = _H3_RE.search(inner)
        title = _clean_text(h3_m.group(1)) if h3_m else alt_title
        if not title:
            continue

        year_m = _YEAR_RE.search(inner)
        year = year_m.group(1) if year_m else ""

        badge = ""
        ep_m = _EPISODE_RE.search(inner)
        if ep_m:
            badge = _clean_text(ep_m.group(1))
        elif _VIP_RE.search(inner):
            badge = "VIP"

        media_kind: CatalogMediaKind = "drama" if ("集" in badge or "期" in badge) else "movie"
        seen.add(play_id)
        cards.append(
            CatalogCard(
                id=f"4kvm:{play_id}",
                source="4kvm",
                title=title,
                year=year,
                badge=badge,
                poster_url=poster_url,
                detail_url=urljoin(f"{base_url}/", rel_href),
                media_kind=media_kind,
            )
        )
        if len(cards) >= limit:
            break

    return cards


def parse_4kvm_hot_html(page_html: str, base_url: str, *, limit: int = 50) -> list[CatalogCard]:
    """Extract trending cards prioritizing 4kvm's '今天热播' section and backfilling up to limit."""
    start_idx = page_html.find("今天热播")
    snippet = page_html[start_idx:] if start_idx >= 0 else page_html
    vip_idx = snippet.find("vip影片")
    if vip_idx > 0:
        snippet = snippet[:vip_idx]
    cards = _parse_cards_from_html(snippet, base_url, limit=limit)
    if len(cards) >= limit:
        return cards
    seen_ids = {card.id for card in cards}
    for extra in _parse_cards_from_html(page_html, base_url, limit=limit + len(seen_ids)):
        if extra.id in seen_ids:
            continue
        seen_ids.add(extra.id)
        cards.append(extra)
        if len(cards) >= limit:
            break
    return cards


def parse_4kvm_search_html(page_html: str, base_url: str, *, limit: int = 20) -> list[CatalogCard]:
    """Extract search result cards from 4kvm's /search?q=... HTML."""
    return _parse_cards_from_html(page_html, base_url, limit=limit)


async def fetch_4kvm_hot(base_url: str, *, limit: int = 50) -> list[CatalogCard]:
    page_html = await fetch_html(f"{base_url}/", headers={"Referer": f"{base_url}/"})
    return parse_4kvm_hot_html(page_html, base_url, limit=limit)


async def search_4kvm(base_url: str, query: str, *, limit: int = 20) -> list[CatalogCard]:
    page_html = await fetch_html(
        f"{base_url}/search",
        params={"q": query},
        headers={"Referer": f"{base_url}/"},
    )
    return parse_4kvm_search_html(page_html, base_url, limit=limit)
