"""Periodic re-checks (spec §7.8): watched products every ~2h with jitter; nothing for
listings nobody watches (deal discovery has its own schedule)."""

import random
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from lo2ta.core.models import (
    Listing,
    MatchStatus,
    PriceObservation,
    Task,
    TaskKind,
    TaskStatus,
    User,
    Watch,
)
from lo2ta.hub.leasing.service import has_open_task

WATCH_INTERVAL = timedelta(hours=2)
WATCH_JITTER = timedelta(minutes=45)
KEEP_FINISHED_TASKS = timedelta(days=7)
WATCH_PRIORITY = 10


def enqueue_page(
    session: Session,
    site_id: int,
    url: str,
    now: datetime,
    *,
    kind: TaskKind = TaskKind.FETCH_PAGE,
    payload: dict | None = None,
    priority: int = 0,
    delay: timedelta = timedelta(0),
) -> Task | None:
    if has_open_task(session, site_id, url, kind):
        return None
    task = Task(
        site_id=site_id,
        url=url,
        kind=kind,
        payload=payload or {},
        priority=priority,
        not_before=now + delay,
        created_at=now,
    )
    session.add(task)
    session.flush()
    return task


def schedule_watched(session: Session, now: datetime, rng: random.Random | None = None) -> int:
    rng = rng or random.Random()
    watched_products = (
        select(Watch.product_id)
        .join(User)
        .where(Watch.active.is_(True), User.active.is_(True))
        .distinct()
    )
    last_seen = (
        select(PriceObservation.listing_id, func.max(PriceObservation.observed_at).label("last"))
        .group_by(PriceObservation.listing_id)
        .subquery()
    )
    rows = session.execute(
        select(Listing, last_seen.c.last)
        .outerjoin(last_seen, last_seen.c.listing_id == Listing.id)
        .where(
            Listing.product_id.in_(watched_products),
            Listing.active.is_(True),
            Listing.match_status != MatchStatus.UNCERTAIN,
        )
    ).all()
    # One page holds every seller's offer: schedule by page, using its most recent check.
    pages: dict[tuple[int, str], tuple[Listing, datetime | None]] = {}
    for listing, last in rows:
        key = (listing.site_id, listing.url)
        prev = pages.get(key)
        if prev is None or (last and (prev[1] is None or last > prev[1])):
            pages[key] = (listing, last)
    created = 0
    for (site_id, url), (listing, last) in pages.items():
        jitter = timedelta(seconds=rng.uniform(0, WATCH_JITTER.total_seconds()))
        if last is not None and now - last < WATCH_INTERVAL + jitter:
            continue
        if enqueue_page(
            session,
            site_id,
            url,
            now,
            payload={"product_id": listing.product_id},
            priority=WATCH_PRIORITY,
        ):
            created += 1
    return created


def cleanup(session: Session, now: datetime) -> int:
    return session.execute(
        delete(Task).where(
            Task.status.in_([TaskStatus.DONE, TaskStatus.FAILED]),
            Task.updated_at < now - KEEP_FINISHED_TASKS,
        )
    ).rowcount
