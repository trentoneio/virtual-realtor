from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from realtor.api.app import create_app
from realtor.api.routes_listings import get_now
from realtor.api.routes_searches import get_session
from realtor.db.models import ListingRow, Search, SearchListing

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


@pytest.fixture
def client(db_session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_now] = lambda: NOW
    with TestClient(app) as c:
        yield c


@pytest.fixture
def search(db_session):
    s = Search(name="Austin", criteria={"locations": ["Austin, TX"]})
    db_session.add(s)
    db_session.commit()
    return s


def add(db_session, search, n, *, price=500_000, score=None, **kw):
    row = ListingRow(
        source_id=f"src-{n}",
        address=f"{n} Main St",
        price=price,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    db_session.add(row)
    db_session.flush()
    fields = {"passed": True, "status": "new", "first_seen_at": NOW}
    fields.update(kw)
    db_session.add(
        SearchListing(
            search_id=search.id, listing_id=row.id, score=score, **fields
        )
    )
    db_session.commit()
    return row.id


def url(search, tab=None):
    base = f"/api/searches/{search.id}/listings"
    return f"{base}?tab={tab}" if tab else base


def ids(resp):
    return [h["listing_id"] for h in resp.json()["listings"]]


def status_url(search, lid):
    return f"/api/searches/{search.id}/listings/{lid}/status"


def test_tabs_filter_and_counts(client, db_session, search):
    new = add(db_session, search, 1, score=80)
    seen = add(db_session, search, 2, score=70, status="seen")
    fav = add(db_session, search, 3, score=60, status="favorited")
    out = add(db_session, search, 4, score=50, status="ruled_out")
    off = add(db_session, search, 5, score=90, off_market=True)
    add(db_session, search, 6, passed=False)
    assert ids(client.get(url(search, "new"))) == [new]
    assert ids(client.get(url(search, "all"))) == [new, seen, fav]
    assert ids(client.get(url(search, "shortlist"))) == [fav]
    assert ids(client.get(url(search, "ruled_out"))) == [out]
    assert off not in ids(client.get(url(search, "all")))
    counts = client.get(url(search)).json()["counts"]
    assert counts == {"new": 1, "all": 3, "shortlist": 1, "ruled_out": 1}


def test_sort_unscored_last(client, db_session, search):
    a = add(db_session, search, 1, score=50, price=300_000)
    b = add(db_session, search, 2, score=90)
    c = add(db_session, search, 3, score=None, price=100_000)
    d = add(db_session, search, 4, score=None, price=200_000)
    e = add(db_session, search, 5, score=50, price=250_000)
    assert ids(client.get(url(search, "all"))) == [b, e, a, c, d]


def test_listing_fields_serialized(client, db_session, search):
    lid = add(
        db_session,
        search,
        1,
        score=77.5,
        payment={
            "total": 3000.0,
            "principal_interest": 2000.0,
            "tax": 500.0,
            "insurance": 200.0,
            "pmi": 100.0,
            "hoa": 200.0,
        },
        breakdown=[
            {
                "key": "price",
                "label": "Price",
                "value": 500000,
                "sub_score": 1.0,
                "weight": 5,
                "ignored": False,
            },
            {
                "key": "beds",
                "label": "Bedrooms",
                "value": 3,
                "sub_score": None,
                "weight": 0,
                "ignored": False,
            },
        ],
        notes=["note"],
        commutes=[
            {"label": "Work", "minutes": 20.0, "estimated": True, "padded": True}
        ],
    )
    [h] = client.get(url(search)).json()["listings"]
    assert h["listing_id"] == lid
    assert h["payment"]["total"] == 3000.0
    assert h["breakdown"][0]["key"] == "price"
    # Rows scored before mode existed still say what they were ...
    assert h["breakdown"][0]["mode"] == "preference"
    assert h["breakdown"][1]["mode"] == "dealbreaker"
    # ... but a missing outcome is unknown, never a pass.
    assert h["breakdown"][1]["failed"] is None
    assert h["notes"] == ["note"]
    assert h["commutes"][0]["padded"] is True
    assert h["score"] == 77.5


def test_price_drop_tag_within_14_days(client, db_session, search):
    recent = add(
        db_session,
        search,
        1,
        status="seen",
        price_drop_amount=10_000,
        price_drop_at=NOW - timedelta(days=13),
    )
    old = add(
        db_session,
        search,
        2,
        status="seen",
        price_drop_amount=10_000,
        price_drop_at=NOW - timedelta(days=15),
    )
    resurf = add(
        db_session,
        search,
        3,
        resurfaced=True,
        price_drop_amount=25_000,
        price_drop_at=NOW - timedelta(days=1),
    )
    tags = {
        h["listing_id"]: h["tags"]
        for h in client.get(url(search, "all")).json()["listings"]
    }
    assert tags[recent] == [{"kind": "price_drop", "amount": 10_000}]
    assert tags[old] == []
    assert tags[resurf] == [
        {"kind": "new", "amount": None},
        {"kind": "resurfaced", "amount": 25_000},
    ]


def test_resurfaced_amount_measured_from_baseline(client, db_session, search):
    # Ruled out at 400k, resurfaced at 375k, then a further 5k step drop.
    lid = add(
        db_session,
        search,
        1,
        price=370_000,
        resurfaced=True,
        baseline_price=400_000,
        price_drop_amount=5_000,
        price_drop_at=NOW,
    )
    [home] = client.get(url(search, "new")).json()["listings"]
    assert home["listing_id"] == lid
    assert {"kind": "resurfaced", "amount": 30_000} in home["tags"]


def test_rule_out_sets_baseline_and_hides(client, db_session, search):
    lid = add(db_session, search, 1, score=80, price=450_000)
    resp = client.post(status_url(search, lid), json={"status": "ruled_out"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ruled_out"
    db_session.expire_all()
    sl = db_session.get(SearchListing, (search.id, lid))
    assert sl.baseline_price == 450_000
    assert ids(client.get(url(search, "all"))) == []
    assert ids(client.get(url(search, "ruled_out"))) == [lid]


def test_favorite_off_market_stays_in_shortlist(client, db_session, search):
    lid = add(db_session, search, 1, off_market=True)
    resp = client.post(status_url(search, lid), json={"status": "favorited"})
    assert resp.status_code == 200
    assert [t["kind"] for t in resp.json()["tags"]] == ["off_market"]
    assert ids(client.get(url(search, "shortlist"))) == [lid]
    assert ids(client.get(url(search, "all"))) == []


def test_mark_all_seen(client, db_session, search):
    a = add(db_session, search, 1)
    b = add(db_session, search, 2)
    fav = add(db_session, search, 3, status="favorited")
    hidden = add(db_session, search, 4, passed=False)
    off = add(db_session, search, 5, off_market=True)
    resp = client.post(f"/api/searches/{search.id}/mark-all-seen")
    assert resp.json() == {"updated": 2}
    db_session.expire_all()

    def status(i):
        return db_session.get(SearchListing, (search.id, i)).status

    assert [status(a), status(b)] == ["seen", "seen"]
    assert status(fav) == "favorited"
    assert status(hidden) == "new"
    assert status(off) == "new"
    assert client.get(url(search)).json()["counts"]["new"] == 0


def test_unknown_listing_404(client, db_session, search):
    resp = client.post(status_url(search, 999), json={"status": "seen"})
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Home not found in this search."}
    resp = client.get("/api/searches/999/listings")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Search not found."}
    resp = client.post("/api/searches/999/mark-all-seen")
    assert resp.status_code == 404


def test_unavailable_commute_serializes(client, db_session, search):
    add(
        db_session,
        search,
        1,
        commutes=[
            {
                "label": "Alex → office",
                "minutes": None,
                "estimated": True,
                "padded": False,
            }
        ],
    )
    resp = client.get(url(search))
    assert resp.status_code == 200
    assert resp.json()["listings"][0]["commutes"][0]["minutes"] is None


def test_price_edge_item_serializes(client, db_session, search):
    add(
        db_session,
        search,
        1,
        score=99.0,
        breakdown=[
            {
                "key": "price_edge",
                "label": "Price edge",
                "value": 1.2,
                "sub_score": None,
                "weight": 0,
                "ignored": False,
                "mode": "bonus",
                "failed": False,
            }
        ],
    )
    [h] = client.get(url(search)).json()["listings"]
    assert h["breakdown"][0]["mode"] == "bonus"
    assert h["breakdown"][0]["value"] == 1.2


def page(client, search, tab="all", **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    resp = client.get(f"{url(search, tab)}&{query}" if query else url(search, tab))
    assert resp.status_code == 200
    return resp.json()


def test_listings_paged_ten_by_default(client, db_session, search):
    # Inserted in an order unrelated to the sort: scores 1..23.
    by_score = {}
    for n in (5, 17, 1, 23, 9, 12, 3, 20, 14, 7, 22, 2, 11, 19, 6, 15, 8,
              21, 4, 13, 18, 10, 16):
        by_score[n] = add(db_session, search, n, score=float(n))
    expected = [by_score[n] for n in range(23, 0, -1)]

    first = page(client, search)
    assert (first["page"], first["page_size"], first["total"]) == (1, 10, 23)
    assert [h["listing_id"] for h in first["listings"]] == expected[:10]
    assert first["counts"]["all"] == 23

    second = page(client, search, page=2)
    assert [h["listing_id"] for h in second["listings"]] == expected[10:20]
    third = page(client, search, page=3)
    assert [h["listing_id"] for h in third["listings"]] == expected[20:]

    big = page(client, search, page=1, page_size=50)
    assert [h["listing_id"] for h in big["listings"]] == expected


def test_out_of_range_page_returns_last_page(client, db_session, search):
    for n in range(1, 13):
        add(db_session, search, n, score=float(n))
    data = page(client, search, page=7)
    assert data["page"] == 2 and data["total"] == 12
    assert len(data["listings"]) == 2


def test_empty_tab_page(client, db_session, search):
    add(db_session, search, 1, score=50)
    data = page(client, search, tab="shortlist", page=3)
    assert (data["page"], data["total"], data["listings"]) == (1, 0, [])
    assert data["counts"]["all"] == 1


@pytest.mark.parametrize("params", ["page=0", "page_size=0", "page_size=51"])
def test_bad_paging_rejected(client, db_session, search, params):
    assert client.get(f"{url(search, 'all')}&{params}").status_code == 422


def test_kept_homes_hold_their_place_in_the_tab(client, db_session, search):
    lids = [add(db_session, search, n, score=float(100 - n)) for n in range(1, 16)]
    # The client opened homes 1 and 2 (now seen) on New's first page.
    for lid in lids[:2]:
        sl = db_session.get(SearchListing, (search.id, lid))
        sl.status = "seen"
    db_session.commit()
    keep = f"{lids[0]},{lids[1]}"

    second = page(client, search, tab="new", page=2, keep=keep)
    # Offsets do not shift: page 2 still starts at the 11th home.
    assert [h["listing_id"] for h in second["listings"]] == lids[10:]
    assert second["total"] == 15
    assert second["counts"]["new"] == 13  # header counts stay true

    first = page(client, search, tab="new", keep=keep)
    assert [h["listing_id"] for h in first["listings"]] == lids[:10]
    assert first["listings"][0]["status"] == "seen"

    # Without keep they drop out as before.
    plain = page(client, search, tab="new", page=2)
    assert [h["listing_id"] for h in plain["listings"]] == lids[12:]


def test_keep_holds_a_ruled_out_home_on_all(client, db_session, search):
    out = add(db_session, search, 1, score=90, status="ruled_out")
    other = add(db_session, search, 2, score=80)
    data = page(client, search, tab="all", keep=str(out))
    assert [h["listing_id"] for h in data["listings"]] == [out, other]
    assert data["total"] == 2 and data["counts"]["all"] == 1


def test_keep_ignores_homes_of_other_searches(client, db_session, search):
    other = Search(name="Other", criteria={"locations": ["Boise, ID"]})
    db_session.add(other)
    db_session.commit()
    foreign = add(db_session, other, 9, score=99)
    mine = add(db_session, search, 1, score=50)
    data = page(client, search, tab="new", keep=str(foreign))
    assert [h["listing_id"] for h in data["listings"]] == [mine]


@pytest.mark.parametrize(
    "keep",
    [
        "1,x",
        "12345678901",  # more than 10 digits
        ",".join(str(i) for i in range(1, 502)),  # more than 500 ids
    ],
)
def test_bad_keep_rejected(client, db_session, search, keep):
    resp = client.get(f"{url(search, 'new')}&keep={keep}")
    assert resp.status_code == 422


def test_keep_accepts_500_ids(client, db_session, search):
    keep = ",".join(str(i) for i in range(1, 501))
    assert client.get(f"{url(search, 'new')}&keep={keep}").status_code == 200
