"""Cilixiong catalog provider: Douban Top250 feed, EmpireCMS search, and magnet detail parser."""

from __future__ import annotations

import html
import re
from urllib.parse import urljoin

from backend.catalog.models import CatalogCard, CatalogMagnetItem, CatalogMediaKind, proxy_poster_url
from backend.catalog.providers.http import fetch_html
from backend.magnet.metadata.uri import extract_info_hash

_CARD_LINK_RE = re.compile(
    r'<a\b[^>]*href=["\'](/(movie|drama)/(\d+)\.html)["\'][^>]*>(.*?)</a>',
    re.S | re.I,
)
_BG_IMG_RE = re.compile(r"background-image\s*:\s*url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)
_TITLE_H2_RE = re.compile(r"<h2\b[^>]*>(.*?)</h2>", re.S | re.I)
_RANK_RE = re.compile(r'<span\b[^>]*class=["\'][^"\']*\brank\b[^"\']*["\'][^>]*>(.*?)</span>', re.S | re.I)
_YEAR_LI_RE = re.compile(r"<li\b[^>]*>\s*((?:19|20)\d{2})\s*</li>", re.S | re.I)
_TOP250_PAGE_RE = re.compile(r"/top250/index_(\d+)\.html", re.I)
_MAGNET_ANCHOR_RE = re.compile(
    r'<a\b[^>]*href=["\'](magnet:\?[^"\']+)["\'][^>]*>(.*?)</a>',
    re.S | re.I,
)
_SIZE_BRACKET_RE = re.compile(r"[\[\(（]\s*(\d+(?:\.\d+)?\s*(?:TB|GB|MB|G|M))\s*[\]\)）]", re.I)
_SIZE_INLINE_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:TB|GB|MB))\b", re.I)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG_STRIP_RE.sub("", raw or ""))).strip()


def _extract_size_label(text: str) -> str:
    m = _SIZE_BRACKET_RE.search(text)
    if m:
        return m.group(1).replace(" ", "").upper()
    m2 = _SIZE_INLINE_RE.search(text)
    if m2:
        return m2.group(1).replace(" ", "").upper()
    return ""


def parse_cilixiong_cards_html(
    page_html: str,
    base_url: str,
    *,
    limit: int = 24,
) -> tuple[list[CatalogCard], int]:
    """Parse movie/drama cards and highest pagination page number from Cilixiong HTML."""
    cards: list[CatalogCard] = []
    seen: set[str] = set()

    for match in _CARD_LINK_RE.finditer(page_html):
        rel_href = match.group(1)
        kind_raw = match.group(2).lower()
        item_num = match.group(3)
        card_key = f"{kind_raw}:{item_num}"
        if card_key in seen:
            continue

        inner = match.group(4)
        title_m = _TITLE_H2_RE.search(inner)
        title = _clean_text(title_m.group(1)) if title_m else ""
        if not title:
            continue

        poster_raw = ""
        bg_m = _BG_IMG_RE.search(inner)
        if bg_m:
            poster_raw = html.unescape(bg_m.group(1)).strip()
            if poster_raw.startswith("//"):
                poster_raw = f"https:{poster_raw}"
            elif poster_raw.startswith("/"):
                poster_raw = urljoin(f"{base_url}/", poster_raw)

        rank_m = _RANK_RE.search(inner)
        rating = _clean_text(rank_m.group(1)) if rank_m else ""
        if rating in ("0", "0.0", "暂无"):
            rating = ""

        year_m = _YEAR_LI_RE.search(inner)
        year = year_m.group(1) if year_m else ""

        media_kind: CatalogMediaKind = "drama" if kind_raw == "drama" else "movie"
        seen.add(card_key)
        cards.append(
            CatalogCard(
                id=f"cilixiong:{card_key}",
                source="cilixiong",
                title=title,
                year=year,
                rating=rating,
                poster_url=proxy_poster_url(poster_raw),
                detail_url=urljoin(f"{base_url}/", rel_href),
                media_kind=media_kind,
            )
        )
        if len(cards) >= limit:
            break

    max_page = 1
    for p_m in _TOP250_PAGE_RE.finditer(page_html):
        try:
            max_page = max(max_page, int(p_m.group(1)))
        except ValueError:
            pass

    return cards, max_page


def parse_cilixiong_detail_magnets_html(page_html: str) -> list[CatalogMagnetItem]:
    """Extract deduplicated magnet links with release names and size badges from detail HTML."""
    items: list[CatalogMagnetItem] = []
    seen_hashes: set[str] = set()

    for match in _MAGNET_ANCHOR_RE.finditer(page_html):
        raw_uri = html.unescape(match.group(1)).strip()
        label = _clean_text(match.group(2))
        if not raw_uri.lower().startswith("magnet:?"):
            continue
        try:
            info_hash = extract_info_hash(raw_uri)
        except ValueError:
            continue
        if info_hash in seen_hashes:
            continue
        seen_hashes.add(info_hash)

        display_name = label or f"磁力资源 ({info_hash[:8]})"
        size_label = _extract_size_label(display_name)
        items.append(
            CatalogMagnetItem(
                uri=raw_uri,
                info_hash=info_hash,
                display_name=display_name,
                size_label=size_label,
            )
        )

    return items


async def fetch_cilixiong_top250(
    base_url: str, *, page: int = 1
) -> tuple[list[CatalogCard], bool, int]:
    safe_page = max(1, int(page))
    path = "/top250/" if safe_page == 1 else f"/top250/index_{safe_page}.html"
    page_html = await fetch_html(
        f"{base_url}{path}",
        headers={"Referer": f"{base_url}/"},
    )
    cards, max_page = parse_cilixiong_cards_html(page_html, base_url, limit=24)
    capped_max = min(30, max_page)
    total_pages = max(safe_page, capped_max) if cards else max(1, capped_max)
    has_more = safe_page < total_pages and len(cards) > 0
    return cards, has_more, total_pages


async def search_cilixiong(base_url: str, query: str, *, limit: int = 20) -> list[CatalogCard]:
    page_html = await fetch_html(
        f"{base_url}/e/search/index.php",
        method="POST",
        data={
            "classid": "1,2",
            "show": "title",
            "tempid": "1",
            "keyboard": query,
        },
        headers={"Referer": f"{base_url}/", "Origin": base_url},
    )
    cards, _ = parse_cilixiong_cards_html(page_html, base_url, limit=limit)
    return cards


async def fetch_cilixiong_detail_magnets(detail_url: str, base_url: str) -> list[CatalogMagnetItem]:
    page_html = await fetch_html(detail_url, headers={"Referer": f"{base_url}/"})
    return parse_cilixiong_detail_magnets_html(page_html)
