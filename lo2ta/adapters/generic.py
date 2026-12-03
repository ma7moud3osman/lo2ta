"""Generic adapter for long-tail stores (spec §7.2 tier 2): schema.org JSON-LD first, then
OpenGraph / product meta tags. Works for most Shopify, WooCommerce, YouCan, ExpandCart and
EasyOrders shops, which publish structured product data."""

from urllib.parse import urlsplit

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import Adapter, ParseError, money_to_piasters
from lo2ta.adapters.jsonld import (
    ld_nodes,
    ld_products,
    offers_from_product,
    stock_from_availability,
)
from lo2ta.core.schemas import Offer


def _meta(tree, *names: str) -> str | None:
    for name in names:
        node = tree.css_first(f'meta[property="{name}"]') or tree.css_first(f'meta[name="{name}"]')
        if node and node.attributes.get("content"):
            return node.attributes["content"].strip()
    return None


def egyptian(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host.endswith(".eg")


class GenericAdapter(Adapter):
    name = "generic"
    display_name = "Generic store"
    generic = True
    domains = ()
    base_url = ""
    block_markers = ("captcha", "attention required! | cloudflare", "access denied")

    def check_blocked(self, html: str) -> None:
        # Only treat as blocked when the page has no product data at all.
        if "application/ld+json" not in html[:500_000]:
            super().check_blocked(html)

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        canonical = self.canonical_url(url)
        for product in ld_products(html):
            offers = offers_from_product(product, url=canonical)
            if offers:
                return offers[:1]
        tree = LexborHTMLParser(html)
        amount = _meta(tree, "product:price:amount", "og:price:amount", "twitter:data1")
        currency = (_meta(tree, "product:price:currency", "og:price:currency") or "").upper()
        if amount and (currency in ("EGP", "LE") or (not currency and egyptian(url))):
            price = money_to_piasters(amount)
            if price:
                was = money_to_piasters(_meta(tree, "product:original_price:amount"))
                return [
                    Offer(
                        url=canonical,
                        title=_meta(tree, "og:title")
                        or (tree.css_first("title").text() if tree.css_first("title") else ""),
                        price_piasters=price,
                        was_price_piasters=was if was and was > price else None,
                        stock=stock_from_availability(
                            _meta(tree, "product:availability", "og:availability")
                        ),
                        image_url=_meta(tree, "og:image"),
                        brand=_meta(tree, "product:brand"),
                    )
                ]
        raise ParseError("generic: no EGP product data")

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        offers = []
        for node in ld_nodes(html):
            types = node.get("@type")
            types = set(types) if isinstance(types, list) else {types}
            if "Product" in types:
                offers += offers_from_product(node, url=None)
        return [o for o in offers if o.url]
