"""Catalog service: bounded feed/search/detail caching, dual-source search, and poster proxy."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

from backend.catalog.cache import FeedDiskCache, PosterLruCache, TtlLruCache
from backend.catalog.models import (
    DEFAULT_4KVM_URL,
    DEFAULT_CILIXIONG_URL,
    CatalogCard,
    CatalogDetailResponse,
    CatalogFeedKind,
    CatalogFeedResponse,
    CatalogMagnetItem,
    CatalogSearchResponse,
    normalize_site_url,
    title_match_score,
    url_matches_origin,
)
from backend.catalog.providers.cilixiong import (
    fetch_cilixiong_detail_magnets,
    fetch_cilixiong_top250,
    search_cilixiong,
)
from backend.catalog.providers.fourkvm import fetch_4kvm_hot, search_4kvm
from backend.catalog.providers.http import fetch_image_bytes
from backend.core.config import config_manager
from backend.core.storage import DATA_DIR
from backend.magnet.engine import magnet_engine
from backend.sniff.models import validate_public_http_url_async

logger = logging.getLogger("sniffcast.catalog")

DEFAULT_CATALOG_CACHE_FILE = DATA_DIR / "catalog_cache.json"
FEED_CACHE_TTL_SEC = 6 * 3600.0
SEARCH_CACHE_TTL_SEC = 600.0
POSTER_CACHE_TTL_SEC = 1800.0

TorrServerCheckFn = Callable[[], Awaitable[bool]]


def _extract_cached_cards(payload: dict[str, Any]) -> list[CatalogCard]:
    return [CatalogCard(**item) for item in payload.get("items", [])]


class CatalogService:
    """Orchestrates built-in 4kvm & Cilixiong feeds, dual-source search, and poster proxying."""

    def __init__(
        self,
        *,
        cache_file: Path | None = DEFAULT_CATALOG_CACHE_FILE,
        check_torrserver: TorrServerCheckFn | None = None,
    ) -> None:
        self._check_torrserver = check_torrserver or magnet_engine.is_available
        self._feed_cache = FeedDiskCache(cache_file, max_items=64, ttl_sec=FEED_CACHE_TTL_SEC)
        self._search_cache: TtlLruCache[CatalogSearchResponse] = TtlLruCache(
            max_items=64, ttl_sec=SEARCH_CACHE_TTL_SEC
        )
        self._detail_cache: TtlLruCache[CatalogDetailResponse] = TtlLruCache(
            max_items=64, ttl_sec=SEARCH_CACHE_TTL_SEC
        )
        self._poster_cache = PosterLruCache(
            max_items=128, max_bytes=32 * 1024 * 1024, ttl_sec=POSTER_CACHE_TTL_SEC
        )

    def _site_urls(self) -> tuple[str, str]:
        cfg = config_manager.config
        return (
            normalize_site_url(getattr(cfg, "catalog_4kvm_url", None), DEFAULT_4KVM_URL),
            normalize_site_url(getattr(cfg, "catalog_cilixiong_url", None), DEFAULT_CILIXIONG_URL),
        )

    async def _torrserver_ready(self) -> bool:
        try:
            return bool(await self._check_torrserver())
        except Exception:
            return False

    async def get_feed(
        self,
        feed: CatalogFeedKind = "douban_top250",
        *,
        page: int = 1,
        refresh: bool = False,
    ) -> CatalogFeedResponse:
        safe_page = max(1, min(30, int(page)))
        url_4kvm, url_cilixiong = self._site_urls()
        site_origin = url_cilixiong if feed == "douban_top250" else url_4kvm
        cache_key = f"{feed}:p50:{safe_page}:{site_origin}"
        torr_ready = await self._torrserver_ready()

        if not refresh:
            cached = self._feed_cache.get(cache_key)
            if cached is not None:
                cached_has_more = bool(cached.get("has_more", False))
                cached_total = int(
                    cached.get("total_pages")
                    or (safe_page + 1 if cached_has_more else safe_page)
                )
                return CatalogFeedResponse(
                    feed=feed,
                    page=safe_page,
                    total_pages=max(safe_page, cached_total),
                    has_more=cached_has_more,
                    items=_extract_cached_cards(cached),
                    cached=True,
                    torrserver_available=torr_ready,
                )

        try:
            if feed == "douban_top250":
                items, has_more, total_pages, partial = await fetch_cilixiong_top250(
                    url_cilixiong, page=safe_page
                )
            else:
                items = await fetch_4kvm_hot(url_4kvm, limit=50)
                has_more = False
                total_pages = 1
                partial = False
        except Exception as exc:
            logger.warning("Catalog feed %s (page=%d) failed: %s", feed, safe_page, exc)
            stale = self._feed_cache.get(cache_key, allow_stale=True)
            if stale is not None:
                stale_has_more = bool(stale.get("has_more", False))
                stale_total = int(
                    stale.get("total_pages")
                    or (safe_page + 1 if stale_has_more else safe_page)
                )
                return CatalogFeedResponse(
                    feed=feed,
                    page=safe_page,
                    total_pages=max(safe_page, stale_total),
                    has_more=stale_has_more,
                    items=_extract_cached_cards(stale),
                    cached=True,
                    error=f"刷新失败，已展示缓存列表：{exc}",
                    torrserver_available=torr_ready,
                )
            site_name = "磁力熊" if feed == "douban_top250" else "4k影视"
            return CatalogFeedResponse(
                feed=feed,
                page=safe_page,
                total_pages=1,
                has_more=False,
                items=[],
                cached=False,
                error=f"{site_name}暂时无法访问，可在设置中检查或更换站点地址",
                torrserver_available=torr_ready,
            )

        if items and not partial:
            self._feed_cache.set(
                cache_key,
                {
                    "has_more": has_more,
                    "total_pages": total_pages,
                    "items": [item.model_dump() for item in items],
                },
            )

        return CatalogFeedResponse(
            feed=feed,
            page=safe_page,
            total_pages=max(safe_page, total_pages) if items else max(1, total_pages),
            has_more=has_more,
            items=items,
            cached=False,
            torrserver_available=torr_ready,
        )

    async def search(self, query: str) -> CatalogSearchResponse:
        clean_q = (query or "").strip()
        torr_ready = await self._torrserver_ready()
        if not clean_q:
            return CatalogSearchResponse(query="", torrserver_available=torr_ready)

        url_4kvm, url_cilixiong = self._site_urls()
        cache_key = f"{clean_q.lower()}|{url_4kvm}|{url_cilixiong}"
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return cached.model_copy(update={"torrserver_available": torr_ready})

        res_4kvm, res_cili = await asyncio.gather(
            search_4kvm(url_4kvm, clean_q),
            search_cilixiong(url_cilixiong, clean_q),
            return_exceptions=True,
        )

        online_items: list[CatalogCard] = []
        magnet_items: list[CatalogCard] = []
        errors: dict[str, str] = {}

        if isinstance(res_4kvm, BaseException):
            logger.warning("4kvm search failed for %r: %s", clean_q, res_4kvm)
            errors["4kvm"] = "4k影视搜索失败，可在设置中检查域名"
        else:
            online_items = res_4kvm

        if isinstance(res_cili, BaseException):
            logger.warning("Cilixiong search failed for %r: %s", clean_q, res_cili)
            errors["cilixiong"] = "磁力熊搜索失败，可在设置中检查域名"
        else:
            magnet_items = res_cili

        response = CatalogSearchResponse(
            query=clean_q,
            online_items=online_items,
            magnet_items=magnet_items,
            errors=errors,
            torrserver_available=torr_ready,
        )
        if (online_items or magnet_items) and not errors:
            self._search_cache.set(cache_key, response)
        return response

    async def resolve_item(
        self,
        *,
        title: str,
        source: str = "",
        detail_url: str = "",
        year: str = "",
        rating: str = "",
        poster_url: str = "",
    ) -> CatalogDetailResponse:
        clean_title = (title or "").strip()
        clean_url = (detail_url or "").strip()
        resolved_source = source.strip()
        url_4kvm, url_cilixiong = self._site_urls()

        if clean_url:
            clean_url = await validate_public_http_url_async(clean_url)
            if not resolved_source:
                if url_matches_origin(clean_url, url_4kvm):
                    resolved_source = "4kvm"
                elif url_matches_origin(clean_url, url_cilixiong):
                    resolved_source = "cilixiong"
            if resolved_source == "4kvm" and not url_matches_origin(clean_url, url_4kvm):
                raise ValueError("详情链接域名与已配置的 4k影视 站点不一致")
            if resolved_source == "cilixiong" and not url_matches_origin(clean_url, url_cilixiong):
                raise ValueError("详情链接域名与已配置的磁力熊站点不一致")

        if not clean_title and not (resolved_source in ("4kvm", "cilixiong") and clean_url):
            raise ValueError("请提供影片标题或已配置站点的有效详情链接")

        safe_poster = (poster_url or "").strip()
        if safe_poster and not safe_poster.startswith("/api/catalog/poster?"):
            safe_poster = ""

        torr_ready = await self._torrserver_ready()
        cache_key = f"{clean_title.lower()}|{resolved_source}|{clean_url}|{url_4kvm}|{url_cilixiong}"
        cached = self._detail_cache.get(cache_key)
        if cached is not None:
            return cached.model_copy(update={"torrserver_available": torr_ready})

        errors: dict[str, str] = {}
        online_items: list[CatalogCard] = []
        magnet_links: list[CatalogMagnetItem] = []

        if resolved_source == "4kvm" and clean_url:
            online_items.append(
                CatalogCard(
                    id=f"4kvm:direct:{clean_title}",
                    source="4kvm",
                    title=clean_title or "4k影视在线播放",
                    year=year,
                    rating=rating,
                    poster_url=safe_poster,
                    detail_url=clean_url,
                )
            )
            magnet_links, resolved_rating, resolved_year = await self._resolve_cilixiong_by_title(
                clean_title, year, url_cilixiong, errors
            )
            rating = rating or resolved_rating
            year = year or resolved_year
        elif resolved_source == "cilixiong" and clean_url:
            cili_task = fetch_cilixiong_detail_magnets(clean_url, url_cilixiong)
            kvm_task = search_4kvm(url_4kvm, clean_title) if clean_title else asyncio.sleep(0, result=[])
            res_cili, res_kvm = await asyncio.gather(cili_task, kvm_task, return_exceptions=True)

            if isinstance(res_cili, BaseException):
                logger.warning("Cilixiong detail fetch failed (%s): %s", clean_url, res_cili)
                errors["cilixiong"] = "获取磁力熊磁力链接失败"
            else:
                magnet_links = res_cili

            if isinstance(res_kvm, BaseException):
                logger.warning("4kvm lookup failed for %r: %s", clean_title, res_kvm)
                errors["4kvm"] = "匹配 4k影视在线片源失败"
            else:
                online_items = self._rank_matches(clean_title, year, res_kvm, limit=6)
        else:
            res_kvm_cards, res_cili_cards = await asyncio.gather(
                search_4kvm(url_4kvm, clean_title),
                search_cilixiong(url_cilixiong, clean_title),
                return_exceptions=True,
            )
            if isinstance(res_kvm_cards, BaseException):
                errors["4kvm"] = "匹配 4k影视在线片源失败"
            else:
                online_items = self._rank_matches(clean_title, year, res_kvm_cards, limit=6)

            if isinstance(res_cili_cards, BaseException):
                errors["cilixiong"] = "匹配磁力熊资源失败"
            else:
                ranked_cili = self._rank_matches(clean_title, year, res_cili_cards, limit=1, min_score=45)
                if ranked_cili:
                    best = ranked_cili[0]
                    rating = rating or best.rating
                    year = year or best.year
                    safe_poster = safe_poster or best.poster_url
                    try:
                        magnet_links = await fetch_cilixiong_detail_magnets(best.detail_url, url_cilixiong)
                    except Exception as exc:
                        logger.warning("Cilixiong detail fetch failed (%s): %s", best.detail_url, exc)
                        errors["cilixiong"] = "获取磁力熊磁力链接失败"

        detail = CatalogDetailResponse(
            title=clean_title,
            year=year,
            rating=rating,
            poster_url=safe_poster,
            online_items=online_items,
            magnet_links=magnet_links,
            errors=errors,
            torrserver_available=torr_ready,
        )
        if (online_items or magnet_links) and not errors:
            self._detail_cache.set(cache_key, detail)
        return detail

    async def _resolve_cilixiong_by_title(
        self, title: str, year: str, url_cilixiong: str, errors: dict[str, str]
    ) -> tuple[list[CatalogMagnetItem], str, str]:
        if not title:
            return [], "", ""
        try:
            candidates = await search_cilixiong(url_cilixiong, title)
        except Exception as exc:
            logger.warning("Cilixiong search lookup failed for %r: %s", title, exc)
            errors["cilixiong"] = "匹配磁力熊资源失败"
            return [], "", ""
        ranked = self._rank_matches(title, year, candidates, limit=1, min_score=45)
        if not ranked:
            return [], "", ""
        best = ranked[0]
        try:
            return await fetch_cilixiong_detail_magnets(best.detail_url, url_cilixiong), best.rating, best.year
        except Exception as exc:
            logger.warning("Cilixiong detail fetch failed (%s): %s", best.detail_url, exc)
            errors["cilixiong"] = "获取磁力熊磁力链接失败"
            return [], best.rating, best.year

    @staticmethod
    def _rank_matches(
        target_title: str,
        target_year: str,
        items: list[CatalogCard],
        *,
        limit: int = 6,
        min_score: int = 1,
    ) -> list[CatalogCard]:
        scored = [
            (score, -idx, item)
            for idx, item in enumerate(items)
            if (score := title_match_score(target_title, item.title, target_year, item.year)) >= min_score
        ]
        scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        return [entry[2] for entry in scored[:limit]]

    async def get_poster(self, raw_url: str) -> tuple[bytes, str]:
        clean = (raw_url or "").strip()
        if not clean:
            raise ValueError("缺少海报图片地址")

        cached = self._poster_cache.get(clean)
        if cached is not None:
            return cached

        data, content_type = await fetch_image_bytes(clean)
        self._poster_cache.set(clean, data, content_type)
        return data, content_type


catalog_service = CatalogService()
