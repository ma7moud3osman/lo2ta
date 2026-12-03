from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from lo2ta.adapters.registry import seed_sites
from lo2ta.core.models import (
    Listing,
    PriceObservation,
    Product,
    Role,
    SellerType,
    Site,
    StockStatus,
    User,
    Watch,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def site(session, domain="jumia.com.eg") -> Site:
    seed_sites(session)
    return session.scalar(select(Site).where(Site.domain == domain))


def user(session, tid=111, role=Role.MEMBER, lang="ar") -> User:
    u = User(telegram_id=tid, role=role, language=lang)
    session.add(u)
    session.flush()
    return u


def product(session, title="Samsung Galaxy A56 5G 256GB 8GB RAM Graphite", **kw) -> Product:
    p = Product(title=title, **kw)
    session.add(p)
    session.flush()
    return p


def listing(
    session,
    s: Site,
    p: Product | None,
    url="https://www.jumia.com.eg/a.html",
    seller_type=SellerType.FIRST_PARTY,
    title=None,
    **kw,
) -> Listing:
    lst = Listing(
        site_id=s.id,
        url=url,
        product_id=p.id if p else None,
        seller_type=seller_type,
        title=title or (p.title if p else ""),
        **kw,
    )
    session.add(lst)
    session.flush()
    return lst


def obs(
    session,
    lst: Listing,
    price_egp: float,
    days_ago: float = 0,
    was_egp=None,
    stock=StockStatus.IN_STOCK,
) -> PriceObservation:
    o = PriceObservation(
        listing_id=lst.id,
        price_piasters=round(price_egp * 100),
        was_price_piasters=round(was_egp * 100) if was_egp else None,
        stock=stock,
        observed_at=NOW - timedelta(days=days_ago),
    )
    session.add(o)
    session.flush()
    return o


def history_series(session, lst: Listing, prices_egp: list[float], start_days_ago: int):
    """One observation per day, oldest first."""
    for i, p in enumerate(prices_egp):
        obs(session, lst, p, days_ago=start_days_ago - i)


def watch(session, u: User, p: Product, target_egp=None) -> Watch:
    w = Watch(
        user_id=u.id,
        product_id=p.id,
        target_price_piasters=round(target_egp * 100) if target_egp else None,
    )
    session.add(w)
    session.flush()
    return w
