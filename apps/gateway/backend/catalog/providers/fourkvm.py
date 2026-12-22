"""4kvm catalog provider: homepage hot list and keyword search HTML parsers."""

from __future__ import annotations

import html
from html.parser import HTMLParser
import re
from urllib.parse import urljoin

from backend.catalog.models import CatalogCard, CatalogEpisodeItem, CatalogMediaKind, proxy_poster_url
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
_PLAY_PATH_RE = re.compile(r"(?:https?://[^/]+)?(/play/([A-Za-z0-9_-]+))", re.I)
_IS_EP_ACTIVE_RE = re.compile(r"isEpisodeActive\(\s*(\d+)\s*,\s*(\d+)\s*\)", re.I)
_EP_NUM_RE = re.compile(r"(\d+)")
_SEASON_TITLE_RE = re.compile(r"(?:第\s*[一二三四五六七八九十\d]+\s*季|\bseason\s*\d+\b|\bS0?\d+\b)", re.I)


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG_STRIP_RE.sub("", raw or ""))).strip()


def _is_usable_poster_src(candidate: str) -> bool:
    lower = candidate.lower()
    if not lower or "placeholder" in lower:
        return False
    path_only = lower.split("?", 1)[0].split("#", 1)[0]
    if "/numbers/" in path_only or path_only.endswith(".svg"):
        return False
    return True


def _extract_poster(block: str, base_url: str) -> tuple[str, str]:
    first_alt = ""
    for img_match in _IMG_TAG_RE.finditer(block):
        tag = img_match.group(0)
        alt_m = _ATTR_ALT_RE.search(tag)
        alt = _clean_text(alt_m.group(1)) if alt_m else ""
        if alt and not first_alt:
            first_alt = alt

        raw_src = ""
        for pattern in (_ATTR_DATA_SRC_RE, _ATTR_SRC_RE):
            src_m = pattern.search(tag)
            if src_m:
                candidate = html.unescape(src_m.group(1)).strip()
                if _is_usable_poster_src(candidate):
                    raw_src = candidate
                    break
        if raw_src:
            if raw_src.startswith("//"):
                raw_src = f"https:{raw_src}"
            elif raw_src.startswith("/"):
                raw_src = urljoin(f"{base_url}/", raw_src)
            return proxy_poster_url(raw_src), (alt or first_alt)
    return "", first_alt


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

        if "集" in badge or "期" in badge or _SEASON_TITLE_RE.search(title):
            media_kind: CatalogMediaKind = "drama"
        elif badge.upper() in ("HD", "TC", "BD", "4K") or badge in ("超清", "高清"):
            media_kind = "movie"
        else:
            media_kind = "unknown"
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


class _FourKvmDetailParser(HTMLParser):
    """HTML5-safe parser for 4kvm detail pages (handles Alpine.js `=>` in attributes)."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base_url = base_url
        self.synopsis = ""
        self.episodes: list[CatalogEpisodeItem] = []
        self._seen_urls: set[str] = set()
        self._active_ep: tuple[str, str, int, int] | None = None
        self._label_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower == "meta" and not self.synopsis:
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").strip().lower() == "description":
                self.synopsis = _clean_text(attr_map.get("content", ""))
            return
        if tag_lower != "a":
            return

        class_val = ""
        href_val = ""
        season = 1
        ep_num = 0
        for name, val in attrs:
            if val is None:
                continue
            key = name.lower()
            if key == "class":
                class_val = val
            elif key == "href":
                href_val = val.strip()
            active_m = _IS_EP_ACTIVE_RE.search(val)
            if active_m:
                season = max(1, int(active_m.group(1)))
                ep_num = max(0, int(active_m.group(2)))

        if "episode-link" not in class_val.split():
            return
        href_m = _PLAY_PATH_RE.match(href_val)
        if not href_m:
            return
        full_url = urljoin(f"{self._base_url}/", href_m.group(1))
        play_id = href_m.group(2)
        self._active_ep = (full_url, play_id, season, ep_num)
        self._label_parts = []

    def handle_data(self, data: str) -> None:
        if self._active_ep is not None:
            self._label_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._active_ep is None:
            return
        full_url, play_id, season, ep_num = self._active_ep
        label = re.sub(r"\s+", " ", "".join(self._label_parts)).strip()
        self._active_ep = None
        self._label_parts = []
        if full_url in self._seen_urls:
            return
        if ep_num == 0:
            num_m = _EP_NUM_RE.search(label)
            if num_m:
                ep_num = int(num_m.group(1))
        if not label:
            label = f"第 {ep_num} 集" if ep_num > 0 else play_id
        self._seen_urls.add(full_url)
        self.episodes.append(
            CatalogEpisodeItem(
                id=f"4kvm:{play_id}",
                season=season,
                episode=ep_num,
                label=label,
                url=full_url,
            )
        )


def parse_4kvm_detail_html(
    page_html: str, base_url: str
) -> tuple[str, list[CatalogEpisodeItem], list[int]]:
    """Extract synopsis, multi-season episode links, and sorted seasons from a 4kvm detail page."""
    parser = _FourKvmDetailParser(base_url)
    parser.feed(page_html)
    parser.close()
    seasons = sorted({ep.season for ep in parser.episodes})
    return parser.synopsis, parser.episodes, seasons


async def fetch_4kvm_detail(
    detail_url: str, base_url: str
) -> tuple[str, list[CatalogEpisodeItem], list[int]]:
    page_html = await fetch_html(detail_url, headers={"Referer": f"{base_url}/"})
    return parse_4kvm_detail_html(page_html, base_url)


def parse_4kvm_section_html(
    page_html: str, base_url: str, *, marker: str, limit: int = 50
) -> list[CatalogCard]:
    """Extract cards starting from a named section heading (skipping watch-history widgets)."""
    idx = page_html.find(marker)
    snippet = page_html[idx:] if idx >= 0 else page_html
    return _parse_cards_from_html(snippet, base_url, limit=limit)


async def fetch_4kvm_hot(base_url: str, *, limit: int = 50) -> list[CatalogCard]:
    page_html = await fetch_html(f"{base_url}/", headers={"Referer": f"{base_url}/"})
    return parse_4kvm_hot_html(page_html, base_url, limit=limit)


async def fetch_4kvm_latest_movies(base_url: str, *, limit: int = 50) -> list[CatalogCard]:
    page_html = await fetch_html(f"{base_url}/movie", headers={"Referer": f"{base_url}/"})
    return parse_4kvm_section_html(page_html, base_url, marker="最新上架", limit=limit)


async def fetch_4kvm_latest_tv(base_url: str, *, limit: int = 50) -> list[CatalogCard]:
    page_html = await fetch_html(f"{base_url}/tv", headers={"Referer": f"{base_url}/"})
    return parse_4kvm_section_html(page_html, base_url, marker="最近更新", limit=limit)


async def search_4kvm(base_url: str, query: str, *, limit: int = 20) -> list[CatalogCard]:
    page_html = await fetch_html(
        f"{base_url}/search",
        params={"q": query},
        headers={"Referer": f"{base_url}/"},
    )
    return parse_4kvm_search_html(page_html, base_url, limit=limit)
