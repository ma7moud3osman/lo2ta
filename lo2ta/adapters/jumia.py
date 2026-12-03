"""Jumia Egypt (jumia.com.eg). Read with a real browser (owner decision 2026-12-03); listing
pages embed product JSON."""

import json
import re

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import Adapter, ParseError, money_to_piasters
from lo2ta.adapters.jsonld import ld_products, offers_from_product
from lo2ta.core.schemas import Offer

_STORE = re.compile(r"window\.__STORE__\s*=\s*(\{.*?\});\s*</script>", re.S)


class JumiaAdapter(Adapter):
    name = "jumia"
    display_name = "Jumia"
    domains = ("jumia.com.eg", "www.jumia.com.eg")
    base_url = "https://www.jumia.com.eg"
    marketplace = True
    # Jumia rejects plain HTTP clients; a real browser from a home connection reads it.
    needs_browser = True
    needs_residential_ip = True
    block_markers = ("captcha-delivery", "attention required! | cloudflare")
    search_path = "/catalog/?q={q}"
    deal_pages = {
        "electronics": [
            "https://www.jumia.com.eg/phones-tablets/?sort=highest-discount",
            "https://www.jumia.com.eg/electronics/?sort=highest-discount",
            "https://www.jumia.com.eg/computing/?sort=highest-discount",
        ],
        "appliances": ["https://www.jumia.com.eg/home-office-appliances/?sort=highest-discount"],
        "grocery": ["https://www.jumia.com.eg/groceries/?sort=highest-discount"],
        "fashion": ["https://www.jumia.com.eg/category-fashion-by-jumia/?sort=highest-discount"],
    }

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        products = ld_products(html)
        if not products:
            raise ParseError("jumia: no Product JSON-LD")
        offers = offers_from_product(products[0], url=self.canonical_url(url))
        if not offers:
            raise ParseError("jumia: no EGP offer")
        tree = LexborHTMLParser(html)
        offer = offers[0]
        # Claimed "was" price is shown struck through next to the price.
        old = tree.css_first(".-tal.-gy5.-lthr") or tree.css_first("span.-lthr")
        was = money_to_piasters(old.text()) if old else None
        # Real seller is in the "Seller Information" box (JSON-LD always says "Jumia").
        seller = offer.seller_name
        m = re.search(r"Seller Information</h2></div><div[^>]*><p[^>]*>([^<]+)</p>", html)
        if m:
            seller = m.group(1).strip()
        return [
            offer.model_copy(
                update={
                    "seller_name": seller,
                    "first_party": seller.strip().lower() in ("jumia", "jumia mall"),
                    "was_price_piasters": was if was and was > offer.price_piasters else None,
                }
            )
        ]

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        m = _STORE.search(html)
        if not m:
            raise ParseError("jumia: no __STORE__ data")
        data = json.loads(m.group(1))
        offers: list[Offer] = []
        for p in data.get("products") or []:
            prices = p.get("prices") or {}
            price = money_to_piasters(prices.get("rawPrice") or prices.get("price"))
            if not price or not p.get("url"):
                continue
            was = money_to_piasters(prices.get("oldPrice"))
            cats = p.get("categories") or []
            offers.append(
                Offer(
                    url=self.abs_url(p["url"]),
                    title=p.get("displayName") or p.get("name") or "",
                    price_piasters=price,
                    was_price_piasters=was if was and was > price else None,
                    image_url=p.get("image"),
                    brand=p.get("brand"),
                    category_hint=" > ".join(cats) if cats else None,
                )
            )
        return offers
