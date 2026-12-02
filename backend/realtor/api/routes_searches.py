from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from realtor.api.schemas import (
    CheckOut,
    GeocodeIn,
    GeocodeOut,
    SearchIn,
    SearchOut,
)
from realtor.config import get_settings
from realtor.db.jobs import enqueue
from realtor.db.models import Job, Search, utcnow
from realtor.db.session import SessionLocal
from realtor.domain.criteria import Criteria
from realtor.domain.schedule import next_check_at
from realtor.routing.base import RoutingError, RoutingProvider
from realtor.routing.ors import OrsProvider

router = APIRouter()

ROUTING_DOWN = "Couldn't reach the commute service — try again in a minute."
ADDRESS_NOT_FOUND = (
    "Couldn't find that address — try adding the city and state."
)
DUPLICATE = "A search with that name already exists."
CHECK_RUNNING = (
    "A check is running for this search. Try again when it finishes."
)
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


def _busy_search_ids(session: Session, ids: list[int]) -> set[int]:
    """Searches with a queued or running job (check or rescore)."""
    if not ids:
        return set()
    return set(
        session.scalars(
            select(Job.search_id).where(
                Job.search_id.in_(ids),
                Job.status.in_(("queued", "running")),
            )
        )
    )


def _out(session: Session, search: Search, busy: set[int] | None = None) -> SearchOut:
    if busy is None:
        busy = _busy_search_ids(session, [search.id])
    return SearchOut(
        id=search.id,
        name=search.name,
        criteria=search.criteria,  # type: ignore[arg-type]
        quick_interval_hours=search.quick_interval_hours,
        sweep_interval_hours=search.sweep_interval_hours,
        ntfy_topic=search.ntfy_topic,
        email_to=search.email_to,
        price_drop_threshold=search.price_drop_threshold,
        last_quick_at=search.last_quick_at,
        last_sweep_at=search.last_sweep_at,
        next_check_at=next_check_at(search, utcnow()),
        last_error=search.last_error,
        last_warning=search.last_warning,
        check_running=search.id in busy,
    )


def _get_or_404(session: Session, search_id: int) -> Search:
    search = session.get(Search, search_id)
    if search is None:
        raise HTTPException(404, "Search not found.")
    return search


def _check_name_free(
    session: Session, name: str, exclude_id: int | None = None
) -> None:
    query = select(Search.id).where(func.lower(Search.name) == name.lower())
    if exclude_id is not None:
        query = query.where(Search.id != exclude_id)
    if session.scalar(query) is not None:
        raise HTTPException(
            409, {"code": "duplicate_name", "message": DUPLICATE}
        )


@router.get("/api/searches", response_model=list[SearchOut])
def list_searches(session: Session = Depends(get_session)):
    searches = session.scalars(select(Search).order_by(Search.id)).all()
    busy = _busy_search_ids(session, [s.id for s in searches])
    return [_out(session, s, busy) for s in searches]


@router.post("/api/searches", response_model=SearchOut, status_code=201)
def create_search(body: SearchIn, session: Session = Depends(get_session)):
    _check_name_free(session, body.name)
    search = Search(
        **body.model_dump(exclude={"criteria"}),
        criteria=body.criteria.model_dump(mode="json"),
    )
    session.add(search)
    session.commit()
    enqueue(session, search.id, "sweep")
    return _out(session, search)


@router.get("/api/searches/{search_id}", response_model=SearchOut)
def get_search(search_id: int, session: Session = Depends(get_session)):
    return _out(session, _get_or_404(session, search_id))


@router.put("/api/searches/{search_id}", response_model=SearchOut)
def update_search(
    search_id: int, body: SearchIn, session: Session = Depends(get_session)
):
    search = _get_or_404(session, search_id)
    _check_name_free(session, body.name, exclude_id=search.id)
    new_criteria = body.criteria.model_dump(mode="json")
    old_criteria = Criteria.model_validate(search.criteria).model_dump(mode="json")
    changed = new_criteria != old_criteria
    moved = new_criteria["locations"] != old_criteria["locations"]
    if moved and search.id in _busy_search_ids(session, [search.id]):
        # A check fetched for the old area could otherwise be applied
        # against the new one and call homes off market.
        raise HTTPException(
            409, {"code": "check_running", "message": CHECK_RUNNING}
        )
    for field, value in body.model_dump(exclude={"criteria"}).items():
        setattr(search, field, value)
    search.criteria = new_criteria
    if moved and search.last_sweep_at is not None:
        # Fetch the new area without announcing it or calling the
        # removed area's homes off market.
        search.rebaseline_pending = True
    session.commit()
    if changed:
        # Rescore first so scores update before the slower fetch.
        enqueue(session, search.id, "rescore")
    if moved:
        enqueue(session, search.id, "sweep")
    return _out(session, search)


@router.delete("/api/searches/{search_id}", status_code=204)
def delete_search(search_id: int, session: Session = Depends(get_session)):
    session.delete(_get_or_404(session, search_id))
    session.commit()


@router.post("/api/geocode", response_model=GeocodeOut)
def geocode(body: GeocodeIn, provider: RoutingProvider = Depends(get_router)):
    try:
        point = provider.geocode(body.address)
    except RoutingError:
        raise HTTPException(502, ROUTING_DOWN) from None
    if point is None:
        raise HTTPException(422, ADDRESS_NOT_FOUND)
    return GeocodeOut(lat=point.lat, lon=point.lon, label=point.label)


@router.post(
    "/api/searches/{search_id}/check", status_code=202, response_model=CheckOut
)
def check_now(search_id: int, session: Session = Depends(get_session)):
    search = _get_or_404(session, search_id)
    kind = "quick" if search.last_sweep_at is not None else "sweep"
    return CheckOut(job_id=enqueue(session, search.id, kind).id)
