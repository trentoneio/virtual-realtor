"""Background worker: schedules due checks and runs queued jobs."""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from realtor.config import Settings
from realtor.db.jobs import claim_next, enqueue, finish
from realtor.db.models import Job, Search, utcnow
from realtor.domain.schedule import due_check
from realtor.notify.summary import notifiers_for
from realtor.routing.base import RoutingProvider
from realtor.services.check import rescore_search, run_check
from realtor.sources.base import ListingSource

logger = logging.getLogger(__name__)

MAX_ERROR_CHARS = 500
CHECK_KINDS = ("quick", "sweep")

SessionFactory = Callable[[], Session]


def _error_text(exc: Exception) -> str:
    # Source/routing/notify errors are already sanitized of URLs and keys.
    return f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]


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
        for search in session.scalars(select(Search).order_by(Search.id)).all():
            if search.id in busy:
                continue
            if search.last_error_at is not None and search.last_error_at > (
                now - timedelta(hours=max(1, search.quick_interval_hours))
            ):
                continue  # back off after a failure instead of hammering
            kind = due_check(
                search.last_quick_at,
                search.last_sweep_at,
                search.quick_interval_hours,
                search.sweep_interval_hours,
                now,
            )
            if kind is not None:
                enqueue(session, search.id, kind)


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
    # Fresh session so a rolled-back check cannot lose the job record.
    with session_factory() as session:
        finish(session, session.get_one(Job, job.id), error)
    return True


def run_loop(
    session_factory: SessionFactory,
    source: ListingSource,
    router: RoutingProvider,
    settings: Settings,
    stop: threading.Event,
) -> None:
    """Tick until stop is set; sleep when idle. A running job finishes first."""
    while not stop.is_set():
        try:
            ran = tick(session_factory, source, router, settings, utcnow())
        except Exception:
            logger.exception("worker tick failed")
            ran = False
        if not ran:
            stop.wait(settings.worker_poll_seconds)
