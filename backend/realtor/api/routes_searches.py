from collections.abc import Iterator

from fastapi import APIRouter, HTTPException
from sqlalchemy.orm import Session

from realtor.config import get_settings
from realtor.db.session import SessionLocal
from realtor.routing.base import RoutingProvider
from realtor.routing.ors import OrsProvider

router = APIRouter()

NO_ORS_KEY = (
    "Commute lookup needs an OpenRouteService key — add ORS_API_KEY to .env."
)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def get_router() -> Iterator[RoutingProvider]:
    settings = get_settings()
    if not settings.ors_api_key:
        raise HTTPException(503, NO_ORS_KEY)
    provider = OrsProvider(settings.ors_api_key, settings.ors_base_url)
    try:
        yield provider
    finally:
        provider.close()
