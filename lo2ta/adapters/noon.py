"""noon Egypt (noon.com/egypt-en). Its bot wall rejects plain HTTP clients, so it needs a real
browser (installed Google Chrome) from a home connection."""

import re

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import Adapter, ParseError, money_to_piasters
from lo2ta.adapters.jsonld import ld_products, offers_from_product
from lo2ta.core.schemas import Offer

_SKU = re.compile(r"/([A-Z0-9]{8,14}V?)/p/?")


class NoonAdapter(Adapter):
    name = "noon"
    display_name = "noon"
    domains = ("noon.com", "www.noon.com")
    base_url = "https://www.noon.com"
    needs_browser = True
    needs_residential_ip = True
    marketplace = True
    wait_for_selector = "text=Sold by"
    block_markers = ("access denied", "pardon our interruption")
    search_path = "/egypt-en/search/?q={q}"
    deal_pages = {
        "electronics": [
            "https://www.noon.com/egypt-en/electronics-and-mobiles/?sort[by]=discount&sort[dir]=desc",
        ],
        "appliances": [
            "https://www.noon.com/egypt-en/home-and-kitchen/home-appliances-31235/?sort[by]=discount&sort[dir]=desc",
        ],
        "grocery": [
            "https://www.noon.com/egypt-en/grocery-store/?sort[by]=discount&sort[dir]=desc"
        ],
        "fashion": ["https://www.noon.com/egypt-en/fashion/?sort[by]=discount&sort[dir]=desc"],
    }

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        products = ld_products(html)
        if not products:
            raise ParseError("noon: no Product JSON-LD")
        offers = offers_from_product(products[0], url=self.canonical_url(url))
        if not offers:
            raise ParseError("noon: no EGP offer")
        m = re.search(r"Sold by\s*<span[^>]*>([^<]+)</span>", html)
        seller = m.group(1).strip() if m else ""
        offer = offers[0]
        return [
            offer.model_copy(
                update={
                    "seller_name": seller,
                    "first_party": seller.lower() == "noon" if seller else False,
                    "was_price_piasters": offer.was_price_piasters
                    if offer.was_price_piasters and offer.was_price_piasters > offer.price_piasters
                    else None,
                }
            )
        ]

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        tree = LexborHTMLParser(html)
        offers: list[Offer] = []
        for box in tree.css('[data-qa="plp-product-box"]'):
            link = box.css_first('a[href*="/p/"]')
            price_node = box.css_first('[class*="_amount_"]') or box.css_first(
                '[class*="sellingPrice"]'
            )
            price = money_to_piasters(price_node.text()) if price_node else None
            if not link or not price:
                continue
            name = box.css_first('[data-qa="plp-product-box-name"]')
            old = box.css_first('[class*="oldPrice"]')
            was = money_to_piasters(old.text()) if old else None
            img = box.css_first("img")
            offers.append(
                Offer(
                    url=self.abs_url(link.attributes.get("href", "")),
                    title=" ".join(name.text().split()) if name else "",
                    price_piasters=price,
                    was_price_piasters=was if was and was > price else None,
                    image_url=img.attributes.get("src") if img else None,
                )
            )
        if not offers and "plp-product-box" not in html:
            raise ParseError("noon: no product boxes")
        return offers
