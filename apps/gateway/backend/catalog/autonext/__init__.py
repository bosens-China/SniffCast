"""Seamless background catalog playback context & auto-next episode manager."""

from backend.catalog.autonext.manager import (
    ActiveCatalogPlayback,
    AutoNextManager,
    CatalogPlaybackContextRequest,
    auto_next_manager,
)

__all__ = [
    "ActiveCatalogPlayback",
    "AutoNextManager",
    "CatalogPlaybackContextRequest",
    "auto_next_manager",
]
