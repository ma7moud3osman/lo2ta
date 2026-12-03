"""Lease/report logic shared by the HTTP API and direct-database workers.

With a central database (Supabase) every worker can lease straight from it, so no publicly
reachable hub server is needed; the HTTP API stays for setups that have one.
"""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from lo2ta.core.models import PriceObservation, Site, Task, TaskStatus, Worker
from lo2ta.core.schemas import ResultIn, TaskOut
from lo2ta.hub.ingest import ingest_offers
from lo2ta.hub.leasing.service import finish_task, lease_task
from lo2ta.hub.settings_store import get_setting

IngestHook = Callable[[Session, Task, list[PriceObservation], datetime], None]


class NotLeasedError(Exception):
    """The task is not (or no longer) leased to this worker."""


def lease_for(
    session: Session, worker: Worker, now: datetime, adapters: list[str] | None
) -> TaskOut | None:
    worker.last_seen_at = now
    task = lease_task(session, worker, now, adapters)
    if task is None:
        return None
    site = session.get(Site, task.site_id)
    return TaskOut(
        id=task.id,
        kind=task.kind.value,
        site_domain=site.domain,
        adapter=site.adapter,
        url=task.url,
        payload=task.payload or {},
        delivery_zone=get_setting(session, "delivery_zone"),
        min_request_interval_s=site.min_request_interval_s,
        lease_expires_at=task.lease_expires_at,
    )


def report(
    session: Session,
    worker: Worker,
    task_id: int,
    body: ResultIn,
    now: datetime,
    hooks: list[IngestHook],
) -> None:
    worker.last_seen_at = now
    task = session.get(Task, task_id)
    if task is None or task.status != TaskStatus.LEASED or task.lease_worker_id != worker.id:
        raise NotLeasedError(task_id)
    observations = []
    if body.outcome == "ok":
        observations = ingest_offers(session, task, body.offers, worker.id, now)
    finish_task(session, task, worker, body.outcome, body.error, now)
    for hook in hooks:
        hook(session, task, observations, now)
