"""Telegram message bodies built from the database (offers table, watchlist, alerts)."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.core.i18n import fmt_number, fmt_price, t
from lo2ta.core.models import (
    Listing,
    MatchStatus,
    Outbox,
    PriceObservation,
    Product,
    SellerType,
    StockStatus,
    User,
)
from lo2ta.core.pricing import effective_price, honesty, lowest

FRESH = timedelta(days=7)


def enqueue(
    session: Session,
    chat_id: int,
    text: str,
    buttons: list[list[dict]] | None = None,
    photo_url: str | None = None,
    html: bool = False,
) -> Outbox:
    msg = Outbox(chat_id=chat_id, text=text[:4000], buttons=buttons, photo_url=photo_url, html=html)
    session.add(msg)
    return msg


def store_name(listing: Listing) -> str:
    return listing.site.name if listing.site else ""


def latest_obs(session: Session, listing_id: int) -> PriceObservation | None:
    return session.scalar(
        select(PriceObservation)
        .where(PriceObservation.listing_id == listing_id)
        .order_by(PriceObservation.observed_at.desc(), PriceObservation.id.desc())
        .limit(1)
    )


def history(
    session: Session, listing_id: int, before: datetime | None = None
) -> list[PriceObservation]:
    q = select(PriceObservation).where(PriceObservation.listing_id == listing_id)
    if before is not None:
        q = q.where(PriceObservation.observed_at < before)
    return list(session.scalars(q.order_by(PriceObservation.observed_at)))


@dataclass
class Row:
    listing: Listing
    obs: PriceObservation

    @property
    def price(self) -> int:
        return effective_price(self.obs)


def is_import_store(listing: Listing) -> bool:
    """Import stores (Ubuy) whose price is only an estimate with shipping and customs: shown
    or sent only when that estimate beats the other stores (owner's decision 2026-12-14)."""
    from lo2ta.adapters.registry import all_adapters

    adapter = all_adapters().get(listing.site.adapter) if listing.site else None
    return bool(getattr(adapter, "price_excludes_import_fees", False))


def product_rows(session: Session, product: Product, now: datetime) -> list[Row]:
    rows = []
    for listing in product.listings:
        if not listing.active or listing.match_status == MatchStatus.UNCERTAIN:
            continue
        obs = latest_obs(session, listing.id)
        if obs is None or now - obs.observed_at > FRESH:
            continue
        rows.append(Row(listing, obs))
    # One row per store page: a search-page reading (no seller) and a product-page reading
    # (named seller) of the same page are the same offer — keep the newest, prefer named sellers.
    by_page: dict[tuple[int, str], Row] = {}
    for row in rows:
        key = (row.listing.site_id, row.listing.url)
        cur = by_page.get(key)
        newer = cur is None or row.obs.observed_at > cur.obs.observed_at + timedelta(hours=1)
        same_age = cur is not None and abs(row.obs.observed_at - cur.obs.observed_at) <= timedelta(
            hours=1
        )
        if newer or (same_age and row.listing.seller_key and not cur.listing.seller_key):
            by_page[key] = row
    rows = list(by_page.values())
    in_stock = [r for r in rows if r.obs.stock != StockStatus.OUT_OF_STOCK]
    local = [r.price for r in in_stock if not is_import_store(r.listing)]
    in_stock = [
        r for r in in_stock if not is_import_store(r.listing) or (local and r.price < min(local))
    ]
    out = [
        r
        for r in rows
        if r.obs.stock == StockStatus.OUT_OF_STOCK and not is_import_store(r.listing)
    ]
    return sorted(in_stock, key=lambda r: r.price) + sorted(out, key=lambda r: r.price)


def product_title(product: Product) -> str:
    if product.title:
        return product.title
    return next((lst.title for lst in product.listings if lst.title), "")


def lowest_ever(session: Session, product: Product) -> tuple[PriceObservation, Listing] | None:
    best = None
    for listing in product.listings:
        if listing.match_status == MatchStatus.UNCERTAIN:
            continue
        obs = lowest(history(session, listing.id))
        if obs and (best is None or effective_price(obs) < effective_price(best[0])):
            best = (obs, listing)
    return best


CARD_ROWS = 4


def best_image(product: Product, rows: list[Row] | None = None) -> str | None:
    for row in rows or []:
        if row.listing.image_url:
            return row.listing.image_url
    return next((lst.image_url for lst in product.listings if lst.image_url), None)


def store_note(listing: Listing, lang: str) -> str:
    """Notes after the store name: a third-party seller (only when the seller is known; search
    pages don't say), and for stores abroad what the price includes: Amazon.com shipping and
    customs; Ubuy neither (or their estimate); AliExpress shipping but not taxes (or their
    estimate)."""
    from lo2ta.adapters.registry import all_adapters

    note = ""
    if listing.seller_type == SellerType.THIRD_PARTY and listing.seller_key:
        note += t("third_party", lang)
    adapter = all_adapters().get(listing.site.adapter) if listing.site else None
    if getattr(adapter, "price_includes_import_fees", False):
        note += t("includes_import_fees", lang)
    excludes = getattr(adapter, "price_excludes_import_fees", False)
    excludes_taxes = getattr(adapter, "price_excludes_taxes", False)
    if excludes or excludes_taxes:
        from sqlalchemy.orm import object_session

        from lo2ta.hub.ingest import import_fee_pct

        session = object_session(listing)
        estimated = session is not None and import_fee_pct(session, listing.site) is not None
        if estimated:
            note += t("includes_estimated_import_fees", lang)
        else:
            note += t("excludes_import_fees" if excludes else "excludes_taxes", lang)
    return note


def product_card(session: Session, product: Product, lang: str, now: datetime, watch=None):
    """The product card: image, short name, specs, linked store prices, history, actions."""
    from lo2ta.bot.logic import Reply
    from lo2ta.hub.display import display_name, esc, fmt_date, link, spec_block

    title = product_title(product)
    rows = product_rows(session, product, now)
    lines = [f"<b>{esc(display_name(title, product.brand))}</b>"]
    specs = spec_block(title, product.brand, lang)
    if specs:
        lines += ["", f"<b>{t('card_specs', lang)}</b>", *specs]
    lines += ["", f"<b>{t('card_prices', lang)}</b>"]
    # One line per store (its cheapest offer); the rest are counted, not listed.
    per_store: list = []
    seen: set[str] = set()
    for row in rows:
        name = store_name(row.listing)
        if name not in seen:
            seen.add(name)
            per_store.append(row)
    shown = per_store[:CARD_ROWS]
    for i, row in enumerate(shown, 1):
        was = row.obs.was_price_piasters
        lines.append(
            t(
                "card_price_line",
                lang,
                rank=i,
                store=link(row.listing.url, store_name(row.listing)),
                seller_note=store_note(row.listing, lang),
                price=fmt_price(row.price, lang),
                was=t("card_was", lang, price=fmt_number(was)) if was and was > row.price else "",
                stock=t("out_of_stock", lang) if row.obs.stock == StockStatus.OUT_OF_STOCK else "",
            )
        )
    if len(rows) > len(shown):
        lines.append(t("card_more_stores", lang, n=len(rows) - len(shown)))
    if not rows:
        lines.append(t("no_price_yet", lang))
    lines.append("")
    low = lowest_ever(session, product)
    if low:
        obs, listing = low
        lines.append(
            t(
                "card_lowest",
                lang,
                price=fmt_price(effective_price(obs), lang),
                store=esc(store_name(listing)),
                date=fmt_date(obs.observed_at, lang),
            )
        )
    if rows:
        best = rows[0]
        others = [r.price for r in rows[1:] if r.obs.stock != StockStatus.OUT_OF_STOCK]
        h = honesty(
            best.obs,
            history(session, best.listing.id, before=best.obs.observed_at),
            now,
            cheapest_other=min(others) if others else None,
        )
        lines.append(
            t("card_honesty_none", lang)
            if h.score is None
            else t("card_honesty", lang, score=h.score, verdict=t(f"verdict_{h.verdict}", lang))
        )
    buttons: list[list[dict]] = []
    if rows:
        buttons.append(
            [
                {
                    "text": t("btn_open_best", lang, store=store_name(rows[0].listing)),
                    "url": rows[0].listing.url,
                }
            ]
        )
    if watch is not None:
        buttons.append(
            [
                {"text": t("btn_set_target", lang), "data": f"target:{watch.id}"},
                {"text": t("btn_unwatch", lang), "data": f"unwatch:{watch.id}"},
            ]
        )
    else:
        buttons.append([{"text": t("btn_watch", lang), "data": f"watch:{product.id}"}])
    buttons.append([{"text": t("btn_history", lang), "data": f"hist:{product.id}"}])
    return Reply("\n".join(lines), buttons, best_image(product, rows), html=True)


def render_product_card(
    session: Session, product: Product, lang: str, now: datetime
) -> tuple[str, list[list[dict]]]:
    card = product_card(session, product, lang, now)
    return card.text, card.buttons


def user_watch(session: Session, user: User | None, product_id: int):
    from lo2ta.core.models import Watch

    if user is None:
        return None
    return session.scalar(
        select(Watch).where(
            Watch.user_id == user.id, Watch.product_id == product_id, Watch.active.is_(True)
        )
    )


def enqueue_reply(session: Session, chat_id: int, reply) -> Outbox:
    return enqueue(session, chat_id, reply.text, reply.buttons, reply.photo_url, reply.html)


def user_lang(user: User | None) -> str:
    return (user.language if user else None) or "ar"
