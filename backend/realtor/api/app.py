import logging

from fastapi import FastAPI

from realtor.api.routes_listings import router as listings_router
from realtor.api.routes_searches import router as searches_router


def create_app() -> FastAPI:
    # The geocode request URL carries the ORS API key; keep it out of logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = FastAPI(title="Virtual Realtor")
    app.include_router(searches_router)
    app.include_router(listings_router)

    @app.get("/healthz")
    def healthz() -> dict[str, bool]:
        return {"ok": True}

    return app
