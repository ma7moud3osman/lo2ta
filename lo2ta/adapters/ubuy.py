"""Ubuy Egypt: imports from Ubuy's stores abroad (US, UK, China…).

Search results and prices are drawn by the page's scripts, and plain HTTP clients get a bot
check, so both pages go through a real browser. The price shown excludes shipping and customs,
which Ubuy adds at checkout (estimated, possibly paid to the courier on delivery; checked
2026-12-12), so offers are marked `price_excludes_import_fees` and an estimated 50% is added
until a real checkout gives the true ratio; an offer is shown or sent only when that estimated
final price beats the other stores (owner's decision 2026-12-14).
"""

import re

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import Adapter, ParseError
from lo2ta.adapters.platforms import MIN_PRICE, _last_amount, not_available
from lo2ta.core.models import StockStatus
from lo2ta.core.schemas import Offer


def _meta(tree, prop: str) -> str | None:
    node = tree.css_first(f'meta[property="{prop}"]')
    return (node.attributes.get("content") or "").strip() or None if node else None


class UbuyAdapter(Adapter):
    name = "ubuy_eg"
    display_name = "Ubuy"
    domains = ("ubuy.com.eg", "www.ubuy.com.eg")
    base_url = "https://www.ubuy.com.eg"
    search_path = "/en/search/?q={q}"
    needs_browser = True
    price_excludes_import_fees = True
    default_import_fee_pct = 50.0
    wait_for_selector = ".product-price, .price-amount"
    block_markers = ("attention required! | cloudflare", "verify you are human")

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        tree = LexborHTMLParser(html)
        offers = []
        cards = tree.css(".product-card")
        for card in cards:
            link = card.css_first("a[href*='/product/']")
            title = card.css_first(".product-title")
            price_node = card.css_first(".product-price")
            if link is None or price_node is None:
                continue
            old_node = price_node.css_first(".product-old-price")
            old = _last_amount(old_node.text()) if old_node else None
            if old_node:
                old_node.decompose()
            price = _last_amount(price_node.text())
            if not price or price < MIN_PRICE:
                continue
            img = card.css_first("img")
            offers.append(
                Offer(
                    url=self.canonical_url(link.attributes.get("href") or ""),
                    title=re.sub(r"\s+", " ", (title.text() if title else "")).strip(),
                    price_piasters=price,
                    was_price_piasters=old if old and old > price else None,
                    # Search cards don't say; the product page confirms before any message.
                    stock=StockStatus.UNKNOWN,
                    image_url=(img.attributes.get("data-src") or img.attributes.get("src"))
                    if img
                    else None,
                    brand=(card.css_first(".brand").text().strip() or None)
                    if card.css_first(".brand")
                    else None,
                )
            )
        if not cards:
            self.check_blocked(html)
        return offers

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        tree = LexborHTMLParser(html)
        box = tree.css_first(".price-box")
        amount = box.css_first(".price-amount") if box else tree.css_first(".price-amount")
        if amount is None:
            raise ParseError("ubuy: no price on the page")
        price = _last_amount(amount.text())
        if not price:
            raise ParseError("ubuy: no price on the page")
        old_node = box.css_first(".product-old-price") if box else None
        old = _last_amount(old_node.text()) if old_node else None
        buy = tree.css_first("#add-to-cart-btn, #buy-now-btn")
        out = buy is None or not_available(box.text() if box else "")
        title = (_meta(tree, "og:title") or "").removesuffix(" | Ubuy").removesuffix(" Egypt")
        return [
            Offer(
                url=self.canonical_url(url),
                title=title.strip(),
                price_piasters=price,
                was_price_piasters=old if old and old > price else None,
                stock=StockStatus.OUT_OF_STOCK if out else StockStatus.IN_STOCK,
                image_url=_meta(tree, "og:image"),
            )
        ]
