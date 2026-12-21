"""Search on stores by platform (Shopify, WooCommerce, OpenCart), on saved real answers."""

import gzip
from pathlib import Path

import pytest

from lo2ta.adapters.base import BlockedError
from lo2ta.adapters.platforms import OpenCartStore, ShopifyStore, WooStore, _last_amount
from lo2ta.adapters.registry import all_adapters
from lo2ta.core.models import StockStatus

FIX = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return gzip.open(FIX / f"{name}.html.gz", "rt", encoding="utf-8").read()


def store(cls, domain: str):
    return type("S", (cls,), {"name": "s", "domains": (domain,), "base_url": f"https://{domain}"})()


def test_shopify_search():
    offers = store(ShopifyStore, "www.compumarts.com").parse_listing(fixture("shopify_search"), "")
    assert len(offers) == 8
    first = offers[0]
    assert first.title.startswith("Crucial E100")
    assert first.price_piasters == 400_000
    assert first.url == (
        "https://www.compumarts.com/products/crucial-e100-ssd-m-2-nvme-pcie-gen4-internal-ssd-"
        "up-to-4-700mb-s-laptop-desktop-compatible"
    )  # search tracking parameters dropped
    assert first.stock == StockStatus.OUT_OF_STOCK  # tagged OUT-OF-STOCK although "available"
    sale = next(o for o in offers if o.title.startswith("SSD M.2 LEXAR"))
    assert (sale.price_piasters, sale.was_price_piasters) == (440_000, 1_100_000)
    # A token 1 EGP price on an item not for sale is skipped.
    assert all(o.price_piasters >= 1_000 for o in offers)


def test_woocommerce_search():
    offers = store(WooStore, "alfrensia.com").parse_listing(fixture("woo_search"), "")
    assert len(offers) == 29
    first = offers[0]
    assert first.title == "Samsung 990 1TB M.2 2280 PCIe 4.0 NVMe Black Ssd"
    assert first.price_piasters == 1_149_900
    assert first.stock == StockStatus.IN_STOCK
    assert first.url.startswith("https://alfrensia.com/en/product/samsung-990-1tb")


def test_opencart_search_reads_only_the_result_grid():
    offers = store(OpenCartStore, "maximumhardware.store").parse_listing(
        fixture("opencart_search"), ""
    )
    assert len(offers) == 18  # best-seller modules on the same page are left out
    first = offers[0]
    assert first.title.startswith("Lexar NM790 GEN 4.0 NVMe 4TB")
    assert first.price_piasters == 3_000_000
    assert first.url == (
        "https://maximumhardware.store/lexar-nm790-gen-4-0-nvme-4tb-with-heatsink-r-7400-w-6500"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Save -20% 3,399EGP", 339_900), ("from 6,999.00 EGP", 699_900), ("49,999 L.E", 4_999_900)],
)
def test_price_box_takes_the_amount_not_the_percentage(text, expected):
    assert _last_amount(text) == expected


def test_html_instead_of_json_is_a_bot_wall():
    with pytest.raises(BlockedError):
        store(ShopifyStore, "x.com").parse_listing("<html>Attention Required! | Cloudflare", "")


def test_every_platform_store_can_search():
    stores = [
        a for a in all_adapters().values() if isinstance(a, OpenCartStore | ShopifyStore | WooStore)
    ]
    assert stores
    for adapter in stores:
        assert adapter.search_url("nvme 1tb")


# Ubuy draws results with scripts; this is the browser-rendered card markup (2026-12-12).
UBUY_CARD = """<div class="product-card mb-0"><a class="product-img"
 href="https://www.ubuy.com.eg/en/product/UHQUSQFTQ-graugear-usb4?ref=x"><figure>
 <img data-src="https://m.media-amazon.com/images/I/1.jpg"></figure></a>
 <div class="product-detail"><a class="goos-tag-product brand" href="/en/brand/g">GRAUGEAR</a>
 <h2 class="product-title">GRAUGEAR USB4 40Gbps M.2 NVMe SSD Enclosure</h2>
 <p class="product-price m-0 mt-2"> EGP 3506 <del class="product-old-price"> 4987 </del><br></p>
 </div></div>"""


def test_ubuy_search_card_and_import_fees_flag():
    from lo2ta.adapters.ubuy import UbuyAdapter

    adapter = UbuyAdapter()
    [offer] = adapter.parse_listing(f"<html><body>{UBUY_CARD}</body></html>", "")
    assert offer.title == "GRAUGEAR USB4 40Gbps M.2 NVMe SSD Enclosure"
    assert (offer.price_piasters, offer.was_price_piasters) == (350_600, 498_700)
    assert offer.url == "https://www.ubuy.com.eg/en/product/UHQUSQFTQ-graugear-usb4"
    assert offer.brand == "GRAUGEAR"
    assert adapter.needs_browser and adapter.price_excludes_import_fees


def test_ubuy_estimated_import_fees(session):
    """Ubuy prices exclude shipping and customs: an estimated 50% is added until the owner sets
    the ratio from a real checkout (2026-12-14); the estimate is stored as shipping, so the
    effective (final) price is used for every comparison."""
    from lo2ta.core.models import Task
    from lo2ta.core.pricing import effective_price
    from lo2ta.core.schemas import Offer
    from lo2ta.hub.cards import store_note
    from lo2ta.hub.ingest import ingest_offers
    from lo2ta.hub.settings_store import set_setting
    from tests import factories as f

    ubuy, local = f.site(session, "ubuy.com.eg"), f.site(session, "2b.com.eg")
    url = "https://www.ubuy.com.eg/en/product/X1-enclosure"
    task = Task(site_id=ubuy.id, url=url, not_before=f.NOW)
    session.add(task)
    session.flush()
    offer = Offer(url=url, title="UGREEN 40Gbps M.2 NVMe Enclosure", price_piasters=500_000)

    [before] = ingest_offers(session, task, [offer], None, f.NOW)
    assert before.shipping_piasters == 250_000
    assert effective_price(before) == 750_000
    assert store_note(before.listing, "ar") == " · شامل الشحن والجمارك التقديرية"

    set_setting(session, "import_fee_pct:ubuy_eg", 40)
    [after] = ingest_offers(session, task, [offer], None, f.NOW)
    assert after.shipping_piasters == 200_000
    assert effective_price(after) == 700_000
    assert store_note(after.listing, "ar") == " · شامل الشحن والجمارك التقديرية"

    other = f.listing(session, local, None, url="https://2b.com.eg/en/x")
    assert store_note(other, "ar") == ""


@pytest.mark.parametrize(
    ("adapter", "fixture_name", "count", "title", "price", "was", "stock", "url"),
    [
        (
            "sigma",
            "sigma_search",
            9,
            "WD Blue SN5000 NVMe™ SSD 1TB",
            760_000,
            None,
            StockStatus.IN_STOCK,
            "https://sigma-computer.com/en/item?id=wd-blue-sn5000-nvme-ssd-1tb-m2-2280-pcie-gen4-x4-"
            "5150mbs-read-4900mbs-write-600-tbw-3-year-warranty-fblnyqkoyzqb",
        ),
        (
            "elnour",
            "elnour_search",
            24,
            "HP VICTUS 15-FA2352TX",
            6_899_900,
            7_099_900,
            StockStatus.IN_STOCK,
            None,
        ),
        (
            "east_asia",
            "magento_search",
            24,
            "SKY TECH M.2 SSD CASE",
            48_000,
            66_000,
            StockStatus.UNKNOWN,
            "https://www.eastasiaeg.com/en/sky-tech-m-2-ssd-case.html",
        ),
        (
            "abc_shop",
            "odoo_search",
            13,
            "ASUS Zenbook 14 OLED UX3405CA",
            6_550_000,
            None,
            StockStatus.OUT_OF_STOCK,
            None,
        ),
        (
            "compuscience",
            "prestashop_search",
            28,
            "ASUS ZenBook 14 UX3480AA",
            7_984_900,
            None,
            StockStatus.UNKNOWN,
            None,
        ),
    ],
)
def test_store_search_pages(adapter, fixture_name, count, title, price, was, stock, url):
    offers = all_adapters()[adapter].parse_listing(fixture(fixture_name), "")
    assert len(offers) == count
    first = offers[0]
    assert first.title.startswith(title)
    assert (first.price_piasters, first.was_price_piasters, first.stock) == (price, was, stock)
    if url:
        assert first.url == url


def test_sigma_keeps_the_product_id_in_links():
    sigma = all_adapters()["sigma"]
    assert sigma.canonical_url("https://www.sigma-computer.com/en/item?id=abc&utm=x") == (
        "https://sigma-computer.com/en/item?id=abc"
    )


def test_btech_search_reads_the_streamed_react_data():
    offers = all_adapters()["btech"].parse_listing(fixture("btech_search"), "")
    assert len(offers) == 20
    first = offers[0]
    assert first.title == "Sandisk Creator Phone External SSD ,1 TB ,Blue"
    assert (first.price_piasters, first.stock) == (1_023_000, StockStatus.IN_STOCK)
    assert first.url == "https://btech.com/en/p/95867fa3-a740-4c56-94d5-843025ca8932"
    assert first.image_url.startswith("https://media.btech.com/catalogs/")


def test_link_card_store_reads_cards_without_stable_markup():
    offers = all_adapters()["build_tech"].parse_listing(fixture("nextjs_cards_search"), "")
    assert len(offers) == 27
    first = offers[0]
    assert first.title == "SSD GIGABYTE 256G"
    assert first.price_piasters == 70_000  # "700,00 EGP": decimal comma
    assert first.stock == StockStatus.OUT_OF_STOCK
    assert first.url == "https://buildtechnology.net/product/ssd-gigabyte-256g"
    sale = next(o for o in offers if o.title.startswith("WD Blue SN580"))
    assert (sale.price_piasters, sale.was_price_piasters) == (174_900, 200_000)  # "1.749,00"


RAYA_CARD = """<article class="ProductCardPlpGrid bg-white"><div class="ProductCardPlpGrid__Image">
 <a href="/en/wd-blue-sn5000-nvme-ssd-2-tb-wds200t4b0e-25?from=search"><img alt="WD"
 src="https://prod-fastly.rayashop.com/media/x.jpg"></a></div><a class="w-full" href="/en/wd-25">
 <p class="ProductCardPlpGrid__Name">Western Digital Blue SN5000 NVMe SSD, 2 TB</p></a>
 <div class="ProductCardPlpGrid__Price"><div><span class="currency text-primary-500">13,499
 <span>EGP</span></span><span class="currency line-through">16,874 <span>EGP</span></span></div>
 <span class="bg-red-50">- <span class="currency">3,375 <span>EGP</span></span></span></div>
 <div>Takseety 874 EGP/ 36 mo</div></article>"""


def test_raya_card_ignores_discount_and_instalment_amounts():
    raya = all_adapters()["raya"]
    [offer] = raya.parse_listing(f"<html><body>{RAYA_CARD}</body></html>", "")
    assert offer.title == "Western Digital Blue SN5000 NVMe SSD, 2 TB"
    assert (offer.price_piasters, offer.was_price_piasters) == (1_349_900, 1_687_400)
    assert offer.url == "https://www.rayashop.com/en/wd-blue-sn5000-nvme-ssd-2-tb-wds200t4b0e-25"
    assert raya.needs_browser and raya.marketplace


def test_search_url_encodes_spaces_for_path_and_query():
    adapters = all_adapters()
    assert adapters["puzzle_tech"].search_url("wd blue") == (
        "https://puzzle-technology.com/search/wd%20blue"
    )
    assert adapters["raya"].search_url("wd blue") == (
        "https://www.rayashop.com/en/search/wd%20blue?search=wd+blue"
    )
    assert (
        adapters["amazon_eg"].search_url("wd blue").startswith("https://www.amazon.eg/s?k=wd+blue")
    )


def test_phrase_only_store_gets_the_model_words():
    elnour = all_adapters()["elnour"]
    assert elnour.search_url("lexar nm790 1tb") == "https://elnour-tech.com/en/search?q=nm790"
    assert elnour.search_url("nvme ssd") == "https://elnour-tech.com/en/search?q=nvme+ssd"


@pytest.mark.parametrize(
    "text",
    ["Out of Stock", "Comming Soon", "Pre-Order", "Notify me when available", "أخبرني عند توفره"],
)
def test_cards_that_cannot_be_bought_now(text):
    from lo2ta.adapters.platforms import not_available

    assert not_available(f"Lexar NM790 1TB 8,499 EGP {text}")


def test_in_stock_card_is_available_and_preorder_schema_is_not():
    from lo2ta.adapters.jsonld import stock_from_availability
    from lo2ta.adapters.platforms import not_available

    assert not not_available("Lexar NM790 1TB 8,499 EGP Add to cart")
    assert stock_from_availability("https://schema.org/PreOrder") == StockStatus.OUT_OF_STOCK
    assert stock_from_availability("https://schema.org/BackOrder") == StockStatus.OUT_OF_STOCK
    assert stock_from_availability("https://schema.org/InStock") == StockStatus.IN_STOCK


def test_amazon_com_landed_price_to_egypt():
    """Amazon.com from Egypt: price in EGP plus the 'Shipping & Import Charges to Egypt' line,
    stored as shipping, so the landed total (EGP 3,186.20) is what gets compared."""
    from lo2ta.adapters.abroad import AmazonComAdapter
    from lo2ta.adapters.registry import adapter_for_url

    url = "https://www.amazon.com/ANYOYO-Enclosure/dp/B0G46KSR4B?th=1"
    adapter = adapter_for_url(url)
    assert isinstance(adapter, AmazonComAdapter)
    [offer] = adapter.parse_product(fixture("amazon_com_product"), url)
    assert offer.url == "https://www.amazon.com/dp/B0G46KSR4B"
    assert offer.price_piasters == 157_490
    assert offer.shipping_piasters == 161_130
    assert offer.price_piasters + offer.shipping_piasters == 318_620
    assert offer.stock == StockStatus.IN_STOCK
    assert "40Gbps" in offer.title


def test_amazon_com_refuses_page_not_localised_to_egypt():
    from lo2ta.adapters.abroad import AmazonComAdapter
    from lo2ta.adapters.base import ParseError

    html = fixture("amazon_com_product").replace("Import Charges to Egypt", "Import Charges")
    with pytest.raises(ParseError):
        AmazonComAdapter().parse_product(html, "https://www.amazon.com/dp/B0G46KSR4B")
    shut = fixture("amazon_com_product").replace(
        "<body", "<body><div>This item cannot be shipped to your selected delivery location</div"
    )
    assert AmazonComAdapter().parse_product(shut, "https://www.amazon.com/dp/B0G46KSR4B") == []


def test_amazon_com_unavailable_item_has_no_offer_instead_of_failing():
    from lo2ta.adapters.abroad import AmazonComAdapter

    html = fixture("amazon_com_unavailable")  # Deliver to Egypt, "Currently unavailable"
    assert AmazonComAdapter().parse_product(html, "https://www.amazon.com/dp/B0G46KSR4B") == []


def test_aliexpress_product():
    from lo2ta.adapters.abroad import AliExpressAdapter
    from lo2ta.adapters.registry import adapter_for_url

    url = "https://www.aliexpress.com/item/1005006447117044.html?spm=a2g0o&gatewayAdapt=glo2ara"
    adapter = adapter_for_url(url)
    assert isinstance(adapter, AliExpressAdapter) and adapter.needs_browser
    [offer] = adapter.parse_product(fixture("aliexpress_product"), url)
    assert offer.url == "https://ar.aliexpress.com/item/1005006447117044.html"
    assert (offer.price_piasters, offer.was_price_piasters) == (405_536, 737_344)
    assert offer.shipping_piasters == 18_477
    assert offer.stock == StockStatus.IN_STOCK
    assert offer.seller_name == "Ugreen Official Store"
    assert offer.title.startswith("علبة UGREEN")
    assert offer.image_url.startswith("https://ae-pic-a1.aliexpress-media.com/")


def test_abroad_store_notes(session):
    """Amazon.com prices include shipping and customs; AliExpress shipping only, until the
    owner sets a tax estimate, which is then added on top of the shipping."""
    from lo2ta.core.models import Task
    from lo2ta.core.schemas import Offer
    from lo2ta.hub.cards import store_note
    from lo2ta.hub.ingest import ingest_offers
    from lo2ta.hub.settings_store import set_setting
    from tests import factories as f

    amazon = f.site(session, "amazon.com")
    assert store_note(f.listing(session, amazon, None), "ar") == " · شامل الشحن والجمارك"

    ali = f.site(session, "aliexpress.com")
    url = "https://ar.aliexpress.com/item/1.html"
    task = Task(site_id=ali.id, url=url, not_before=f.NOW)
    session.add(task)
    session.flush()
    offer = Offer(
        url=url, title="UGREEN USB4 enclosure", price_piasters=400_000, shipping_piasters=20_000
    )
    [before] = ingest_offers(session, task, [offer], None, f.NOW)
    assert before.shipping_piasters == 20_000
    assert store_note(before.listing, "ar") == " · شامل الشحن، بدون الضرائب"
    set_setting(session, "import_fee_pct:aliexpress", 14)
    [after] = ingest_offers(session, task, [offer], None, f.NOW)
    assert after.shipping_piasters == 20_000 + 56_000
    assert store_note(after.listing, "ar") == " · شامل الشحن والجمارك التقديرية"


def test_ubuy_only_when_cheaper_than_other_stores(session):
    """An Ubuy offer (price + estimated shipping and customs) is shown or sent only when it is
    cheaper than the other stores selling the same product now (owner's decision 2026-12-14)."""
    from lo2ta.core.models import StockStatus as S
    from lo2ta.hub.cards import product_rows
    from lo2ta.hub.deals import import_offer_wins
    from tests import factories as f

    product = f.product(session, title="UGREEN 40Gbps M.2 NVMe Enclosure")
    ubuy, local = f.site(session, "ubuy.com.eg"), f.site(session, "2b.com.eg")
    u = f.listing(session, ubuy, product, url="https://www.ubuy.com.eg/en/product/X1")
    assert not import_offer_wins(session, u, 300_000, f.NOW)  # nothing to compare with
    lo = f.listing(session, local, product, url="https://2b.com.eg/en/x")
    f.obs(session, lo, 4000, stock=S.IN_STOCK)
    assert import_offer_wins(session, u, 399_000, f.NOW)
    assert not import_offer_wins(session, u, 400_000, f.NOW)
    assert import_offer_wins(session, lo, 999_000, f.NOW)  # local stores always count

    f.obs(session, u, 4500, days_ago=0.01, stock=S.IN_STOCK)
    session.refresh(product)
    assert [r.listing.id for r in product_rows(session, product, f.NOW)] == [lo.id]
    f.obs(session, u, 3500, stock=S.IN_STOCK)
    session.refresh(product)
    assert [r.listing.id for r in product_rows(session, product, f.NOW)] == [u.id, lo.id]
