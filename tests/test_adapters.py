import gzip
from pathlib import Path

import pytest

from lo2ta.adapters.amazon_eg import AmazonEgAdapter
from lo2ta.adapters.base import BlockedError, ParseError, money_to_piasters
from lo2ta.adapters.jumia import JumiaAdapter
from lo2ta.adapters.noon import NoonAdapter
from lo2ta.adapters.registry import adapter_for_url
from lo2ta.core.models import StockStatus

FIX = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return gzip.open(FIX / f"{name}.html.gz", "rt", encoding="utf-8").read()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("EGP 13,200.00", 1_320_000),
        ("EGP\xa024,855", 2_485_500),
        (24855, 2_485_500),
        ("٢٤٬٨٥٥ ج.م", 2_485_500),
        ("free", None),
        (None, None),
    ],
)
def test_money_to_piasters(text, expected):
    assert money_to_piasters(text) == expected


def test_amazon_product_third_party_seller():
    url = "https://www.amazon.eg/-/en/Samsung-Galaxy/dp/B0DZHP3Q8M/ref=sr_1_1?x=1"
    [offer] = AmazonEgAdapter().parse_product(fixture("amazon_product"), url)
    assert offer.url == "https://www.amazon.eg/dp/B0DZHP3Q8M"
    assert offer.title.startswith("Samsung Galaxy A56 5G")
    assert offer.price_piasters == 2_530_000
    assert offer.was_price_piasters == 2_600_000
    assert offer.seller_name.startswith("Yalla Tager")
    assert offer.first_party is False
    assert offer.stock == StockStatus.IN_STOCK
    assert offer.shipping_piasters == 0


def test_amazon_search_listing():
    offers = AmazonEgAdapter().parse_listing(fixture("amazon_search"), "https://www.amazon.eg/s")
    assert len(offers) > 20
    first = next(o for o in offers if o.url.endswith("B0DZHP3Q8M"))
    assert first.price_piasters == 2_530_000
    assert first.was_price_piasters == 2_600_000
    assert "Samsung" in first.title


def test_amazon_captcha_page_is_blocked():
    with pytest.raises(BlockedError):
        AmazonEgAdapter().parse_product(
            "<html>Type the characters ... /errors/validateCaptcha</html>",
            "https://www.amazon.eg/dp/B0DZHP3Q8M",
        )


def test_jumia_product_first_party():
    url = "https://www.jumia.com.eg/galaxy-a16-6.7-128gb4gb-dual-sim-4g-mobile-phone-black-samsung-mpg3850499.html?x=1"
    [offer] = JumiaAdapter().parse_product(fixture("jumia_product"), url)
    assert offer.url == url.split("?")[0]
    assert offer.price_piasters == 1_089_900
    assert offer.was_price_piasters == 1_320_000
    assert offer.seller_name == "Jumia"
    assert offer.first_party is True
    assert offer.stock == StockStatus.IN_STOCK
    assert offer.brand == "Samsung"


def test_jumia_listing():
    offers = JumiaAdapter().parse_listing(fixture("jumia_listing"), "https://www.jumia.com.eg/x/")
    assert len(offers) >= 20
    assert all(o.url.startswith("https://www.jumia.com.eg/") and "?" not in o.url for o in offers)
    assert any(o.was_price_piasters for o in offers)


def test_jumia_page_without_product_data():
    with pytest.raises(ParseError):
        JumiaAdapter().parse_product("<html></html>", "https://www.jumia.com.eg/x.html")


def test_noon_product():
    url = "https://www.noon.com/egypt-en/galaxy-a56-5g-dual-sim-awesome-graphite-8gb-ram-256gb-middle-east-version/N70158930V/p/?o=abc"
    [offer] = NoonAdapter().parse_product(fixture("noon_product"), url)
    assert offer.url == url.split("?")[0]
    assert offer.price_piasters == 2_485_500
    assert offer.was_price_piasters == 2_666_600
    assert offer.seller_name == "Zoony Store"
    assert offer.first_party is False


def test_noon_search_listing():
    offers = NoonAdapter().parse_listing(
        fixture("noon_search"), "https://www.noon.com/egypt-en/search/"
    )
    assert len(offers) >= 30
    first = offers[0]
    assert first.url.endswith("/N70158930V/p/")
    assert first.price_piasters == 2_485_500
    assert first.was_price_piasters == 2_666_600
    assert first.title.startswith("Samsung Galaxy A56")


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://www.amazon.eg/dp/B0DZHP3Q8M", "amazon_eg"),
        ("https://amazon.eg/dp/B0DZHP3Q8M", "amazon_eg"),
        ("https://www.noon.com/egypt-en/x/N1/p/", "noon"),
        ("https://www.jumia.com.eg/x.html", "jumia"),
    ],
)
def test_adapter_for_url(url, name):
    assert adapter_for_url(url).name == name


def test_unknown_store_has_no_tier1_adapter():
    assert adapter_for_url("https://example.com/p/1") is None
