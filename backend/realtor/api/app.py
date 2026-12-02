import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from realtor.api.auth import AuthState, guard
from realtor.api.auth import router as auth_router
from realtor.api.routes_listings import router as listings_router
from realtor.api.routes_searches import router as searches_router
from realtor.config import get_settings


def create_app() -> FastAPI:
    # The geocode request URL carries the ORS API key; keep it out of logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    auth = AuthState(settings.auth_enabled, settings.auth_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if auth.enabled:
            auth.ensure_setup_code()
        yield

    # The guard runs for every route; it lets the open paths through.
    app = FastAPI(
        title="Virtual Realtor",
        lifespan=lifespan,
        dependencies=[Depends(guard)],
        docs_url=None if auth.enabled else "/docs",
        redoc_url=None if auth.enabled else "/redoc",
        openapi_url=None if auth.enabled else "/openapi.json",
    )
    app.state.auth = auth
    app.include_router(auth_router)
    app.include_router(searches_router)
    app.include_router(listings_router)

    @app.get("/healthz")
    def healthz() -> dict[str, bool]:
        return {"ok": True}

    return app
