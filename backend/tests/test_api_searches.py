import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realtor.api.app import create_app
from realtor.api.routes_searches import get_router, get_session
from realtor.config import get_settings
from realtor.db.models import Job, Search, utcnow
from realtor.routing.base import GeoPoint, RoutingError


@pytest.fixture
def client(db_session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as c:
        yield c


def criteria(**overrides):
    base = {"locations": ["Austin, TX"], "finance": {"down_payment_percent": 20}}
    base.update(overrides)
    return base


def body(name="Austin", **overrides):
    return {"name": name, "criteria": criteria(), **overrides}


def jobs(db_session, kind=None):
    q = select(Job).order_by(Job.id)
    if kind:
        q = q.where(Job.kind == kind)
    return db_session.scalars(q).all()


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_create_search_enqueues_sweep(client, db_session):
    resp = client.post("/api/searches", json=body())
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Austin"
    assert data["quick_interval_hours"] == 4
    assert data["sweep_interval_hours"] == 24
    assert data["last_sweep_at"] is None
    assert data["check_running"] is True
    assert data["last_warning"] is None
    assert data["next_check_at"]
    [job] = jobs(db_session)
    assert (job.kind, job.status, job.search_id) == ("sweep", "queued", data["id"])
    assert client.get("/api/searches").json()[0]["id"] == data["id"]
    assert client.get(f"/api/searches/{data['id']}").json()["name"] == "Austin"


def test_commute_without_coordinates_rejected(client):
    commute = {
        "label": "Work",
        "address": "1 Main St",
        "travel_mode": "drive",
    }
    resp = client.post(
        "/api/searches",
        json={"name": "X", "criteria": criteria(commutes=[commute])},
    )
    assert resp.status_code == 422


def test_quick_interval_below_minimum_rejected(client):
    resp = client.post("/api/searches", json=body(quick_interval_hours=0))
    assert resp.status_code == 422
    resp = client.post("/api/searches", json=body(sweep_interval_hours=23))
    assert resp.status_code == 422


def test_blank_notification_fields_become_null(client):
    resp = client.post("/api/searches", json=body(ntfy_topic="", email_to=" "))
    assert resp.json()["ntfy_topic"] is None
    assert resp.json()["email_to"] is None


def test_update_criteria_enqueues_rescore(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    # Same criteria, new interval: no rescore.
    resp = client.put(f"/api/searches/{sid}", json=body(quick_interval_hours=2))
    assert resp.status_code == 200
    assert resp.json()["quick_interval_hours"] == 2
    assert jobs(db_session, "rescore") == []
    changed = {"name": "Austin", "criteria": criteria(rush_hour_padding_percent=20)}
    resp = client.put(f"/api/searches/{sid}", json=changed)
    assert resp.status_code == 200
    assert resp.json()["criteria"]["rush_hour_padding_percent"] == 20
    assert len(jobs(db_session, "rescore")) == 1


def test_location_change_enqueues_rebaseline_sweep(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    for j in jobs(db_session):
        j.status = "done"
    db_session.get(Search, sid).last_sweep_at = utcnow()
    db_session.commit()

    other = {"name": "Austin", "criteria": criteria(rush_hour_padding_percent=5)}
    client.put(f"/api/searches/{sid}", json=other)
    assert [j.kind for j in jobs(db_session, "sweep")] == ["sweep"]  # create only
    assert db_session.get(Search, sid).rebaseline_pending is False
    for j in jobs(db_session):
        j.status = "done"  # the rescore finished
    db_session.commit()

    moved = {
        "name": "Austin",
        "criteria": criteria(
            locations=["Round Rock, TX"], rush_hour_padding_percent=5
        ),
    }
    client.put(f"/api/searches/{sid}", json=moved)
    queued = [j.kind for j in jobs(db_session) if j.status == "queued"]
    assert "sweep" in queued
    db_session.expire_all()
    assert db_session.get(Search, sid).rebaseline_pending is True


@pytest.mark.parametrize("status", ["queued", "running"])
@pytest.mark.parametrize("kind", ["sweep", "quick", "rescore"])
def test_location_change_blocked_while_busy(client, db_session, status, kind):
    sid = client.post("/api/searches", json=body()).json()["id"]
    for j in jobs(db_session):
        j.status = "done"
    db_session.add(Job(search_id=sid, kind=kind, status=status))
    db_session.get(Search, sid).last_sweep_at = utcnow()
    db_session.commit()

    moved = {"name": "Austin", "criteria": criteria(locations=["Round Rock, TX"])}
    resp = client.put(f"/api/searches/{sid}", json=moved)

    assert resp.status_code == 409
    assert resp.json()["detail"] == {
        "code": "check_running",
        "message": (
            "A check is running for this search. Try again when it finishes."
        ),
    }
    db_session.expire_all()
    search = db_session.get(Search, sid)
    assert search.criteria["locations"] == ["Austin, TX"]
    assert search.rebaseline_pending is False


def test_other_edits_allowed_while_busy(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]  # sweep queued
    changed = {
        "name": "Austin 2",
        "criteria": criteria(rush_hour_padding_percent=20),
    }
    resp = client.put(f"/api/searches/{sid}", json=changed)
    assert resp.status_code == 200
    assert resp.json()["name"] == "Austin 2"


def test_get_put_delete_unknown_search_404(client):
    assert client.get("/api/searches/99").status_code == 404
    assert client.put("/api/searches/99", json=body()).status_code == 404
    assert client.delete("/api/searches/99").status_code == 404


def test_duplicate_name_conflict(client):
    client.post("/api/searches", json=body("Austin"))
    resp = client.post("/api/searches", json=body("austin"))
    assert resp.status_code == 409
    assert resp.json() == {
        "detail": {
            "code": "duplicate_name",
            "message": "A search with that name already exists.",
        }
    }
    other = client.post("/api/searches", json=body("Dallas")).json()["id"]
    resp = client.put(f"/api/searches/{other}", json=body("AUSTIN"))
    assert resp.status_code == 409
    # Renaming to its own name (different case) is fine.
    assert client.put(f"/api/searches/{other}", json=body("DALLAS")).status_code == 200


class FakeRouter:
    def __init__(self, point=None, error=None):
        self.point = point
        self.error = error

    def geocode(self, address):
        if self.error:
            raise self.error
        return self.point


def with_router(client, router):
    client.app.dependency_overrides[get_router] = lambda: router


def test_geocode_ok_and_not_found(client):
    with_router(client, FakeRouter(GeoPoint(30.27, -97.74, "Austin, TX, USA")))
    resp = client.post("/api/geocode", json={"address": "Austin"})
    assert resp.status_code == 200
    assert resp.json() == {"lat": 30.27, "lon": -97.74, "label": "Austin, TX, USA"}
    with_router(client, FakeRouter(None))
    resp = client.post("/api/geocode", json={"address": "zzzz"})
    assert resp.status_code == 422
    assert resp.json() == {
        "detail": "Couldn't find that address — try adding the city and state."
    }


def test_geocode_routing_error_is_502(client):
    with_router(client, FakeRouter(error=RoutingError("boom")))
    resp = client.post("/api/geocode", json={"address": "Austin"})
    assert resp.status_code == 502
    assert resp.json() == {
        "detail": "Couldn't reach the commute service — try again in a minute."
    }


def test_geocode_without_ors_key_is_503(client, monkeypatch):
    monkeypatch.setenv("ORS_API_KEY", "")
    get_settings.cache_clear()
    try:
        resp = client.post("/api/geocode", json={"address": "Austin"})
    finally:
        get_settings.cache_clear()
    assert resp.status_code == 503
    assert resp.json() == {
        "detail": "Commute lookup needs an OpenRouteService key — "
        "add ORS_API_KEY to .env."
    }


def test_check_now_enqueues_sweep_then_quick(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    resp = client.post(f"/api/searches/{sid}/check")
    assert resp.status_code == 202
    # Never swept: the queued sweep from creation is reused.
    [job] = jobs(db_session)
    assert resp.json() == {"job_id": job.id}
    assert job.kind == "sweep"


def test_check_now_enqueues_quick_after_first_sweep(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    search = db_session.get(Search, sid)
    search.last_sweep_at = utcnow()
    db_session.commit()
    resp = client.post(f"/api/searches/{sid}/check")
    assert resp.status_code == 202
    [job] = jobs(db_session, "quick")
    assert resp.json() == {"job_id": job.id}
    assert job.status == "queued"
    assert client.get(f"/api/searches/{sid}").json()["check_running"] is True
    # Pressing again does not pile up duplicate jobs.
    again = client.post(f"/api/searches/{sid}/check")
    assert again.json() == {"job_id": job.id}


def test_check_unknown_search_404(client):
    assert client.post("/api/searches/99/check").status_code == 404


def test_check_running_while_rescore_queued(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    for j in jobs(db_session):
        j.status = "done"
    db_session.commit()
    client.put(
        f"/api/searches/{sid}",
        json={"name": "Austin", "criteria": criteria(rush_hour_padding_percent=5)},
    )
    # Results must poll until the rescore lands, then reload.
    assert client.get(f"/api/searches/{sid}").json()["check_running"] is True
    for j in jobs(db_session):
        j.status = "done"
    db_session.commit()
    assert client.get(f"/api/searches/{sid}").json()["check_running"] is False


def test_delete_search(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    assert client.delete(f"/api/searches/{sid}").status_code == 204
    assert client.get(f"/api/searches/{sid}").status_code == 404
    assert client.get("/api/searches").json() == []
    db_session.expire_all()
    assert jobs(db_session) == []


def test_search_reports_last_warning(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    db_session.get(Search, sid).last_warning = "Some areas returned incomplete results: x"
    db_session.commit()
    data = client.get(f"/api/searches/{sid}").json()
    assert data["last_warning"] == "Some areas returned incomplete results: x"
