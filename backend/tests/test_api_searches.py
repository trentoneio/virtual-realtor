import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realtor.api.app import create_app
from realtor.api.routes_searches import get_router, get_session
from realtor.db.models import Job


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


def test_get_put_delete_unknown_search_404(client):
    assert client.get("/api/searches/99").status_code == 404
    assert client.put("/api/searches/99", json=body()).status_code == 404
    assert client.delete("/api/searches/99").status_code == 404


def test_duplicate_name_conflict(client):
    client.post("/api/searches", json=body("Austin"))
    resp = client.post("/api/searches", json=body("austin"))
    assert resp.status_code == 409
    assert resp.json() == {"detail": "A search with that name already exists."}
    other = client.post("/api/searches", json=body("Dallas")).json()["id"]
    resp = client.put(f"/api/searches/{other}", json=body("AUSTIN"))
    assert resp.status_code == 409
    # Renaming to its own name (different case) is fine.
    assert client.put(f"/api/searches/{other}", json=body("DALLAS")).status_code == 200


def test_delete_search(client, db_session):
    sid = client.post("/api/searches", json=body()).json()["id"]
    assert client.delete(f"/api/searches/{sid}").status_code == 204
    assert client.get(f"/api/searches/{sid}").status_code == 404
    assert client.get("/api/searches").json() == []
    db_session.expire_all()
    assert jobs(db_session) == []
