from sqlalchemy.orm import Session

from realtor.db import jobs
from realtor.db.models import Search


def make_search(session, name="s1") -> Search:
    search = Search(name=name, criteria={})
    session.add(search)
    session.commit()
    return search


def test_enqueue_dedupes_queued(db_session):
    s = make_search(db_session)
    first = jobs.enqueue(db_session, s.id, "quick")
    again = jobs.enqueue(db_session, s.id, "quick")
    assert again.id == first.id
    assert jobs.enqueue(db_session, s.id, "sweep").id != first.id

    # A running job does not block a new queued one.
    claimed = jobs.claim_next(db_session)
    assert claimed.id == first.id
    assert jobs.running_job(db_session, s.id).id == first.id
    assert jobs.enqueue(db_session, s.id, "quick").id != first.id


def test_claim_next_skips_locked(db_session, db_engine):
    s = make_search(db_session)
    a = jobs.enqueue(db_session, s.id, "quick")
    b = jobs.enqueue(db_session, s.id, "sweep")

    with Session(db_engine) as other:
        # Lock the oldest queued job in another transaction.
        locked = other.get(type(a), a.id, with_for_update=True)
        assert locked.id == a.id
        claimed = jobs.claim_next(db_session)
        assert claimed.id == b.id
        other.rollback()

    assert jobs.claim_next(db_session).id == a.id
    assert jobs.claim_next(db_session) is None


def test_claim_next_empty(db_session):
    assert jobs.claim_next(db_session) is None


def test_finish_records_error(db_session):
    s = make_search(db_session)
    ok = jobs.enqueue(db_session, s.id, "quick")
    jobs.claim_next(db_session)
    jobs.finish(db_session, ok, None)
    assert ok.status == "done"
    assert ok.error is None
    assert ok.finished_at is not None

    bad = jobs.enqueue(db_session, s.id, "quick")
    jobs.claim_next(db_session)
    assert bad.started_at is not None
    jobs.finish(db_session, bad, "boom")
    assert bad.status == "failed"
    assert bad.error == "boom"
    assert jobs.running_job(db_session, s.id) is None
