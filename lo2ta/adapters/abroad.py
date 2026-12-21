"""Stores abroad that ship to Egypt: Amazon.com and AliExpress (product links only, no search).

Amazon.com, opened from an Egyptian connection, shows prices in EGP and a "Shipping & Import
Charges to Egypt" line (AmazonGlobal shipping + estimated import charges, paid at checkout).
That line is stored as shipping, so every comparison and alert uses the landed total, the price
the owner pays (owner's request 2026-12-13). From any other connection the page is in USD with
no Egypt line: the page is refused rather than stored as EGP.

AliExpress draws the product page with scripts, so it is read in a browser. Its price is shown
before taxes; shipping is shown apart and stored as shipping. Messages say taxes are not
included, unless the owner sets an estimate (`import_fee_pct:aliexpress`).
"""

import json
import re

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.amazon_eg import AmazonEgAdapter
from lo2ta.adapters.base import Adapter, ParseError, money_to_piasters
from lo2ta.adapters.platforms import not_available
from lo2ta.core.models import StockStatus
from lo2ta.core.schemas import Offer

_EGYPT_CHARGES = re.compile(
    r"EGP\s*([\d,]+(?:\.\d+)?)\s*Shipping\s*(?:&amp;|&)\s*Import\s+Charges\s+to\s+Egypt"
)
_CANNOT_SHIP = ("cannot be shipped to your selected", "does not ship to egypt")
_DELIVER_TO_EGYPT = re.compile(r"Deliver to(?:\s|&nbsp;|<[^>]*>)*Egypt")


class AmazonComAdapter(AmazonEgAdapter):
    name = "amazon_com"
    display_name = "Amazon.com"
    domains = ("amazon.com", "www.amazon.com")
    base_url = "https://www.amazon.com"
    search_path = None
    deal_pages = {}
    price_includes_import_fees = True

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        low = html.lower()
        tree = LexborHTMLParser(html)
        if any(m in low for m in _CANNOT_SHIP):
            return []  # not sold to Egypt now: like an unavailable item, no price to keep
        charges = _EGYPT_CHARGES.search(html)
        offers = super().parse_product(html, url)
        if charges is None:
            if not offers and _DELIVER_TO_EGYPT.search(html):
                return []  # localised to Egypt but "Currently unavailable": no price to keep
            # Not localised to Egypt (cloud IP): the price would be in USD.
            raise ParseError("amazon.com: no Egypt shipping and import charges on the page")
        has_buy = tree.css_first("#add-to-cart-button, #buy-now-button") is not None
        return [
            o.model_copy(
                update={
                    "shipping_piasters": money_to_piasters(charges.group(1)),
                    # The availability line is often empty; a buy button means it can be ordered.
                    "stock": StockStatus.IN_STOCK
                    if o.stock == StockStatus.UNKNOWN and has_buy
                    else o.stock,
                }
            )
            for o in offers
        ]


_ITEM_ID = re.compile(r"/item/(\d+)\.html")


def _product_ld(tree) -> dict | None:
    for node in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "Product":
                return item
    return None


class AliExpressAdapter(Adapter):
    name = "aliexpress"
    display_name = "AliExpress"
    domains = ("aliexpress.com", "www.aliexpress.com", "ar.aliexpress.com", "m.aliexpress.com")
    base_url = "https://ar.aliexpress.com"
    needs_browser = True
    marketplace = True
    price_excludes_taxes = True
    wait_for_selector = '[class*="price-default--current"]'
    block_markers = ("/punish?", "x5secdata", "slide to verify")

    def canonical_url(self, url: str) -> str:
        m = _ITEM_ID.search(url)
        return f"{self.base_url}/item/{m.group(1)}.html" if m else super().canonical_url(url)

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        tree = LexborHTMLParser(html)
        ld = _product_ld(tree)
        offer = (ld or {}).get("offers") or {}
        if isinstance(offer, list):
            offer = offer[0] if offer else {}
        price_node = tree.css_first('[class*="price-default--current--"]')
        price = money_to_piasters(price_node.text() if price_node else None) or (
            money_to_piasters(offer.get("price")) if offer.get("priceCurrency") == "EGP" else None
        )
        if not price:
            raise ParseError("aliexpress: no EGP price on the page")
        old_node = tree.css_first('[class*="price-default--original"]')
        old = money_to_piasters(old_node.text() if old_node else None)
        title_node = tree.css_first("h1")
        title = " ".join((title_node.text() if title_node else (ld or {}).get("name", "")).split())
        if not title:
            raise ParseError("aliexpress: no product title")
        shipping = None
        ship_node = tree.css_first('[class*="shipping--content"]')
        if ship_node:
            ship_text = " ".join(ship_node.text().split())
            if re.search(r"free shipping|شحن مجاني", ship_text, re.I):
                shipping = 0
            else:
                m = re.search(r"EGP\s*([\d,]+(?:\.\d+)?)", ship_text)
                shipping = money_to_piasters(m.group(1)) if m else None
        buy = tree.css_first('button[class*="buy-now--"], button[class*="add-to-cart--"]')
        in_stock = (
            buy is not None
            and "InStock" in str(offer.get("availability", "InStock"))
            and not not_available(buy.text())
        )
        store = tree.css_first('[class*="store-detail--storeName"], [class*="store-info--name"]')
        # "Ugreen Official Store(التاجر)": drop the "(merchant)" tag.
        seller = re.sub(r"\s*\([^)]*\)\s*$", "", " ".join(store.text().split())) if store else ""
        images = (ld or {}).get("image") or []
        image = images[0] if isinstance(images, list) and images else images or None
        return [
            Offer(
                url=self.canonical_url(url),
                title=title,
                seller_name=seller,
                price_piasters=price,
                was_price_piasters=old if old and old > price else None,
                shipping_piasters=shipping,
                stock=StockStatus.IN_STOCK if in_stock else StockStatus.OUT_OF_STOCK,
                image_url=image if isinstance(image, str) else None,
            )
        ]
