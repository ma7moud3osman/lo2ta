"""Long-tail store discovery (spec §7.2 tier 3; plan phase 4).

Sources of candidate stores:
- links users send from stores we don't know yet;
- product searches through a self-hosted SearXNG on the hub (free, no API key).
Each candidate is probed with the generic adapter; if it yields a valid EGP price the store is
added automatically (the admin gets a message right away), otherwise it is parked for review.
"""

import logging
import os
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.adapters.registry import adapter_for_url, domain_of
from lo2ta.core.i18n import t
from lo2ta.core.models import (
    CandidateStatus,
    Product,
    Site,
    SiteCandidate,
    Task,
    TaskStatus,
    User,
    Watch,
)
from lo2ta.hub.scheduler.service import enqueue_page

log = logging.getLogger("lo2ta.discovery")
MAX_PROBES_PER_RUN = 15
MAX_QUERIES_PER_RUN = 10
IGNORED_DOMAINS = {
    "google.com",
    "youtube.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "wikipedia.org",
    "reddit.com",
    "tiktok.com",
    "pinterest.com",
    "linkedin.com",
    "gsmarena.com",
    "aliexpress.com",
    "ebay.com",
    "amazon.com",
    "amazon.ae",
    "amazon.sa",
    "noon.com",
}
SEED_QUERIES = ["سعر موبايل", "سعر ثلاجة", "عروض سوبر ماركت اون لاين", "شراء احذية اون لاين مصر"]


def _generic_site(session: Session, domain: str, now: datetime) -> Site:
    site = session.scalar(select(Site).where(Site.domain == domain))
    if site is None:
        site = Site(domain=domain, name=domain, adapter="generic", tier=2, created_at=now)
        session.add(site)
        session.flush()
    return site


def note_candidate(session: Session, user: User | None, url: str, now: datetime):
    """A link from an unknown store: probe it with the generic adapter and answer the user."""
    from lo2ta.bot.logic import Reply, request_page

    domain = domain_of(url)
    if not domain:
        return None
    candidate = session.scalar(select(SiteCandidate).where(SiteCandidate.domain == domain))
    if candidate is None:
        candidate = SiteCandidate(
            domain=domain, example_url=url[:1000], source="user", created_at=now
        )
        session.add(candidate)
        session.flush()
    site = _generic_site(session, domain, now)
    if not site.active and candidate.status == CandidateStatus.PARKED:
        return [Reply(t("store_not_supported", user.language if user else "ar"))]
    if user is not None:
        request_page(session, site.id, url, None, user.telegram_id, now)
        task = session.scalar(
            select(Task).where(Task.site_id == site.id, Task.url == url).order_by(Task.id.desc())
        )
        task.payload = {**task.payload, "probe_candidate": candidate.id}
        return [Reply(t("fetching", user.language))]
    return None


def probe_hook(session: Session, task: Task, observations, now: datetime) -> None:
    payload = task.payload or {}
    if "probe_candidate" not in payload and "probe_domain" not in payload:
        return
    site = session.get(Site, task.site_id)
    candidate = session.scalar(select(SiteCandidate).where(SiteCandidate.domain == site.domain))
    if candidate is None or candidate.status == CandidateStatus.ADDED:
        return
    if task.status == TaskStatus.DONE and observations:
        candidate.status = CandidateStatus.ADDED
        candidate.checked_at = now
        site.active = True
        _report_new_store(session, candidate, now)
    elif task.status in (TaskStatus.DONE, TaskStatus.FAILED) or task.attempts >= 2:
        candidate.status = CandidateStatus.PARKED
        candidate.reason = (task.last_error or "no EGP product data")[:500]
        candidate.checked_at = now
        site.active = False
        task.status = TaskStatus.FAILED


def _report_new_store(session: Session, candidate: SiteCandidate, now: datetime) -> None:
    from lo2ta.bot.logic import admin_id
    from lo2ta.hub.cards import enqueue, user_lang

    admin = admin_id()
    if admin is None:
        return
    user = session.scalar(select(User).where(User.telegram_id == admin))
    enqueue(session, admin, t("new_stores", user_lang(user), stores=candidate.domain))
    candidate.reported_at = now


def searxng_urls(query: str, base: str, client: httpx.Client | None = None) -> list[str]:
    client = client or httpx.Client(timeout=20)
    resp = client.get(
        f"{base.rstrip('/')}/search", params={"q": query, "format": "json", "language": "ar-EG"}
    )
    resp.raise_for_status()
    return [r.get("url", "") for r in resp.json().get("results", []) if r.get("url")]


def run_discovery(session: Session, now: datetime, client: httpx.Client | None = None) -> int:
    base = os.environ.get("LO2TA_SEARXNG_URL", "").strip()
    if not base:
        return 0
    titles = list(
        session.scalars(
            select(Product.title)
            .join(Watch)
            .where(Watch.active.is_(True), Product.title != "")
            .distinct()
            .limit(MAX_QUERIES_PER_RUN)
        )
    )
    queries = [f"سعر {title[:60]}" for title in titles] + SEED_QUERIES
    known = {d for d in session.scalars(select(Site.domain))} | {
        d for d in session.scalars(select(SiteCandidate.domain))
    }
    probes = 0
    for query in queries[:MAX_QUERIES_PER_RUN]:
        try:
            urls = searxng_urls(query, base, client)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("searxng failed for %r: %s", query, e)
            continue
        for url in urls:
            domain = domain_of(url)
            if not domain or domain in known or adapter_for_url(url) is not None:
                continue
            if any(domain == d or domain.endswith("." + d) for d in IGNORED_DOMAINS):
                continue
            if not (domain.endswith(".eg") or ".eg/" in url or "egypt" in url.lower()):
                continue
            known.add(domain)
            session.add(
                SiteCandidate(
                    domain=domain, example_url=url[:1000], source="searxng", created_at=now
                )
            )
            site = _generic_site(session, domain, now)
            enqueue_page(session, site.id, url, now, payload={"probe_domain": domain})
            probes += 1
            if probes >= MAX_PROBES_PER_RUN:
                return probes
    return probes
