"""Run proxy requests and connection cleanup on the same TestClient event loop."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.proxy.manager import ProxyManager, get_proxy_manager
from backend.proxy.routes import router


def proxy_test_client(manager: ProxyManager) -> TestClient:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await manager.aclose()
            manager.clear_sessions()

    app = FastAPI(lifespan=lifespan)
    app.include_router(router)
    app.dependency_overrides[get_proxy_manager] = lambda: manager
    return TestClient(app)
