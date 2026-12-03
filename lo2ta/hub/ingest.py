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


def ingest_offers(
    session: Session, task: Task, offers: list[Offer], worker_id: int | None, now: datetime
) -> list[PriceObservation]:
    site = session.get(Site, task.site_id)
    trusted = trusted_keys(session, site.id)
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
            shipping_piasters=offer.shipping_piasters,
            coupon_piasters=offer.coupon_piasters,
            worker_id=worker_id,
        )
        session.add(obs)
        observations.append(obs)
    session.flush()
    return observations
