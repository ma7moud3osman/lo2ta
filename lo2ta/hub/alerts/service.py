"""Alerts raised when new prices arrive (spec §7.5–7.6).

Runs as an ingest hook inside the hub API request, writing messages to the outbox; the bot
sends them. De-duplication: one alert per listing per price level, again only on a further
meaningful drop, or after the price went back above the target.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.core.i18n import fmt_price, t
from lo2ta.core.models import (
    AlertKind,
    AlertLog,
    Listing,
    MatchStatus,
    PriceObservation,
    Product,
    StockStatus,
    Task,
    TaskStatus,
    User,
    Watch,
)
from lo2ta.core.pricing import effective_price, history_days, lowest
from lo2ta.hub.cards import (
    enqueue,
    enqueue_reply,
    history,
    product_card,
    store_name,
    store_note,
    user_watch,
)
from lo2ta.hub.display import display_name, esc, link, spec_line

MEANINGFUL_DROP = 0.03  # re-alert only when ≥3% below the last alerted price
ATL_MIN_DAYS = 3  # lowest-ever needs at least this many days of history
ATL_MIN_DROP = 0.01


def _last_alert(session: Session, user_id: int | None, listing_id: int, kind: AlertKind):
    return session.scalar(
        select(AlertLog)
        .where(
            AlertLog.user_id.is_(user_id) if user_id is None else AlertLog.user_id == user_id,
            AlertLog.listing_id == listing_id,
            AlertLog.kind == kind,
        )
        .order_by(AlertLog.sent_at.desc())
        .limit(1)
    )


def _rose_above_since(session: Session, listing_id: int, since: datetime, level: int) -> bool:
    for obs in session.scalars(
        select(PriceObservation).where(
            PriceObservation.listing_id == listing_id, PriceObservation.observed_at > since
        )
    ):
        if effective_price(obs) > level:
            return True
    return False


def should_alert(
    session: Session,
    user_id: int | None,
    listing_id: int,
    kind: AlertKind,
    price: int,
    reset_level: int | None = None,
) -> bool:
    last = _last_alert(session, user_id, listing_id, kind)
    if last is None:
        return True
    if price <= last.price_piasters * (1 - MEANINGFUL_DROP):
        return True
    return reset_level is not None and _rose_above_since(
        session, listing_id, last.sent_at, reset_level
    )


def log_alert(session, user_id, listing_id, kind, price, now) -> None:
    session.add(
        AlertLog(
            user_id=user_id, listing_id=listing_id, kind=kind, price_piasters=price, sent_at=now
        )
    )


def watch_alerts(
    session: Session, task: Task, observations: list[PriceObservation], now: datetime
) -> None:
    for obs in observations:
        # Only offers confirmed buyable now (owner's decision 2026-12-12): no out-of-stock,
        # pre-order or "coming soon", and no unknown stock from a search page (the watched
        # product's own page is re-read every ~2 h and confirms it).
        if obs.stock != StockStatus.IN_STOCK:
            continue
        listing = session.get(Listing, obs.listing_id)
        if listing.product_id is None or listing.match_status == MatchStatus.UNCERTAIN:
            continue
        watches = session.scalars(
            select(Watch)
            .join(User)
            .where(
                Watch.product_id == listing.product_id,
                Watch.active.is_(True),
                User.active.is_(True),
            )
        ).all()
        if not watches:
            continue
        product = session.get(Product, listing.product_id)
        price = effective_price(obs)
        from lo2ta.hub.deals import import_offer_wins

        if not import_offer_wins(session, listing, price, now):
            continue
        earlier = history(session, listing.id, before=obs.observed_at)
        prev_low = lowest(earlier)
        is_atl = (
            prev_low is not None
            and history_days(earlier) >= ATL_MIN_DAYS
            and price <= effective_price(prev_low) * (1 - ATL_MIN_DROP)
        )
        for watch in watches:
            user = watch.user
            lang = user.language or "ar"
            title = product.title or listing.title
            specs = spec_line(title, product.brand, lang)
            common = dict(
                title=esc(display_name(title, product.brand)),
                specs=f"\n{esc(specs)}" if specs else "",
                store=link(listing.url, store_name(listing)),
                seller_note=store_note(listing, lang),
                price=fmt_price(price, lang),
            )
            open_label = t("btn_open_store", lang, store=store_name(listing))
            buttons = [
                [{"text": open_label, "url": listing.url}],
                [{"text": t("btn_details", lang), "data": f"card:{product.id}"}],
            ]
            target = watch.target_price_piasters
            if (
                target
                and price <= target
                and should_alert(
                    session,
                    user.id,
                    listing.id,
                    AlertKind.TARGET_REACHED,
                    price,
                    reset_level=target,
                )
            ):
                enqueue(
                    session,
                    user.telegram_id,
                    t("alert_target", lang, target=fmt_price(target, lang), **common),
                    buttons,
                    photo_url=listing.image_url,
                    html=True,
                )
                log_alert(session, user.id, listing.id, AlertKind.TARGET_REACHED, price, now)
            elif is_atl and should_alert(
                session, user.id, listing.id, AlertKind.ALL_TIME_LOW, price
            ):
                enqueue(
                    session,
                    user.telegram_id,
                    t(
                        "alert_all_time_low",
                        lang,
                        prev=fmt_price(effective_price(prev_low), lang),
                        **common,
                    ),
                    buttons,
                    photo_url=listing.image_url,
                    html=True,
                )
                log_alert(session, user.id, listing.id, AlertKind.ALL_TIME_LOW, price, now)


def task_replies(
    session: Session, task: Task, observations: list[PriceObservation], now: datetime
) -> None:
    """Answer every user who asked for this product link once its prices arrive (or fail)."""
    payload = dict(task.payload or {})
    chats = list(dict.fromkeys(payload.get("reply_chats") or []))
    if not chats or payload.get("replied"):
        return
    product = session.get(Product, payload["product_id"]) if payload.get("product_id") else None
    if task.status == TaskStatus.DONE and product is None and observations:
        # First fetch of a new link: match it to an existing product or create one.
        from lo2ta.hub.matching import attach_listing

        for obs in observations:
            listing = session.get(Listing, obs.listing_id)
            product = attach_listing(
                session,
                listing,
                ask_chat=chats[0],
                prefer_product_id=product.id if product else None,
            )
        payload["product_id"] = product.id
    if task.status == TaskStatus.DONE:
        if product is not None:
            session.refresh(product)
        for chat_id in chats:
            user = session.scalar(select(User).where(User.telegram_id == chat_id))
            lang = (user.language if user else None) or "ar"
            if product is not None:
                watch = user_watch(session, user, product.id)
                enqueue_reply(session, chat_id, product_card(session, product, lang, now, watch))
            else:
                enqueue(session, chat_id, t("fetch_failed", lang))
        payload["replied"] = True
        if product is not None:
            from lo2ta.hub.search import link_followup

            link_followup(session, product, chats[0], now)
    else:
        notified = set(payload.get("failed_notice_chats") or [])
        for chat_id in chats:
            if chat_id in notified:
                continue
            user = session.scalar(select(User).where(User.telegram_id == chat_id))
            enqueue(session, chat_id, t("fetch_failed", (user.language if user else None) or "ar"))
            notified.add(chat_id)
        payload["failed_notice_chats"] = sorted(notified)
    task.payload = payload
