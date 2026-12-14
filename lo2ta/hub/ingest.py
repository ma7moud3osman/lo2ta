"""Turn worker offers into listings + price observations (spec §7.11)."""

from datetime import datetime
from urllib.parse import urljoin, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.core.models import Listing, PriceObservation, SellerType, Site, Task, TrustedSeller
from lo2ta.core.schemas import Offer


def seller_key(name: str) -> str:
    return " ".join(name.lower().split())


def resolve_seller_type(
    offer: Offer, key: str, trusted: set[str], marketplace: bool = False
) -> SellerType:
    if offer.first_party:
        return SellerType.FIRST_PARTY
    if key and key in trusted:
        return SellerType.TRUSTED
    if offer.first_party is False:
        return SellerType.THIRD_PARTY
    # Unknown seller: on a single-seller shop it is the store itself; on a marketplace we
    # cannot tell, so assume third party (never a false "official" deal, spec anti-goal 2).
    return SellerType.FIRST_PARTY if not key and not marketplace else SellerType.THIRD_PARTY


def _is_marketplace(site: Site) -> bool:
    from lo2ta.adapters.registry import get_adapter

    try:
        return get_adapter(site.adapter).marketplace
    except KeyError:
        return False


def get_or_create_listing(
    session: Session, site: Site, url: str, offer: Offer, trusted: set[str], now: datetime
) -> Listing:
    key = seller_key(offer.seller_name)
    listing = session.scalar(
        select(Listing).where(
            Listing.site_id == site.id, Listing.url == url, Listing.seller_key == key
        )
    )
    if listing is None:
        listing = Listing(site_id=site.id, url=url, seller_key=key, first_seen_at=now)
        session.add(listing)
    listing.seller_name = offer.seller_name
    listing.seller_type = resolve_seller_type(offer, key, trusted, _is_marketplace(site))
    if offer.title:
        listing.title = offer.title[:500]
    if offer.image_url:
        listing.image_url = offer.image_url[:1000]
    listing.last_seen_at = now
    listing.active = True
    return listing


def trusted_keys(session: Session, site_id: int) -> set[str]:
    return set(
        session.scalars(select(TrustedSeller.seller_key).where(TrustedSeller.site_id == site_id))
    )


def safe_url(url: str | None, base: str) -> str | None:
    """Absolute http(s) URL resolved against the page it came from; anything else is dropped
    (a javascript: link from an unknown store must never reach the dashboard or Telegram)."""
    if not url:
        return base
    absolute = urljoin(base, url.strip())
    return absolute if urlsplit(absolute).scheme in ("http", "https") else None


def import_fee_pct(session: Session, site: Site) -> float | None:
    """Estimated import charges, as % of the shown price, for stores whose prices exclude them
    (Ubuy: shipping + customs; AliExpress: taxes, shipping shown apart). Measured from one real
    checkout and set by the owner; until then the adapter's default estimate (Ubuy 50%), or
    None."""
    from lo2ta.adapters.registry import all_adapters
    from lo2ta.hub.settings_store import get_setting

    adapter = all_adapters().get(site.adapter)
    if not (
        getattr(adapter, "price_excludes_import_fees", False)
        or getattr(adapter, "price_excludes_taxes", False)
    ):
        return None
    pct = get_setting(session, f"import_fee_pct:{site.adapter}")
    if pct:
        return float(pct)
    return getattr(adapter, "default_import_fee_pct", None)


def ingest_offers(
    session: Session, task: Task, offers: list[Offer], worker_id: int | None, now: datetime
) -> list[PriceObservation]:
    site = session.get(Site, task.site_id)
    trusted = trusted_keys(session, site.id)
    fee_pct = import_fee_pct(session, site)
    product_id = (task.payload or {}).get("product_id")
    observations: list[PriceObservation] = []
    for offer in offers:
        url = safe_url(offer.url, task.url)
        if url is None:
            continue
        if offer.image_url and safe_url(offer.image_url, task.url) is None:
            offer = offer.model_copy(update={"image_url": None})
        listing = get_or_create_listing(session, site, url, offer, trusted, now)
        if listing.product_id is None and product_id:
            listing.product_id = product_id
        session.flush()
        obs = PriceObservation(
            listing_id=listing.id,
            observed_at=now,
            price_piasters=offer.price_piasters,
            was_price_piasters=offer.was_price_piasters,
            stock=offer.stock,
            # Import stores: the estimated import charges count as shipping, so every
            # comparison, limit and alert uses the estimated final price.
            shipping_piasters=offer.shipping_piasters
            if fee_pct is None
            else (offer.shipping_piasters or 0) + round(offer.price_piasters * fee_pct / 100),
            coupon_piasters=offer.coupon_piasters,
            worker_id=worker_id,
        )
        session.add(obs)
        observations.append(obs)
    session.flush()
    return observations
