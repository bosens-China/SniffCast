"""Cilixiong catalog provider: Douban Top250 feed, EmpireCMS search, and magnet detail parser."""

from __future__ import annotations

import html
import json
import logging
import math
import re
from dataclasses import dataclass, field
from typing import Any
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
_TOP250_PAGE_RE = re.compile(r"/(?:top250|s/imdbtop250)/index_(\d+)\.html", re.I)
_MONTHLY_LINK_RE = re.compile(r'<a\b[^>]*href=["\'](/(movie|drama)/(\d+)\.html)["\'][^>]*>(.*?)</a>', re.S | re.I)
_MAGNET_ANCHOR_RE = re.compile(
    r'<a\b[^>]*href=["\'](magnet:\?[^"\']+)["\'][^>]*>(.*?)</a>',
    re.S | re.I,
)
_SIZE_BRACKET_RE = re.compile(r"[\[\(（]\s*(\d+(?:\.\d+)?\s*(?:TB|GB|MB|G|M))\s*[\]\)）]", re.I)
_SIZE_INLINE_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:TB|GB|MB))\b", re.I)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_JSON_LD_RE = re.compile(
    r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
_META_DESC_RE = re.compile(
    r'<meta\b[^>]*name=["\']description["\'][^>]*content=["\']([^"\']+)["\']'
    r'|<meta\b[^>]*content=["\']([^"\']+)["\'][^>]*name=["\']description["\']',
    re.S | re.I,
)
_LINE_BREAK_RE = re.compile(r"(?:<br\s*/?>|</p>|</li>|</div>|\r?\n)+", re.I)
_CAST_SPLIT_RE = re.compile(r"[/、,，]+")
_BOILERPLATE_BLOCK_RE = re.compile(
    r"<(?:script|style|nav|header|footer)\b[^>]*>.*?</(?:script|style|nav|header|footer)>",
    re.S | re.I,
)


@dataclass(frozen=True)
class CilixiongDetailMetadata:
    synopsis: str = ""
    release_date: str = ""
    aliases: str = ""
    cast: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


def _clean_text(raw: str) -> str:
    text = html.unescape(raw or "")
    text = _HTML_COMMENT_RE.sub(" ", text)
    text = _TAG_STRIP_RE.sub(" ", text)
    text = html.unescape(text)
    text = _HTML_COMMENT_RE.sub(" ", text)
    text = _TAG_STRIP_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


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


def _paged_list_path(prefix: str, upstream_page: int) -> str:
    return f"{prefix}" if upstream_page == 1 else f"{prefix}index_{upstream_page}.html"


async def _fetch_ranked_list(
    base_url: str, *, prefix: str, page: int = 1, page_size: int = DEFAULT_TOP250_PAGE_SIZE, max_upstream: int = 30, label: str = "top250"
) -> tuple[list[CatalogCard], bool, int, bool]:
    safe_page, safe_size = max(1, int(page)), max(1, int(page_size))
    first_upstream = (safe_page - 1) * 2 + 1
    if first_upstream > max_upstream:
        return [], False, max(1, math.ceil(max_upstream / 2)), False
    second_upstream = first_upstream + 1
    headers = {"Referer": f"{base_url}/"}
    first_html = await fetch_html(f"{base_url}{_paged_list_path(prefix, first_upstream)}", headers=headers)
    cards, max_page = parse_cilixiong_cards_html(first_html, base_url, limit=safe_size)
    capped_max = min(max_upstream, max_page)
    partial = False
    if len(cards) < safe_size and second_upstream <= capped_max:
        try:
            second_html = await fetch_html(f"{base_url}{_paged_list_path(prefix, second_upstream)}", headers=headers)
        except Exception as exc:
            partial = True
            logger.warning("Cilixiong %s secondary upstream page %d failed, returning partial page: %s", label, second_upstream, exc)
        else:
            more_cards, max_page_2 = parse_cilixiong_cards_html(second_html, base_url, limit=safe_size)
            capped_max = min(max_upstream, max(capped_max, max_page_2))
            seen_ids = {card.id for card in cards}
            for card in more_cards:
                if card.id not in seen_ids:
                    seen_ids.add(card.id)
                    cards.append(card)
                    if len(cards) >= safe_size:
                        break
    logical_total = max(1, math.ceil(capped_max / 2))
    total_pages = max(safe_page, logical_total) if cards else logical_total
    return cards, (safe_page < total_pages and len(cards) > 0), total_pages, partial


async def fetch_cilixiong_top250(
    base_url: str, *, page: int = 1, page_size: int = DEFAULT_TOP250_PAGE_SIZE
) -> tuple[list[CatalogCard], bool, int, bool]:
    return await _fetch_ranked_list(base_url, prefix="/top250/", page=page, page_size=page_size, max_upstream=30, label="top250")


async def fetch_cilixiong_imdb_top250(
    base_url: str, *, page: int = 1, page_size: int = DEFAULT_TOP250_PAGE_SIZE
) -> tuple[list[CatalogCard], bool, int, bool]:
    return await _fetch_ranked_list(base_url, prefix="/s/imdbtop250/", page=page, page_size=page_size, max_upstream=20, label="imdbtop250")


def parse_cilixiong_monthly_hot_html(page_html: str, base_url: str, *, limit: int = 24) -> list[CatalogCard]:
    """Extract Cilixiong's homepage '月度排行榜' entries enriched with posters from the preceding grid."""
    idx_m = page_html.find("月度排行榜")
    if idx_m < 0:
        return []
    idx_end = page_html.find("高分榜单", idx_m)
    rank_snip = page_html[idx_m:idx_end] if idx_end > idx_m else page_html[idx_m : idx_m + 6000]
    pool_cards, _ = parse_cilixiong_cards_html(page_html[:idx_m], base_url, limit=120)
    by_id = {card.id: card for card in pool_cards}
    cards: list[CatalogCard] = []
    seen: set[str] = set()
    for match in _MONTHLY_LINK_RE.finditer(rank_snip):
        rel_href, kind_raw, item_num, raw_title = match.group(1), match.group(2).lower(), match.group(3), match.group(4)
        cid = f"cilixiong:{kind_raw}:{item_num}"
        if cid in seen:
            continue
        title = _clean_text(raw_title)
        if not title:
            continue
        seen.add(cid)
        matched = by_id.get(cid)
        if matched is not None:
            cards.append(matched)
        else:
            kind: CatalogMediaKind = "drama" if kind_raw == "drama" else "movie"
            cards.append(CatalogCard(id=cid, source="cilixiong", title=title, detail_url=urljoin(f"{base_url}/", rel_href), media_kind=kind))
        if len(cards) >= limit:
            break
    return cards

async def fetch_cilixiong_monthly_hot(base_url: str, *, limit: int = 24) -> list[CatalogCard]:
    return parse_cilixiong_monthly_hot_html(await fetch_html(f"{base_url}/", headers={"Referer": f"{base_url}/"}), base_url, limit=limit)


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


def _iter_json_ld_objects(page_html: str) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for match in _JSON_LD_RE.finditer(page_html):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except Exception:
            continue
        queue: list[Any] = parsed if isinstance(parsed, list) else [parsed]
        while queue:
            node = queue.pop(0)
            if not isinstance(node, dict):
                continue
            objects.append(node)
            graph = node.get("@graph")
            if isinstance(graph, list):
                queue.extend(graph)
    return objects


def _extract_labeled_fields(page_html: str) -> tuple[str, str, list[str]]:
    release_date = ""
    aliases = ""
    cast: list[str] = []
    for chunk in _LINE_BREAK_RE.split(page_html):
        line = _clean_text(chunk)
        if not line:
            continue
        if not release_date:
            m_rel = re.search(r"(?:上映日期|首播)[：:]\s*([^\n]{2,60})", line)
            if m_rel:
                release_date = m_rel.group(1).strip()
        if not aliases:
            m_alias = re.search(r"又名[：:]\s*([^\n]{1,120})", line)
            if m_alias:
                aliases = m_alias.group(1).strip()
        if not cast:
            m_cast = re.search(r"主演[：:]\s*([^\n]{1,240})", line)
            if m_cast:
                seen: set[str] = set()
                for part in _CAST_SPLIT_RE.split(m_cast.group(1)):
                    name = part.strip()
                    if name and name not in seen:
                        seen.add(name)
                        cast.append(name)
                    if len(cast) >= 6:
                        break
    return release_date, aliases, cast


def parse_cilixiong_detail_html(page_html: str) -> tuple[list[CatalogMagnetItem], CilixiongDetailMetadata]:
    """Parse magnet links and structured movie metadata (JSON-LD + labeled fields) from Cilixiong detail HTML."""
    magnets = parse_cilixiong_detail_magnets_html(page_html)
    synopsis = ""
    json_ld_date = ""
    json_ld_cast: list[str] = []

    for obj in _iter_json_ld_objects(page_html):
        obj_type = str(obj.get("@type") or "").lower()
        if obj_type and obj_type not in ("movie", "tvseries", "article", "creativework", "videoobject"):
            continue
        desc = _clean_text(str(obj.get("description") or ""))
        if len(desc) > len(synopsis):
            synopsis = desc
        if not json_ld_date and obj.get("datePublished"):
            raw_date = _clean_text(str(obj.get("datePublished") or ""))
            if raw_date:
                json_ld_date = raw_date[:10] if "T" in raw_date else raw_date
        if not json_ld_cast and isinstance(obj.get("actor"), list):
            for actor in obj["actor"]:
                raw_name = (actor.get("name") if isinstance(actor, dict) else actor) or ""
                name = _clean_text(str(raw_name))
                if name and name not in json_ld_cast:
                    json_ld_cast.append(name)
                if len(json_ld_cast) >= 6:
                    break

    if not synopsis:
        meta_m = _META_DESC_RE.search(page_html)
        if meta_m:
            synopsis = _clean_text(meta_m.group(1) or meta_m.group(2) or "")

    content_html = _BOILERPLATE_BLOCK_RE.sub(" ", page_html)
    html_date, aliases, html_cast = _extract_labeled_fields(content_html)
    release_date = html_date or json_ld_date
    cast = html_cast or json_ld_cast

    tags: list[str] = []
    if re.search(r"豆瓣(?:电影)?\s*Top\s*250", content_html, re.I):
        tags.append("豆瓣电影Top250")
    if re.search(r"IMDB\s*Top\s*250", content_html, re.I):
        tags.append("IMDB Top250")

    return magnets, CilixiongDetailMetadata(
        synopsis=synopsis,
        release_date=release_date,
        aliases=aliases,
        cast=cast,
        tags=tags,
    )


async def fetch_cilixiong_detail(detail_url: str, base_url: str) -> tuple[list[CatalogMagnetItem], CilixiongDetailMetadata]:
    return parse_cilixiong_detail_html(await fetch_html(detail_url, headers={"Referer": f"{base_url}/"}))


async def fetch_cilixiong_detail_magnets(detail_url: str, base_url: str) -> list[CatalogMagnetItem]:
    return parse_cilixiong_detail_magnets_html(await fetch_html(detail_url, headers={"Referer": f"{base_url}/"}))
