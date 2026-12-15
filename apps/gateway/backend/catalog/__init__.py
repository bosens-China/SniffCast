"""Built-in movie catalog feeds and dual-source search module."""

from backend.catalog.routes import router as catalog_router
from backend.catalog.service import CatalogService, catalog_service

__all__ = ["CatalogService", "catalog_router", "catalog_service"]
