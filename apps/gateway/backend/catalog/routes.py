"""FastAPI routes for built-in movie catalog feeds, dual-source search, detail resolution, and poster proxy."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from backend.catalog.autonext import CatalogPlaybackContextRequest, auto_next_manager
from backend.catalog.models import (
    CatalogConnectivityResponse,
    CatalogDetailResponse,
    CatalogFeedKind,
    CatalogFeedResponse,
    CatalogResolveMode,
    CatalogSearchHistoryResponse,
    CatalogSearchResponse,
    CatalogSiteConnectivityStatus,
    CatalogWatchedProgress,
    CatalogWatchedRequest,
    CatalogYouTubePageResponse,
)
from backend.catalog.providers.http import probe_site_reachability
from backend.catalog.service import catalog_service
from backend.dlna.controller import dlna_controller
from backend.network.system_proxy import discover_system_proxy
from backend.sniff.models import SsrfBlockedError
from backend.youtube.models import YOUTUBE_ROUTE_PROBE_URL

logger = logging.getLogger("sniffcast.catalog")
router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("/connectivity", response_model=CatalogConnectivityResponse)
async def check_catalog_connectivity() -> CatalogConnectivityResponse:
    url_4kvm, url_cilixiong = catalog_service._site_urls()
    targets: list[tuple[Literal["4kvm", "cilixiong", "youtube"], str, str, str, bool]] = [
        ("4kvm", "4k影视", url_4kvm, url_4kvm, True),
        ("cilixiong", "磁力熊", url_cilixiong, url_cilixiong, True),
        ("youtube", "YouTube", "https://www.youtube.com", YOUTUBE_ROUTE_PROBE_URL, False),
    ]
    results = await asyncio.gather(
        *(probe_site_reachability(probe_url, prefer_direct=prefer_direct) for _, _, _, probe_url, prefer_direct in targets)
    )
    sources = [
        CatalogSiteConnectivityStatus(
            id=site_id,
            label=label,
            url=display_url,
            ok=bool(res["ok"]),
            status_code=res["status_code"],
            latency_ms=res["latency_ms"],
            route=res["route"],
            error=res["error"],
        )
        for (site_id, label, display_url, _, _), res in zip(targets, results, strict=True)
    ]
    all_ok = all(item.ok for item in sources)
    if not all_ok:
        summary = ", ".join(
            f"{item.id}={'OK' if item.ok else f'FAIL({item.error or item.status_code})'}"
            for item in sources
        )
        logger.info("Catalog connectivity check: %s", summary)
    return CatalogConnectivityResponse(
        checked_at=round(time.time(), 3),
        system_proxy=discover_system_proxy(),
        all_ok=all_ok,
        sources=sources,
    )


@router.get("/feed", response_model=CatalogFeedResponse)
async def get_catalog_feed(
    feed: CatalogFeedKind = Query(default="douban_top250"),
    page: int = Query(default=1, ge=1, le=30),
    refresh: bool = Query(default=False),
) -> CatalogFeedResponse:
    return await catalog_service.get_feed(feed, page=page, refresh=refresh)


@router.get("/search", response_model=CatalogSearchResponse)
async def search_catalog(
    q: str = Query(default="", max_length=120),
) -> CatalogSearchResponse:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入要搜索的影片名称")
    return await catalog_service.search(query)


@router.get("/search-history", response_model=CatalogSearchHistoryResponse)
async def list_catalog_search_history() -> CatalogSearchHistoryResponse:
    return catalog_service.list_search_history()


@router.delete("/search-history", response_model=CatalogSearchHistoryResponse)
async def delete_catalog_search_history(
    q: str | None = Query(default=None, max_length=120),
) -> CatalogSearchHistoryResponse:
    return catalog_service.delete_search_history(q)


@router.get("/search/youtube", response_model=CatalogYouTubePageResponse)
async def search_catalog_youtube(
    q: str = Query(default="", max_length=120),
    offset: int = Query(default=0, ge=0, le=72),
    limit: int = Query(default=18, ge=1, le=24),
) -> CatalogYouTubePageResponse:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入要搜索的影片名称")
    return await catalog_service.search_youtube_page(query, offset=offset, limit=limit)


@router.get("/resolve", response_model=CatalogDetailResponse)
async def resolve_catalog_item(
    title: str = Query(default="", max_length=200),
    source: str = Query(default=""),
    detail_url: str = Query(default="", max_length=1000),
    year: str = Query(default="", max_length=16),
    rating: str = Query(default="", max_length=16),
    poster_url: str = Query(default="", max_length=1200),
    mode: CatalogResolveMode = Query(default="aggregate"),
) -> CatalogDetailResponse:
    if not title.strip() and not detail_url.strip():
        raise HTTPException(status_code=400, detail="请提供影片标题或详情链接")
    if source and source not in ("4kvm", "cilixiong"):
        raise HTTPException(status_code=400, detail="不支持的资源站点来源")
    try:
        return await catalog_service.resolve_item(
            title=title,
            source=source,
            detail_url=detail_url,
            year=year,
            rating=rating,
            poster_url=poster_url,
            mode=mode,
        )
    except SsrfBlockedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/watched", response_model=CatalogWatchedProgress)
async def mark_catalog_episode_watched(req: CatalogWatchedRequest) -> CatalogWatchedProgress:
    try:
        return catalog_service.mark_episode_watched(
            series_key=req.series_key,
            episode_url=req.episode_url,
            episode_label=req.episode_label,
            watched=req.watched,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/playback-context")
async def set_catalog_playback_context(req: CatalogPlaybackContextRequest) -> dict[str, object]:
    status = dlna_controller.get_status(req.device_target) if req.device_target else dlna_controller.get_status()
    dev = status.get("device") if isinstance(status, dict) else None
    dev_loc = str(dev.get("location") or "").strip() if isinstance(dev, dict) else ""
    if not dev_loc:
        raise HTTPException(status_code=400, detail="当前未连接投屏设备")
    try:
        ctx = auto_next_manager.set_context(req, device_location=dev_loc)
        await dlna_controller._broadcast_status(force=True)
        return {"ok": True, "catalog_context": ctx}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/poster")
async def get_catalog_poster(
    url: str = Query(..., min_length=8, max_length=1500),
) -> Response:
    try:
        data, content_type = await catalog_service.get_poster(url)
    except SsrfBlockedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"海报加载失败: {exc}") from exc

    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
