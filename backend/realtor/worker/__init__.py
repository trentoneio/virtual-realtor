"""Background worker: schedules due checks and runs queued jobs."""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from realtor.config import Settings
from realtor.db.jobs import claim_next, enqueue, fail_stale_running, finish
from realtor.db.models import Job, Search, SearchListing, utcnow
from realtor.domain.schedule import due_check
from realtor.notify.summary import notifiers_for
from realtor.routing.base import RoutingProvider
from realtor.services.check import rescore_search, run_check
from realtor.sources.base import ListingSource

logger = logging.getLogger(__name__)

MAX_ERROR_CHARS = 500
CHECK_KINDS = ("quick", "sweep")
STALE_JOB_ERROR = "Worker restarted before the job finished"

SessionFactory = Callable[[], Session]


def _error_text(exc: Exception) -> str:
    # Source/routing/notify errors are already sanitized of URLs and keys.
    return f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]


# A stored breakdown item without "failed" (scored before it existed).
_LEGACY_BREAKDOWN = text(
    "EXISTS (SELECT 1 FROM jsonb_array_elements(search_listings.breakdown)"
    " AS item WHERE item -> 'failed' IS NULL)"
)


def _backfill_breakdowns(session_factory: SessionFactory) -> int:
    """Queue a rescore for each search with a legacy breakdown item.

    Until it runs, the API reports those items' outcome as unknown.
    Returns the number of searches queued.
    """
    with session_factory() as session:
        search_ids = session.scalars(
            select(SearchListing.search_id)
            .where(_LEGACY_BREAKDOWN)
            .distinct()
            .order_by(SearchListing.search_id)
        ).all()
        for search_id in search_ids:
            enqueue(session, search_id, "rescore")
    return len(search_ids)


def _enqueue_due(session_factory: SessionFactory, now: datetime) -> None:
    with session_factory() as session:
        busy = set(
            session.scalars(
                select(Job.search_id).where(
                    Job.kind.in_(CHECK_KINDS),
                    Job.status.in_(("queued", "running")),
                )
            )
        )
        for search_id in session.scalars(
            select(Search.id).order_by(Search.id)
        ).all():
            if search_id in busy:
                continue
            try:
                _enqueue_if_due(session, search_id, now)
            except Exception:
                session.rollback()
                logger.exception("scheduling search %s failed", search_id)


def _enqueue_if_due(session: Session, search_id: int, now: datetime) -> None:
    search = session.get_one(Search, search_id)
    if search.last_error_at is not None and search.last_error_at > (
        now - timedelta(hours=max(1, search.quick_interval_hours))
    ):
        return  # back off after a failure instead of hammering
    kind = due_check(
        search.last_quick_at,
        search.last_sweep_at,
        search.quick_interval_hours,
        search.sweep_interval_hours,
        now,
    )
    if kind is not None:
        enqueue(session, search_id, kind)


def _execute(
    session_factory: SessionFactory,
    job: Job,
    source: ListingSource,
    router: RoutingProvider,
    settings: Settings,
    now: datetime,
) -> None:
    with session_factory() as session:
        if job.kind == "rescore":
            rescore_search(session, job.search_id, router, now)
            return
        search = session.get_one(Search, job.search_id)
        notifiers = notifiers_for(search.ntfy_topic, search.email_to, settings)
        run_check(
            session,
            job.search_id,
            job.kind,  # type: ignore[arg-type]
            source,
            router,
            notifiers,
            settings.app_base_url,
            now,
        )


def tick(
    session_factory: SessionFactory,
    source: ListingSource,
    router: RoutingProvider,
    settings: Settings,
    now: datetime,
) -> bool:
    """Enqueue due checks, then claim and run at most one job."""
    _enqueue_due(session_factory, now)
    with session_factory() as session:
        job = claim_next(session)
    if job is None:
        return False

    error: str | None = None
    try:
        _execute(session_factory, job, source, router, settings, now)
    except Exception as exc:
        error = _error_text(exc)
        logger.warning("job %s (%s) failed: %s", job.id, job.kind, error)
    _finish_job(session_factory, job.id, error)
    return True


def _finish_job(
    session_factory: SessionFactory, job_id: int, error: str | None
) -> None:
    # Fresh session so a rolled-back check cannot lose the job record;
    # retry once on another fresh session if bookkeeping itself fails.
    for attempt in (1, 2):
        try:
            with session_factory() as session:
                finish(session, session.get_one(Job, job_id), error)
            return
        except Exception:
            logger.exception("could not finish job %s (attempt %s)", job_id, attempt)


def run_loop(
    session_factory: SessionFactory,
    source: ListingSource,
    router: RoutingProvider,
    settings: Settings,
    stop: threading.Event,
) -> None:
    """Tick until stop is set; sleep when idle. A running job finishes first."""
    with session_factory() as session:
        stale = fail_stale_running(session, STALE_JOB_ERROR)
    if stale:
        logger.warning("failed %s job(s) left running by a previous worker", stale)
    try:
        backfilled = _backfill_breakdowns(session_factory)
    except Exception:
        logger.exception("could not queue the breakdown backfill")
    else:
        if backfilled:
            logger.info(
                "queued a rescore for %s search(es) with old breakdowns",
                backfilled,
            )
    while not stop.is_set():
        try:
            ran = tick(session_factory, source, router, settings, utcnow())
        except Exception:
            logger.exception("worker tick failed")
            ran = False
        if not ran:
            stop.wait(settings.worker_poll_seconds)
