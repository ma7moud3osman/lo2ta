"""Deal discovery (spec §7.5, §7.11, §7.12; plan phase 3).

Flow: scan deals/category pages → evaluate each listing against its own history and other
stores → on marketplaces, re-read the product page to learn the seller → an instant alert as soon
as the deal is found (third-party sellers marked), or held until the admin confirms a match.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.adapters.registry import all_adapters, seed_sites
from lo2ta.core.i18n import category_name, fmt_number, fmt_price, t
from lo2ta.core.models import (
    AlertKind,
    DealEvent,
    DealLevel,
    Listing,
    MatchStatus,
    PriceObservation,
    SellerType,
    Site,
    StockStatus,
    Task,
    TaskKind,
    TaskStatus,
    User,
)
from lo2ta.core.pricing import effective_price, history_days, honesty, lowest
from lo2ta.hub.alerts.service import log_alert, should_alert
from lo2ta.hub.cards import (
    enqueue,
    history,
    is_import_store,
    latest_obs,
    store_name,
    store_note,
)
from lo2ta.hub.display import display_name, esc, link, spec_line
from lo2ta.hub.matching import attach_listing
from lo2ta.hub.scheduler.service import enqueue_page

# Starting thresholds (spec §7.5) — tune on real data.
INSTANT_BELOW_REFERENCE = 25
INSTANT_MIN_HONESTY = 70
INSTANT_BELOW_OTHERS = 20
PRICE_ERROR = 50
DIGEST_MIN = 10
DEAL_SCAN_PRIORITY = 1
SELLER_CHECK_PRIORITY = 50
OTHER_STORE_FRESH = timedelta(days=3)
REPEAT_EVENT_AFTER = timedelta(days=2)
ATL_MIN_DROP = 0.03  # a new all-time low must beat the previous one by ≥3% to be news


def schedule_deal_scans(session: Session, now: datetime) -> int:
    seed_sites(session)
    adapters = all_adapters()
    created = 0
    for site in session.scalars(select(Site).where(Site.active.is_(True))):
        adapter = adapters.get(site.adapter)
        if adapter is None:
            continue
        for category, urls in adapter.deal_pages.items():
            for url in urls:
                if enqueue_page(
                    session,
                    site.id,
                    url,
                    now,
                    kind=TaskKind.FETCH_LISTING,
                    payload={"deal_category": category},
                    priority=DEAL_SCAN_PRIORITY,
                ):
                    created += 1
    return created


def _cheapest_other(
    session: Session, listing: Listing, now: datetime
) -> tuple[int, Listing] | None:
    if listing.product_id is None or listing.match_status == MatchStatus.UNCERTAIN:
        return None
    best = None
    for other in session.scalars(
        select(Listing).where(
            Listing.product_id == listing.product_id,
            Listing.site_id != listing.site_id,
            Listing.match_status != MatchStatus.UNCERTAIN,
            Listing.active.is_(True),
        )
    ):
        obs = latest_obs(session, other.id)
        if obs is None or obs.stock == StockStatus.OUT_OF_STOCK:
            continue
        if now - obs.observed_at > OTHER_STORE_FRESH:
            continue
        price = effective_price(obs)
        if best is None or price < best[0]:
            best = (price, other)
    return best


def import_offer_wins(session: Session, listing: Listing, price: int, now: datetime) -> bool:
    """An import store's offer (Ubuy: price + estimated shipping and customs) counts only when
    it is cheaper than the cheapest other store selling the same product now (owner's decision
    2026-12-14); with no other store to compare, it is not sent. Other stores always count."""
    if not is_import_store(listing):
        return True
    other = _cheapest_other(session, listing, now)
    return other is not None and price < other[0]


def evaluate(
    session: Session,
    listing: Listing,
    obs: PriceObservation,
    category: str | None,
    now: datetime,
    history_from: Listing | None = None,
) -> DealEvent | None:
    """Decide whether this observation is a deal, and at which level. `history_from` lets a
    seller-check reading be judged with the history of the listing-page reading that triggered
    it (same store page; the seller was unknown then)."""
    if obs.stock == StockStatus.OUT_OF_STOCK:
        return None
    price = effective_price(obs)
    if not import_offer_wins(session, listing, price, now):
        return None
    earlier = history(session, listing.id, before=obs.observed_at)
    if history_from is not None and history_from.id != listing.id:
        earlier = sorted(
            earlier + history(session, history_from.id, before=obs.observed_at),
            key=lambda o: o.observed_at,
        )
    other = _cheapest_other(session, listing, now)
    h = honesty(obs, earlier, now, cheapest_other=other[0] if other else None)
    prev_low = lowest(earlier)
    atl = (
        prev_low is not None
        and history_days(earlier) >= 3
        and price <= effective_price(prev_low) * (1 - ATL_MIN_DROP)
    )

    level, details = None, {}
    if h.score is not None and h.discount_pct is not None:
        if h.discount_pct >= PRICE_ERROR and h.verdict != "fake":
            level, details = DealLevel.INSTANT, {"kind": "price_error"}
        elif h.discount_pct >= INSTANT_BELOW_REFERENCE and h.score >= INSTANT_MIN_HONESTY:
            level, details = DealLevel.INSTANT, {"kind": "below_reference"}
        elif h.discount_pct >= DIGEST_MIN and h.score >= INSTANT_MIN_HONESTY:
            level, details = DealLevel.DIGEST, {"kind": "below_reference"}
    if other is not None:
        pct_vs_other = round((other[0] - price) * 100 / other[0])
        if pct_vs_other >= INSTANT_BELOW_OTHERS and level != DealLevel.INSTANT:
            level = DealLevel.INSTANT
            details = {
                "kind": "below_others",
                "other_listing_id": other[1].id,
                "other_price": other[0],
                "pct": pct_vs_other,
            }
    if level is None and atl and h.verdict != "fake":
        level, details = DealLevel.DIGEST, {"kind": "all_time_low"}
    if level is None:
        return None

    # Avoid repeating the same deal at the same (or higher) price.
    recent = session.scalar(
        select(DealEvent)
        .where(DealEvent.listing_id == listing.id, DealEvent.created_at > now - REPEAT_EVENT_AFTER)
        .order_by(DealEvent.created_at.desc())
        .limit(1)
    )
    if recent is not None and price >= recent.price_piasters * 0.97:
        return None
    event = DealEvent(
        listing_id=listing.id,
        category=category
        or (
            listing.product.category.value if listing.product and listing.product.category else None
        ),
        level=level,
        price_piasters=price,
        reference_piasters=h.reference,
        discount_pct=details.get("pct", h.discount_pct),
        honesty_score=h.score,
        details=details,
        all_time_low=atl,
        created_at=now,
    )
    session.add(event)
    session.flush()
    return event


def deal_hook(
    session: Session, task: Task, observations: list[PriceObservation], now: datetime
) -> None:
    payload = task.payload or {}
    category = payload.get("deal_category") or payload.get("deal_check")
    if not category or task.status != TaskStatus.DONE:
        return
    origin_id = payload.get("origin_listing_id")
    origin = session.get(Listing, origin_id) if origin_id else None
    for obs in observations:
        listing = session.get(Listing, obs.listing_id)
        if listing.product_id is None:
            if origin is not None and origin.product_id:
                listing.product_id = origin.product_id
                listing.match_status = origin.match_status
            else:
                attach_listing(session, listing, category_hint=category)
        event = evaluate(session, listing, obs, category, now, history_from=origin)
        if event is None:
            continue
        unconfirmed = listing.seller_type == SellerType.THIRD_PARTY or obs.stock != (
            StockStatus.IN_STOCK
        )
        if unconfirmed and task.kind == TaskKind.FETCH_LISTING:
            # Listing pages don't name the seller, and some don't show the stock: read the
            # product page first (only offers confirmed buyable now are sent, 2026-12-12).
            session.delete(event)
            enqueue_page(
                session,
                listing.site_id,
                listing.url,
                now,
                payload={"deal_check": category, "origin_listing_id": listing.id},
                priority=SELLER_CHECK_PRIORITY,
            )
            continue
        if obs.stock != StockStatus.IN_STOCK:
            session.delete(event)  # the product page did not confirm it can be bought now
            continue
        # Every deal is sent as soon as it is found; third-party offers carry «بائع خارجي».
        if event.details.get("kind") == "below_others":
            other = session.get(Listing, event.details["other_listing_id"])
            # Any machine-made link between the two listings needs the admin first (§7.12).
            if MatchStatus.AUTO in (listing.match_status, other.match_status if other else None):
                event.level = DealLevel.HELD
                from lo2ta.hub.matching import ask_match

                unconfirmed = listing if listing.match_status == MatchStatus.AUTO else other
                ask_match(session, unconfirmed, listing.product, None)
                continue
        send_instant(session, event, now)


def score_verdict(score: int) -> str:
    return "real" if score >= 70 else "doubtful" if score >= 40 else "fake"


def _reason(event: DealEvent, lang: str, session: Session) -> str:
    kind = event.details.get("kind")
    ref = fmt_price(event.reference_piasters, lang)
    if kind == "all_time_low":
        return t("reason_all_time_low", lang)
    if kind == "price_error":
        return t("reason_price_error", lang, pct=event.discount_pct, ref=ref)
    if kind == "below_others":
        other = session.get(Listing, event.details.get("other_listing_id"))
        return t(
            "reason_below_others",
            lang,
            pct=event.discount_pct,
            other=store_name(other) if other else "—",
            other_price=fmt_price(event.details.get("other_price"), lang),
        )
    return t("reason_below_reference", lang, pct=event.discount_pct, ref=ref)


def _subscribers(session: Session, category: str | None) -> list[User]:
    users = session.scalars(
        select(User).where(User.active.is_(True), User.shared_alerts_muted.is_(False))
    ).all()
    return [u for u in users if category is None or category in (u.alert_categories or [])]


def deal_message(
    session: Session,
    listing: Listing,
    price: int,
    lang: str,
    header: str,
    reason: str,
    honesty_score: int | None,
) -> tuple[str, list[list[dict]]]:
    """Text and buttons of a deal alert: لقطة and search-watch alerts share this layout."""
    obs = latest_obs(session, listing.id)
    was = obs.was_price_piasters if obs else None
    honesty_txt = (
        t(
            "honesty_line",
            lang,
            score=honesty_score,
            verdict=t(f"verdict_{score_verdict(honesty_score)}", lang),
        )
        if honesty_score is not None
        else t("card_honesty_none", lang)
    )
    title = (listing.product.title if listing.product else "") or listing.title
    brand = listing.product.brand if listing.product else None
    specs = spec_line(title, brand, lang)
    buttons = [[{"text": t("btn_open_store", lang, store=store_name(listing)), "url": listing.url}]]
    if listing.product_id:
        buttons.append(
            [
                {"text": t("btn_details", lang), "data": f"card:{listing.product_id}"},
                {"text": t("btn_watch", lang), "data": f"watch:{listing.product_id}"},
            ]
        )
    text = header + t(
        "alert_body",
        lang,
        title=esc(display_name(title, brand)),
        specs=f"\n{esc(specs)}" if specs else "",
        store=link(listing.url, store_name(listing)) + store_note(listing, lang),
        price=fmt_price(price, lang),
        was=t("card_was", lang, price=fmt_number(was)) if was and was > price else "",
        reason=esc(reason),
        honesty=honesty_txt,
    )
    return text, buttons


def send_instant(session: Session, event: DealEvent, now: datetime) -> int:
    listing = event.listing
    if not should_alert(session, None, listing.id, AlertKind.LO2TA, event.price_piasters):
        return 0  # already alerted at this price
    sent = 0
    for user in _subscribers(session, event.category):
        lang = user.language or "ar"
        category = category_name(event.category, lang) if event.category else "—"
        text, buttons = deal_message(
            session,
            listing,
            event.price_piasters,
            lang,
            t("alert_lo2ta_header", lang, category=category),
            _reason(event, lang, session),
            event.honesty_score,
        )
        enqueue(session, user.telegram_id, text, buttons, html=True, photo_url=listing.image_url)
        sent += 1
    log_alert(session, None, listing.id, AlertKind.LO2TA, event.price_piasters, now)
    event.sent_at = now
    return sent


def release_held(session: Session, listing: Listing, now: datetime) -> None:
    """Admin confirmed a match: send deals that were waiting for it."""
    for event in session.scalars(
        select(DealEvent).where(
            DealEvent.level == DealLevel.HELD,
            DealEvent.created_at > now - timedelta(days=1),
            DealEvent.listing_id.in_(
                select(Listing.id).where(Listing.product_id == listing.product_id)
            ),
        )
    ):
        event.level = DealLevel.INSTANT
        send_instant(session, event, now)
