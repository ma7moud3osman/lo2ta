"""Periodic hub jobs. Last-run times live in the settings table so restarts don't re-run or
skip jobs."""

from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from lo2ta.hub.scheduler.service import cleanup, schedule_watched
from lo2ta.hub.settings_store import get_setting, set_setting

CAIRO = ZoneInfo("Africa/Cairo")


def _finalize_searches(session: Session, now: datetime) -> None:
    from lo2ta.hub.search import finalize_stale_searches

    finalize_stale_searches(session, now)


def _deal_scan(session: Session, now: datetime) -> None:
    from lo2ta.hub.deals import schedule_deal_scans

    schedule_deal_scans(session, now)


def _search_watches(session: Session, now: datetime) -> None:
    from lo2ta.hub.search_watches import run_search_watches

    run_search_watches(session, now)


def _discovery(session: Session, now: datetime) -> None:
    from lo2ta.hub.discovery import run_discovery

    run_discovery(session, now)


# name -> (interval, function).
JOBS: dict[str, tuple[timedelta, Callable[[Session, datetime], object]]] = {
    "schedule_watched": (timedelta(minutes=5), schedule_watched),
    "finalize_searches": (timedelta(minutes=2), _finalize_searches),
    "deal_scan": (timedelta(hours=6), _deal_scan),
    # Every 12 hours: every 6 made ~3,700 store tasks per run, three times what the workers
    # finish, so most timed out unread.
    "search_watches": (timedelta(hours=12), _search_watches),
    "discovery": (timedelta(hours=24), _discovery),
    "cleanup": (timedelta(hours=24), cleanup),
}


def _last(session: Session, name: str) -> datetime | None:
    raw = get_setting(session, f"job_last:{name}")
    return datetime.fromisoformat(raw) if raw else None


def _mark(session: Session, name: str, now: datetime) -> None:
    set_setting(session, f"job_last:{name}", now.isoformat())


def run_due_jobs(session: Session, now: datetime) -> list[str]:
    ran = []
    from lo2ta.hub.matching import MATCHING_VERSION, rematch_all

    if get_setting(session, "matching_version") != MATCHING_VERSION:
        rematch_all(session, now)
        set_setting(session, "matching_version", MATCHING_VERSION)
        ran.append("rematch")
    for name, (interval, fn) in JOBS.items():
        last = _last(session, name)
        if last is None or now - last >= interval:
            fn(session, now)
            _mark(session, name, now)
            ran.append(name)
    return ran
