"""Catalog service: bounded feed/search/detail caching, 3-source search, episode progress, and poster proxy."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Awaitable, Callable

from backend.catalog.cache import EpisodeProgressStore, FeedDiskCache, PosterLruCache, TtlLruCache
from backend.catalog.models import (
    DEFAULT_4KVM_URL,
    DEFAULT_CILIXIONG_URL,
    CatalogCard,
    CatalogDetailResponse,
    CatalogEpisodeItem,
    CatalogFeedKind,
    CatalogFeedResponse,
    CatalogMagnetItem,
    CatalogMediaKind,
    CatalogSearchResponse,
    CatalogWatchedProgress,
    CatalogYouTubeItem,
    build_cached_feed_response,
    build_series_key,
    infer_detail_media_kind,
    normalize_site_url,
    pick_best_synopsis,
    rank_catalog_matches,
    title_match_score,
    url_matches_origin,
    validate_watched_episode_url,
)
from backend.catalog.providers.cilixiong import (
    CilixiongDetailMetadata,
    fetch_cilixiong_detail,
    fetch_cilixiong_top250,
    search_cilixiong,
)
from backend.catalog.providers.fourkvm import fetch_4kvm_detail, fetch_4kvm_hot, search_4kvm
from backend.catalog.providers.http import fetch_image_bytes
from backend.catalog.providers.youtube import search_youtube
from backend.core.config import config_manager
from backend.core.storage import DATA_DIR
from backend.magnet.engine import magnet_engine
from backend.sniff.models import validate_public_http_url_async

logger = logging.getLogger("sniffcast.catalog")

DEFAULT_CATALOG_CACHE_FILE = DATA_DIR / "catalog_cache.json"
DEFAULT_EPISODE_PROGRESS_FILE = DATA_DIR / "episode_progress.json"
FEED_CACHE_TTL_SEC = 6 * 3600.0
SEARCH_CACHE_TTL_SEC = 600.0
POSTER_CACHE_TTL_SEC = 1800.0

TorrServerCheckFn = Callable[[], Awaitable[bool]]


class CatalogService:
    """Orchestrates 4kvm, Cilixiong & YouTube search, detail/episode resolution, progress, and poster proxy."""

    def __init__(
        self,
        *,
        cache_file: Path | None = DEFAULT_CATALOG_CACHE_FILE,
        progress_file: Path | None = DEFAULT_EPISODE_PROGRESS_FILE,
        check_torrserver: TorrServerCheckFn | None = None,
    ) -> None:
        self._check_torrserver = check_torrserver or magnet_engine.is_available
        self._feed_cache = FeedDiskCache(cache_file, max_items=64, ttl_sec=FEED_CACHE_TTL_SEC)
        self._progress_store = EpisodeProgressStore(progress_file)
        self._search_cache: TtlLruCache[CatalogSearchResponse] = TtlLruCache(max_items=64, ttl_sec=SEARCH_CACHE_TTL_SEC)
        self._detail_cache: TtlLruCache[CatalogDetailResponse] = TtlLruCache(max_items=64, ttl_sec=SEARCH_CACHE_TTL_SEC)
        self._poster_cache = PosterLruCache(max_items=128, max_bytes=32 * 1024 * 1024, ttl_sec=POSTER_CACHE_TTL_SEC)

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

    def _with_live_state(self, detail: CatalogDetailResponse, torr_ready: bool) -> CatalogDetailResponse:
        progress = self._progress_store.get(detail.series_key)
        return detail.model_copy(
            update={
                "torrserver_available": torr_ready,
                "watched_episode_urls": progress.watched_urls,
                "last_watched_episode_url": progress.last_episode_url,
                "last_watched_episode_label": progress.last_episode_label,
            }
        )

    def mark_episode_watched(
        self, *, series_key: str, episode_url: str, episode_label: str = "", watched: bool = True
    ) -> CatalogWatchedProgress:
        clean_key = (series_key or "").strip()
        if not clean_key:
            raise ValueError("缺少剧集标识")
        clean_url = validate_watched_episode_url(episode_url)
        if watched:
            return self._progress_store.mark_watched(clean_key, clean_url, episode_label)
        return self._progress_store.unmark_watched(clean_key, clean_url)

    async def get_feed(
        self, feed: CatalogFeedKind = "douban_top250", *, page: int = 1, refresh: bool = False
    ) -> CatalogFeedResponse:
        safe_page = max(1, min(30, int(page)))
        url_4kvm, url_cilixiong = self._site_urls()
        site_origin = url_cilixiong if feed == "douban_top250" else url_4kvm
        cache_key = f"{feed}:p50:{safe_page}:{site_origin}"
        torr_ready = await self._torrserver_ready()

        if not refresh:
            cached = self._feed_cache.get(cache_key)
            if cached is not None:
                return build_cached_feed_response(feed, safe_page, cached, torr_ready)

        try:
            if feed == "douban_top250":
                items, has_more, total_pages, partial = await fetch_cilixiong_top250(url_cilixiong, page=safe_page)
            else:
                items = await fetch_4kvm_hot(url_4kvm, limit=50)
                has_more, total_pages, partial = False, 1, False
        except Exception as exc:
            logger.warning("Catalog feed %s (page=%d) failed: %s", feed, safe_page, exc)
            stale = self._feed_cache.get(cache_key, allow_stale=True)
            if stale is not None:
                return build_cached_feed_response(feed, safe_page, stale, torr_ready, error=f"刷新失败，已展示缓存列表：{exc}")
            site_name = "磁力熊" if feed == "douban_top250" else "4k影视"
            return CatalogFeedResponse(
                feed=feed,
                page=safe_page,
                error=f"{site_name}暂时无法访问，可在设置中检查或更换站点地址",
                torrserver_available=torr_ready,
            )

        if items and not partial:
            self._feed_cache.set(
                cache_key,
                {"has_more": has_more, "total_pages": total_pages, "items": [item.model_dump() for item in items]},
            )
        return CatalogFeedResponse(
            feed=feed,
            page=safe_page,
            total_pages=max(safe_page, total_pages) if items else max(1, total_pages),
            has_more=has_more,
            items=items,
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

        res_4kvm, res_cili, res_yt = await asyncio.gather(
            search_4kvm(url_4kvm, clean_q),
            search_cilixiong(url_cilixiong, clean_q),
            search_youtube(clean_q),
            return_exceptions=True,
        )
        online_items: list[CatalogCard] = []
        magnet_items: list[CatalogCard] = []
        youtube_items: list[CatalogYouTubeItem] = []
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
        if isinstance(res_yt, BaseException):
            logger.warning("YouTube search failed for %r: %s", clean_q, res_yt)
            errors["youtube"] = "YouTube 搜索失败，请检查网络或代理设置"
        else:
            youtube_items = res_yt

        response = CatalogSearchResponse(
            query=clean_q,
            online_items=online_items,
            magnet_items=magnet_items,
            youtube_items=youtube_items,
            errors=errors,
            torrserver_available=torr_ready,
        )
        if (online_items or magnet_items or youtube_items) and not errors:
            self._search_cache.set(cache_key, response)
        return response

    async def _fetch_4kvm_detail_safe(
        self, detail_url: str, url_4kvm: str
    ) -> tuple[str, list[CatalogEpisodeItem], list[int], bool]:
        try:
            synopsis, episodes, seasons = await fetch_4kvm_detail(detail_url, url_4kvm)
            return synopsis, episodes, seasons, True
        except Exception as exc:
            logger.warning("4kvm detail fetch failed (%s): %s", detail_url, exc)
            return "", [], [], False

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
        clean_title, clean_url, resolved_source = (title or "").strip(), (detail_url or "").strip(), source.strip()
        url_4kvm, url_cilixiong = self._site_urls()

        if clean_url:
            clean_url = await validate_public_http_url_async(clean_url)
            if not resolved_source:
                resolved_source = "4kvm" if url_matches_origin(clean_url, url_4kvm) else "cilixiong" if url_matches_origin(clean_url, url_cilixiong) else ""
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
            return self._with_live_state(cached, torr_ready)

        errors: dict[str, str] = {}
        online_items: list[CatalogCard] = []
        magnet_links: list[CatalogMagnetItem] = []
        cili_meta = CilixiongDetailMetadata()
        kvm_synopsis, primary_4kvm_url, kvm_detail_ok = "", "", True
        episodes: list[CatalogEpisodeItem] = []
        seasons: list[int] = []
        matched_kind: CatalogMediaKind = "unknown"

        if resolved_source == "4kvm" and clean_url:
            primary_4kvm_url = clean_url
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
            (kvm_synopsis, episodes, seasons, kvm_detail_ok), (magnet_links, r_rating, r_year, cili_meta) = (
                await asyncio.gather(
                    self._fetch_4kvm_detail_safe(clean_url, url_4kvm),
                    self._resolve_cilixiong_by_title(clean_title, year, url_cilixiong, errors),
                )
            )
            rating, year = rating or r_rating, year or r_year
        elif resolved_source == "cilixiong" and clean_url:
            res_cili, res_kvm = await asyncio.gather(
                fetch_cilixiong_detail(clean_url, url_cilixiong),
                search_4kvm(url_4kvm, clean_title) if clean_title else asyncio.sleep(0, result=[]),
                return_exceptions=True,
            )
            if isinstance(res_cili, BaseException):
                logger.warning("Cilixiong detail fetch failed (%s): %s", clean_url, res_cili)
                errors["cilixiong"] = "获取磁力熊磁力链接失败"
            else:
                magnet_links, cili_meta = res_cili
            if isinstance(res_kvm, BaseException):
                logger.warning("4kvm lookup failed for %r: %s", clean_title, res_kvm)
                errors["4kvm"] = "匹配 4k影视在线片源失败"
            else:
                online_items = rank_catalog_matches(clean_title, year, res_kvm, limit=6)
        else:
            res_kvm_cards, res_cili_cards = await asyncio.gather(
                search_4kvm(url_4kvm, clean_title),
                search_cilixiong(url_cilixiong, clean_title),
                return_exceptions=True,
            )
            if isinstance(res_kvm_cards, BaseException):
                errors["4kvm"] = "匹配 4k影视在线片源失败"
            else:
                online_items = rank_catalog_matches(clean_title, year, res_kvm_cards, limit=6)
            if isinstance(res_cili_cards, BaseException):
                errors["cilixiong"] = "匹配磁力熊资源失败"
            else:
                ranked_cili = rank_catalog_matches(clean_title, year, res_cili_cards, limit=1, min_score=45)
                if ranked_cili:
                    best = ranked_cili[0]
                    rating, year, safe_poster, matched_kind = (
                        rating or best.rating,
                        year or best.year,
                        safe_poster or best.poster_url,
                        best.media_kind,
                    )
                    try:
                        magnet_links, cili_meta = await fetch_cilixiong_detail(best.detail_url, url_cilixiong)
                    except Exception as exc:
                        logger.warning("Cilixiong detail fetch failed (%s): %s", best.detail_url, exc)
                        errors["cilixiong"] = "获取磁力熊磁力链接失败"

        if not primary_4kvm_url and online_items:
            top_kvm = online_items[0]
            if matched_kind == "unknown" and top_kvm.media_kind != "unknown":
                matched_kind = top_kvm.media_kind
            top_score = title_match_score(clean_title, top_kvm.title, year, top_kvm.year)
            if (top_kvm.media_kind == "drama" and top_score >= 45) or top_score >= 70:
                primary_4kvm_url = top_kvm.detail_url
                kvm_synopsis, episodes, seasons, kvm_detail_ok = await self._fetch_4kvm_detail_safe(
                    top_kvm.detail_url, url_4kvm
                )

        detail = CatalogDetailResponse(
            title=clean_title,
            year=year,
            rating=rating,
            poster_url=safe_poster,
            series_key=build_series_key(primary_4kvm_url, clean_title, clean_url),
            media_kind=infer_detail_media_kind(episodes, matched_kind, online_items, magnet_links),
            synopsis=pick_best_synopsis(cili_meta.synopsis, kvm_synopsis),
            release_date=cili_meta.release_date,
            aliases=cili_meta.aliases,
            cast=cili_meta.cast,
            tags=cili_meta.tags,
            episodes=episodes,
            seasons=seasons,
            online_items=online_items,
            magnet_links=magnet_links,
            errors=errors,
            torrserver_available=torr_ready,
        )
        if (online_items or magnet_links or episodes) and not errors and kvm_detail_ok:
            self._detail_cache.set(cache_key, detail)
        return self._with_live_state(detail, torr_ready)

    async def _resolve_cilixiong_by_title(
        self, title: str, year: str, url_cilixiong: str, errors: dict[str, str]
    ) -> tuple[list[CatalogMagnetItem], str, str, CilixiongDetailMetadata]:
        empty_meta = CilixiongDetailMetadata()
        if not title:
            return [], "", "", empty_meta
        try:
            candidates = await search_cilixiong(url_cilixiong, title)
        except Exception as exc:
            logger.warning("Cilixiong search lookup failed for %r: %s", title, exc)
            errors["cilixiong"] = "匹配磁力熊资源失败"
            return [], "", "", empty_meta
        ranked = rank_catalog_matches(title, year, candidates, limit=1, min_score=45)
        if not ranked:
            return [], "", "", empty_meta
        best = ranked[0]
        try:
            magnets, meta = await fetch_cilixiong_detail(best.detail_url, url_cilixiong)
            return magnets, best.rating, best.year, meta
        except Exception as exc:
            logger.warning("Cilixiong detail fetch failed (%s): %s", best.detail_url, exc)
            errors["cilixiong"] = "获取磁力熊磁力链接失败"
            return [], best.rating, best.year, empty_meta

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
