import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from lo2ta.core.models import (
    ALL_CATEGORIES,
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


def _site(session) -> Site:
    site = Site(domain="amazon.eg", name="Amazon Egypt", adapter="amazon_eg")
    session.add(site)
    session.flush()
    return site


def test_user_defaults_and_large_telegram_id(session):
    user = User(telegram_id=7_123_456_789)  # Telegram ids exceed 32 bits
    session.add(user)
    session.commit()
    loaded = session.scalars(select(User)).one()
    assert loaded.telegram_id == 7_123_456_789
    assert loaded.role is Role.MEMBER
    assert loaded.language == "ar"
    assert loaded.alert_categories == ALL_CATEGORIES
    assert loaded.shared_alerts_muted is False


def test_listing_is_page_plus_seller(session):
    site = _site(session)
    url = "https://www.amazon.eg/dp/B0TEST"
    session.add_all(
        [
            Listing(
                site_id=site.id, url=url, seller_key="amazon", seller_type=SellerType.FIRST_PARTY
            ),
            Listing(
                site_id=site.id, url=url, seller_key="shop-x", seller_type=SellerType.THIRD_PARTY
            ),
        ]
    )
    session.commit()  # same page, different sellers: allowed

    session.add(Listing(site_id=site.id, url=url, seller_key="amazon"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_price_observation_stores_piasters_and_history(session):
    site = _site(session)
    product = Product(title="Samsung Galaxy A55 256GB")
    listing = Listing(site_id=site.id, url="https://www.amazon.eg/dp/B0TEST", product=product)
    session.add(listing)
    session.flush()
    session.add_all(
        [
            PriceObservation(
                listing_id=listing.id, price_piasters=1_899_900, was_price_piasters=2_299_900
            ),
            PriceObservation(
                listing_id=listing.id, price_piasters=1_849_900, stock=StockStatus.IN_STOCK
            ),
        ]
    )
    session.commit()
    prices = sorted(o.price_piasters for o in listing.observations)
    assert prices == [1_849_900, 1_899_900]
    assert listing.observations[0].stock in set(StockStatus)


def test_foreign_keys_enforced(session):
    session.add(PriceObservation(listing_id=999, price_piasters=100))
    with pytest.raises(IntegrityError):
        session.commit()


def test_one_watch_per_user_and_product(session):
    user = User(telegram_id=1)
    product = Product(title="X")
    session.add_all([user, product])
    session.flush()
    session.add(Watch(user_id=user.id, product_id=product.id, target_price_piasters=1_500_000))
    session.commit()
    session.add(Watch(user_id=user.id, product_id=product.id))
    with pytest.raises(IntegrityError):
        session.commit()
