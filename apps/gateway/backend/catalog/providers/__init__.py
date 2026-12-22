"""Catalog providers package."""

from __future__ import annotations

from backend.catalog.models import CatalogCard, CatalogFeedKind
from backend.catalog.providers.cilixiong import (
    fetch_cilixiong_imdb_top250,
    fetch_cilixiong_monthly_hot,
    fetch_cilixiong_top250,
)
from backend.catalog.providers.fourkvm import (
    fetch_4kvm_hot,
    fetch_4kvm_latest_movies,
    fetch_4kvm_latest_tv,
)


async def fetch_catalog_feed_raw(
    feed: CatalogFeedKind, page: int, url_4kvm: str, url_cili: str
) -> tuple[list[CatalogCard], bool, int, bool]:
    if feed == "douban_top250":
        return await fetch_cilixiong_top250(url_cili, page=page)
    if feed == "imdb_top250":
        return await fetch_cilixiong_imdb_top250(url_cili, page=page)
    if feed == "monthly_hot":
        return await fetch_cilixiong_monthly_hot(url_cili), False, 1, False
    if feed == "latest_movies":
        return await fetch_4kvm_latest_movies(url_4kvm, limit=50), False, 1, False
    if feed == "latest_tv":
        return await fetch_4kvm_latest_tv(url_4kvm, limit=50), False, 1, False
    return await fetch_4kvm_hot(url_4kvm, limit=50), False, 1, False
