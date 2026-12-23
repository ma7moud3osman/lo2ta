"""Task leasing (spec §7.1).

Rules:
- A worker only gets tasks its capabilities allow (`browser`, `residential`).
- Residential-only tasks wait `residential_fallback_seconds` before cloud workers may take them.
- A lease that expires puts the task back in the queue and counts as a failure for that worker.
- A failed/blocked task backs off and goes to a *different* worker first; the same worker may
  retry it only after SAME_WORKER_RETRY_AFTER.
- After MAX_ATTEMPTS the task is marked FAILED.
"""

from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from lo2ta.core.models import Site, Task, TaskStatus, Worker
from lo2ta.hub.settings_store import get_setting

MAX_ATTEMPTS = 6
SAME_WORKER_RETRY_AFTER = timedelta(minutes=30)
BASE_BACKOFF = timedelta(minutes=5)
MAX_BACKOFF = timedelta(hours=6)
CANDIDATE_BATCH = 200


def backoff(attempts: int, blocked: bool = False) -> timedelta:
    delay = BASE_BACKOFF * (2 ** max(attempts - 1, 0))
    if blocked:
        delay *= 3
    return min(delay, MAX_BACKOFF)


def requeue_expired(session: Session, now: datetime) -> int:
    expired = session.scalars(
        select(Task).where(Task.status == TaskStatus.LEASED, Task.lease_expires_at < now)
    ).all()
    for task in expired:
        _record_failure(task, task.lease_worker_id, now, "lease expired", blocked=False)
    return len(expired)


def _eligible(task, site, worker: Worker, now: datetime, fallback: timedelta) -> bool:
    """`task` and `site` need only the fields read here (rows of a few columns will do)."""
    caps = set(worker.capabilities or [])
    if site.needs_browser and "browser" not in caps:
        return False
    if site.needs_residential_ip and "residential" not in caps and now < task.not_before + fallback:
        return False
    return not (
        worker.id in (task.failed_worker_ids or [])
        and now < task.not_before + SAME_WORKER_RETRY_AFTER
    )


def lease_task(
    session: Session, worker: Worker, now: datetime, adapters: list[str] | None = None
) -> Task | None:
    requeue_expired(session, now)
    fallback = timedelta(seconds=int(get_setting(session, "residential_fallback_seconds")))
    lease_for = timedelta(seconds=int(get_setting(session, "lease_seconds")))

    # Only the columns `_eligible` reads: the full task is loaded once claimed. Full rows of
    # every candidate, on every lease, were a large part of the database's transfer.
    query = (
        select(
            Task.id,
            Task.not_before,
            Task.failed_worker_ids,
            Site.needs_browser,
            Site.needs_residential_ip,
        )
        .join(Site, Site.id == Task.site_id)
        .where(Task.status == TaskStatus.PENDING, Task.not_before <= now, Site.active.is_(True))
        .order_by(Task.priority.desc(), Task.not_before, Task.id)
        .limit(CANDIDATE_BATCH)
    )
    if adapters is not None:
        query = query.where(Site.adapter.in_(adapters))
    # Filter capabilities in SQL so tasks this worker can never take don't fill the batch.
    caps = set(worker.capabilities or [])
    if "browser" not in caps:
        query = query.where(Site.needs_browser.is_(False))
    if "residential" not in caps:
        query = query.where(
            or_(Site.needs_residential_ip.is_(False), Task.not_before <= now - fallback)
        )

    for row in session.execute(query).all():
        if not _eligible(row, row, worker, now, fallback):
            continue
        # Optimistic claim: only succeeds if nobody leased it in the meantime.
        claimed = session.execute(
            update(Task)
            .where(Task.id == row.id, Task.status == TaskStatus.PENDING)
            .values(
                status=TaskStatus.LEASED,
                lease_worker_id=worker.id,
                lease_expires_at=now + lease_for,
                updated_at=now,
            )
        ).rowcount
        if claimed:
            task = session.get(Task, row.id)
            session.refresh(task)  # the claim bypassed the ORM: drop any stale copy
            return task
    return None


def _record_failure(
    task: Task, worker_id: int | None, now: datetime, error: str, blocked: bool
) -> None:
    task.attempts += 1
    task.last_error = error[:2000]
    task.lease_worker_id = None
    task.lease_expires_at = None
    if worker_id is not None and worker_id not in (task.failed_worker_ids or []):
        task.failed_worker_ids = [*(task.failed_worker_ids or []), worker_id]
    if task.attempts >= MAX_ATTEMPTS:
        task.status = TaskStatus.FAILED
    else:
        task.status = TaskStatus.PENDING
        task.not_before = now + backoff(task.attempts, blocked)


def finish_task(
    session: Session, task: Task, worker: Worker, outcome: str, error: str | None, now: datetime
) -> None:
    site = session.get(Site, task.site_id)
    if outcome == "ok":
        task.status = TaskStatus.DONE
        task.lease_worker_id = None
        task.lease_expires_at = None
        task.last_error = None
        site.last_success_at = now
        site.consecutive_failures = 0
    else:
        _record_failure(task, worker.id, now, error or outcome, blocked=outcome == "blocked")
        site.last_failure_at = now
        site.consecutive_failures += 1


def has_open_task(session: Session, site_id: int, url: str, kind: str) -> bool:
    return (
        session.scalar(
            select(Task.id).where(
                Task.site_id == site_id,
                Task.url == url,
                Task.kind == kind,
                Task.status.in_([TaskStatus.PENDING, TaskStatus.LEASED]),
            )
        )
        is not None
    )
