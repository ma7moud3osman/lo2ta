"""Search watches: follow a whole kind of product (design: specs/2026-12-08-search-watches).

Every run re-searches each watch's queries silently on every store; results that pass the
title rules are sent to the owner when they are a real discount or cost at most the limit.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lo2ta.core.i18n import fmt_price, t
from lo2ta.core.models import (
    AlertKind,
    AlertLog,
    Listing,
    Search,
    SearchWatch,
    StockStatus,
)
from lo2ta.core.pricing import effective_price, honesty
from lo2ta.hub.alerts.service import log_alert, should_alert
from lo2ta.hub.cards import enqueue, history, latest_obs, user_lang

MAX_PER_RUN = 8  # messages per watch per run; the rest follow on later runs
RESULTS_PER_STORE = 40
SPREAD = timedelta(minutes=3)  # between one query's store searches and the next
# Below a person's own search (90) and watched-product checks (10), above deal scans (1): a watch
# run is ~3,000 store searches and must never make other work wait behind it.
WATCH_SEARCH_PRIORITY = 5


def run_search_watches(session: Session, now: datetime) -> int:
    from lo2ta.hub.search import _create

    created = 0
    for watch in session.scalars(select(SearchWatch).where(SearchWatch.active.is_(True))):
        for query in watch.queries:
            # Spread the run so stores (Amazon answers 503 to bursts) see one search at a time.
            search = _create(
                session, query, None, None, now + SPREAD * created, priority=WATCH_SEARCH_PRIORITY
            )
            if search is not None:
                search.watch_id = watch.id
                created += 1
        watch.last_run_at = now
    return created


def title_passes(watch: SearchWatch, title: str) -> bool:
    low = (title or "").lower()
    if any(word in low for word in watch.exclude):
        return False
    return all(any(word in low for word in group) for group in watch.require_any)


def _why(session: Session, watch: SearchWatch, listing: Listing, price: int, obs, now, lang):
    """(reason, honesty score) when the result is worth sending, else None."""
    from lo2ta.hub.deals import (
        DIGEST_MIN,
        INSTANT_MIN_HONESTY,
        PRICE_ERROR,
        _cheapest_other,
    )

    other = _cheapest_other(session, listing, now)
    h = honesty(
        obs,
        history(session, listing.id, before=obs.observed_at),
        now,
        cheapest_other=other[0] if other else None,
    )
    if h.score is not None and h.discount_pct is not None:
        ref = fmt_price(h.reference, lang)
        if h.discount_pct >= PRICE_ERROR and h.verdict != "fake":
            return t("reason_price_error", lang, pct=h.discount_pct, ref=ref), h.score
        if h.discount_pct >= DIGEST_MIN and h.score >= INSTANT_MIN_HONESTY:
            return t("reason_below_reference", lang, pct=h.discount_pct, ref=ref), h.score
    if watch.max_price_piasters is not None and price <= watch.max_price_piasters:
        return t("reason_under_max", lang, max=fmt_price(watch.max_price_piasters, lang)), h.score
    return None


def _sent_this_run(session: Session, watch: SearchWatch) -> int:
    return session.scalar(
        select(func.count(AlertLog.id)).where(
            AlertLog.user_id == watch.user_id,
            AlertLog.kind == AlertKind.SEARCH_WATCH,
            AlertLog.sent_at >= watch.last_run_at,
        )
    )


def check_results(session: Session, search: Search, listing_ids: list[int], now: datetime) -> int:
    from lo2ta.hub.deals import deal_message

    watch = session.get(SearchWatch, search.watch_id)
    if watch is None or not watch.active:
        return 0
    lang = user_lang(watch.user)
    sent = 0
    for listing_id in listing_ids:
        if watch.last_run_at and _sent_this_run(session, watch) >= MAX_PER_RUN:
            break
        listing = session.get(Listing, listing_id)
        if listing is None or not title_passes(watch, listing.title):
            continue
        obs = latest_obs(session, listing.id)
        if obs is None or obs.stock == StockStatus.OUT_OF_STOCK:
            continue
        price = effective_price(obs)
        if watch.min_price_piasters is not None and price < watch.min_price_piasters:
            continue
        if not should_alert(session, watch.user_id, listing.id, AlertKind.SEARCH_WATCH, price):
            continue
        why = _why(session, watch, listing, price, obs, now, lang)
        if why is None:
            continue
        reason, score = why
        text, buttons = deal_message(
            session,
            listing,
            price,
            lang,
            t("alert_watch_header", lang, name=watch.name),
            reason,
            score,
        )
        enqueue(
            session, watch.user.telegram_id, text, buttons, html=True, photo_url=listing.image_url
        )
        log_alert(session, watch.user_id, listing.id, AlertKind.SEARCH_WATCH, price, now)
        session.flush()
        sent += 1
    return sent
