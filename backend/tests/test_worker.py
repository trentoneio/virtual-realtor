import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from realtor.config import Settings
from realtor.db.jobs import enqueue
from realtor.db.models import Job, ListingRow, Search, SearchListing
from realtor.sources.base import SourceError
from realtor.worker import run_loop, tick
from realtor.worker.__main__ import configure_logging
from tests.test_check import FakeRouter, FakeSource, make_criteria, make_listing

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def settings() -> Settings:
    return Settings(worker_poll_seconds=0, app_base_url="http://realtor.lan")


def make_search(session, name="Springfield", **kwargs) -> Search:
    search = Search(name=name, criteria=make_criteria(), **kwargs)
    session.add(search)
    session.commit()
    return search


def factory(db_engine):
    return sessionmaker(bind=db_engine, expire_on_commit=False)


def jobs(session) -> list[Job]:
    session.expire_all()
    return list(session.scalars(select(Job).order_by(Job.id)))


def test_tick_enqueues_due_sweep_for_new_search(db_engine, db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing()])

    ran = tick(factory(db_engine), source, FakeRouter(), settings(), NOW)

    assert ran is True
    [job] = jobs(db_session)
    assert (job.search_id, job.kind, job.status) == (search.id, "sweep", "done")
    assert job.error is None
    db_session.refresh(search)
    assert search.last_sweep_at is not None
    assert len(source.calls) == 1


def test_tick_runs_queued_rescore(db_engine, db_session):
    search = make_search(db_session, last_quick_at=NOW, last_sweep_at=NOW)
    enqueue(db_session, search.id, "rescore")
    source = FakeSource()

    ran = tick(factory(db_engine), source, FakeRouter(), settings(), NOW)

    assert ran is True
    [job] = jobs(db_session)
    assert (job.kind, job.status) == ("rescore", "done")
    assert source.calls == []  # rescore never fetches


def test_failed_job_recorded_and_loop_continues(db_engine, db_session):
    first = make_search(db_session, name="A")
    second = make_search(db_session, name="B")
    source = FakeSource()
    source.error = SourceError("listing site down")
    f = factory(db_engine)

    assert tick(f, source, FakeRouter(), settings(), NOW) is True
    failed = jobs(db_session)
    assert [j.status for j in failed] == ["failed", "queued"]
    assert failed[0].search_id == first.id
    assert failed[0].error == "SourceError: listing site down"
    assert failed[0].finished_at is not None
    db_session.refresh(first)
    assert first.last_error  # recorded by run_check, survives the rollback

    source.error = None
    assert tick(f, source, FakeRouter(), settings(), NOW) is True
    done = jobs(db_session)
    assert [j.status for j in done[:2]] == ["failed", "done"]
    assert done[1].search_id == second.id


def test_unexpected_error_backs_off(db_engine, db_session):
    make_search(db_session)
    source = FakeSource()
    source.error = ValueError("malformed record")
    f = factory(db_engine)

    for minutes in (0, 1, 2):
        tick(f, source, FakeRouter(), settings(), NOW + timedelta(minutes=minutes))

    assert len(source.calls) == 1  # not fetched again within the backoff
    assert [j.status for j in jobs(db_session)] == ["failed"]


def test_failed_job_error_truncated(db_engine, db_session):
    make_search(db_session)
    source = FakeSource()
    source.error = SourceError("x" * 2000)

    tick(factory(db_engine), source, FakeRouter(), settings(), NOW)

    [job] = jobs(db_session)
    assert len(job.error) == 500


def test_no_duplicate_enqueue_while_running(db_engine, db_session):
    search = make_search(db_session)
    db_session.add(Job(search_id=search.id, kind="sweep", status="running"))
    db_session.commit()

    ran = tick(factory(db_engine), FakeSource(), FakeRouter(), settings(), NOW)

    assert ran is False
    assert [(j.kind, j.status) for j in jobs(db_session)] == [("sweep", "running")]


def test_no_duplicate_enqueue_while_queued_other_kind(db_engine, db_session):
    search = make_search(db_session)
    enqueue(db_session, search.id, "quick")

    tick(factory(db_engine), FakeSource(), FakeRouter(), settings(), NOW)

    assert [j.kind for j in jobs(db_session)] == ["quick"]


def test_tick_idle_when_nothing_due(db_engine, db_session):
    make_search(db_session, last_quick_at=NOW, last_sweep_at=NOW)
    later = NOW + timedelta(minutes=5)

    ran = tick(factory(db_engine), FakeSource(), FakeRouter(), settings(), later)

    assert ran is False
    assert jobs(db_session) == []


def test_run_loop_exits_when_stop_set(db_engine, db_session):
    make_search(db_session)
    stop = threading.Event()
    source = FakeSource([make_listing()])
    orig = source.fetch

    def fetch_then_stop(locations, hours):
        stop.set()  # signal arrives mid-job
        return orig(locations, hours)

    source.fetch = fetch_then_stop
    run_loop(factory(db_engine), source, FakeRouter(), settings(), stop)

    [job] = jobs(db_session)
    assert job.status == "done"  # current job finished before exit


def test_configure_logging_silences_httpx():
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    configure_logging()
    assert logging.getLogger("httpx").level == logging.WARNING


def test_failed_check_backs_off_one_quick_interval(db_engine, db_session):
    search = make_search(db_session, quick_interval_hours=4)
    source = FakeSource()
    source.error = SourceError("blocked")
    f = factory(db_engine)

    assert tick(f, source, FakeRouter(), settings(), NOW) is True
    assert [j.status for j in jobs(db_session)] == ["failed"]

    soon = NOW + timedelta(seconds=30)
    assert tick(f, source, FakeRouter(), settings(), soon) is False
    assert len(jobs(db_session)) == 1

    source.error = None
    later = NOW + timedelta(hours=4, seconds=1)
    assert tick(f, source, FakeRouter(), settings(), later) is True
    statuses = [(j.search_id, j.status) for j in jobs(db_session)]
    assert statuses == [(search.id, "failed"), (search.id, "done")]


def test_stale_running_jobs_failed_on_start(db_engine, db_session):
    search = make_search(db_session, last_quick_at=NOW, last_sweep_at=NOW)
    db_session.add(Job(search_id=search.id, kind="sweep", status="running"))
    db_session.commit()
    stop = threading.Event()
    stop.set()  # loop body never runs; only startup recovery does

    run_loop(factory(db_engine), FakeSource(), FakeRouter(), settings(), stop)

    [job] = jobs(db_session)
    assert job.status == "failed"
    assert job.error == "Worker restarted before the job finished"
    assert job.finished_at is not None


def _scored_row(session, search, n, breakdown):
    row = ListingRow(
        source_id=f"src-{search.id}-{n}",
        address=f"{n} Main St",
        price=400_000,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    session.add(row)
    session.flush()
    session.add(
        SearchListing(
            search_id=search.id,
            listing_id=row.id,
            status="favorited",
            passed=False,
            breakdown=breakdown,
            first_seen_at=NOW,
        )
    )
    session.commit()


def test_start_rescores_searches_with_legacy_breakdowns(db_engine, db_session):
    item = {
        "key": "commute:Office",
        "label": "Commute (Office)",
        "value": 50,
        "sub_score": None,
        "weight": 0,
        "ignored": False,
        "mode": "dealbreaker",
    }
    legacy = make_search(db_session, name="A", last_quick_at=NOW, last_sweep_at=NOW)
    current = make_search(db_session, name="B", last_quick_at=NOW, last_sweep_at=NOW)
    _scored_row(db_session, legacy, 1, [{**item, "failed": True}])
    _scored_row(db_session, legacy, 2, [item])  # stored before "failed"
    _scored_row(db_session, current, 1, [{**item, "failed": True}])
    _scored_row(db_session, current, 2, [])
    stop = threading.Event()
    stop.set()  # only startup work runs

    run_loop(factory(db_engine), FakeSource(), FakeRouter(), settings(), stop)

    queued = [(j.search_id, j.kind, j.status) for j in jobs(db_session)]
    assert queued == [(legacy.id, "rescore", "queued")]


def test_finish_retried_once_on_fresh_session(db_engine, db_session, monkeypatch):
    import realtor.worker as worker

    make_search(db_session)
    real_finish = worker.finish
    calls = []

    def flaky_finish(session, job, error):
        calls.append(job.id)
        if len(calls) == 1:
            raise RuntimeError("connection lost")
        real_finish(session, job, error)

    monkeypatch.setattr(worker, "finish", flaky_finish)

    source = FakeSource([make_listing()])
    tick(factory(db_engine), source, FakeRouter(), settings(), NOW)

    assert len(calls) == 2
    [job] = jobs(db_session)
    assert job.status == "done"


def test_scheduling_error_does_not_block_queued_jobs(
    db_engine, db_session, monkeypatch
):
    import realtor.worker as worker

    bad = make_search(db_session, name="A")
    good = make_search(db_session, name="B", last_quick_at=NOW, last_sweep_at=NOW)
    enqueue(db_session, good.id, "rescore")
    real_enqueue = worker.enqueue

    def flaky_enqueue(session, search_id, kind):
        if search_id == bad.id:
            raise RuntimeError("boom")
        return real_enqueue(session, search_id, kind)

    monkeypatch.setattr(worker, "enqueue", flaky_enqueue)

    ran = tick(factory(db_engine), FakeSource(), FakeRouter(), settings(), NOW)

    assert ran is True
    [job] = jobs(db_session)
    assert (job.search_id, job.kind, job.status) == (good.id, "rescore", "done")
