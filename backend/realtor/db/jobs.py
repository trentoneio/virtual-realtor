"""Postgres-backed job queue shared by the API and the worker."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from realtor.db.models import Job, utcnow


def enqueue(session: Session, search_id: int, kind: str) -> Job:
    """Queue a job; return the existing queued one of that kind if any."""
    existing = session.scalar(
        select(Job)
        .where(
            Job.search_id == search_id,
            Job.kind == kind,
            Job.status == "queued",
        )
        .order_by(Job.created_at)
        .limit(1)
    )
    if existing is not None:
        return existing
    job = Job(search_id=search_id, kind=kind, status="queued")
    session.add(job)
    session.commit()
    return job


def claim_next(session: Session) -> Job | None:
    """Atomically claim the oldest queued job and mark it running."""
    job = session.scalar(
        select(Job)
        .where(Job.status == "queued")
        .order_by(Job.created_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        session.rollback()
        return None
    job.status = "running"
    job.started_at = utcnow()
    session.commit()
    return job


def finish(session: Session, job: Job, error: str | None) -> None:
    job.status = "failed" if error else "done"
    job.error = error
    job.finished_at = utcnow()
    session.commit()


def running_job(session: Session, search_id: int) -> Job | None:
    return session.scalar(
        select(Job)
        .where(Job.search_id == search_id, Job.status == "running")
        .order_by(Job.started_at)
        .limit(1)
    )


def fail_stale_running(session: Session, reason: str) -> int:
    """Fail every running job (call at worker start: none can be live)."""
    result = session.execute(
        update(Job)
        .where(Job.status == "running")
        .values(status="failed", error=reason, finished_at=utcnow())
    )
    session.commit()
    return result.rowcount
