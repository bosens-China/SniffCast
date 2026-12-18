"""Cilixiong catalog provider: Douban Top250 feed, EmpireCMS search, and magnet detail parser."""

from __future__ import annotations

import html
import logging
import math
import re
from urllib.parse import urljoin

from backend.catalog.models import CatalogCard, CatalogMagnetItem, CatalogMediaKind, proxy_poster_url
from backend.catalog.providers.http import fetch_html
from backend.magnet.metadata.uri import extract_info_hash

logger = logging.getLogger("sniffcast.catalog")

DEFAULT_TOP250_PAGE_SIZE = 50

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


def _top250_path(upstream_page: int) -> str:
    return "/top250/" if upstream_page == 1 else f"/top250/index_{upstream_page}.html"


async def fetch_cilixiong_top250(
    base_url: str, *, page: int = 1, page_size: int = DEFAULT_TOP250_PAGE_SIZE
) -> tuple[list[CatalogCard], bool, int, bool]:
    safe_page = max(1, int(page))
    safe_size = max(1, int(page_size))
    first_upstream = (safe_page - 1) * 2 + 1
    if first_upstream > 30:
        return [], False, 15, False
    second_upstream = first_upstream + 1

    first_html = await fetch_html(
        f"{base_url}{_top250_path(first_upstream)}",
        headers={"Referer": f"{base_url}/"},
    )
    cards, max_page = parse_cilixiong_cards_html(first_html, base_url, limit=safe_size)
    capped_upstream_max = min(30, max_page)
    partial = False

    if len(cards) < safe_size and second_upstream <= capped_upstream_max:
        try:
            second_html = await fetch_html(
                f"{base_url}{_top250_path(second_upstream)}",
                headers={"Referer": f"{base_url}/"},
            )
        except Exception as exc:
            partial = True
            logger.warning(
                "Cilixiong top250 secondary upstream page %d failed, returning partial page: %s",
                second_upstream,
                exc,
            )
        else:
            more_cards, max_page_2 = parse_cilixiong_cards_html(second_html, base_url, limit=safe_size)
            capped_upstream_max = min(30, max(capped_upstream_max, max_page_2))
            seen_ids = {card.id for card in cards}
            for card in more_cards:
                if card.id in seen_ids:
                    continue
                seen_ids.add(card.id)
                cards.append(card)
                if len(cards) >= safe_size:
                    break

    logical_total = max(1, math.ceil(capped_upstream_max / 2))
    total_pages = max(safe_page, logical_total) if cards else logical_total
    has_more = safe_page < total_pages and len(cards) > 0
    return cards, has_more, total_pages, partial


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
