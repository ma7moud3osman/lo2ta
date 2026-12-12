"""Search on stores by the e-commerce platform they run on, so a new store on a known platform is
one line in `extra.py`. Product pages still go through the structured-data (generic) adapter.

- Shopify: the storefront's predictive-search JSON (`/search/suggest.json`).
- WooCommerce: the public Store API (`/wp-json/wc/store/v1/products`).
- OpenCart: the HTML search page (`route=product/search`), product cards in the plain HTML.
"""

import html as html_lib
import json
import re

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import ParseError, money_to_piasters
from lo2ta.adapters.generic import GenericAdapter
from lo2ta.core.models import StockStatus
from lo2ta.core.schemas import Offer

# Some shops show a token price (e.g. 1 EGP) on items they do not sell right now.
MIN_PRICE = 10_00
# Words on a product card that mean it cannot be bought now (owner's decision 2026-12-12:
# out of stock, coming soon, pre-order and "notify me" offers are never sent).
NOT_AVAILABLE_WORDS = (
    "out of stock",
    "out-of-stock",
    "sold out",
    "unavailable",
    "coming soon",
    "comming soon",
    "pre-order",
    "preorder",
    "pre order",
    "notify me",
    "back in stock",
    "غير متوفر",
    "غير متاح",
    "نفدت",
    "نفذت",
    "قريبا",
    "قريبًا",
    "قريباً",
    "طلب مسبق",
    "حجز مسبق",
    "أخبرني",
    "اخبرني",
    "أعلمني",
    "اعلمني",
)


def not_available(text: str) -> bool:
    low = (text or "").lower()
    return any(word in low for word in NOT_AVAILABLE_WORDS)


_AMOUNT = re.compile(r"\d[\d,٬]*(?:[.٫]\d+)?")


def _last_amount(text: str) -> int | None:
    """The last amount in a price box: «Save -20% 3,399EGP» → 3,399 EGP."""
    found = [m for m in _AMOUNT.findall(text or "") if text.split(m, 1)[1][:1] != "%"]
    return money_to_piasters(found[-1]) if found else None


def _first(node, *selectors: str):
    for selector in selectors:
        found = node.css_first(selector)
        if found is not None:
            return found
    return None


def _json(text: str, store: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        # An HTML page instead of JSON is a bot wall or an error page.
        GenericAdapter().check_blocked(text)
        raise ParseError(f"{store}: search answer is not JSON") from exc


class ShopifyStore(GenericAdapter):
    generic = False
    # Shopify answers bursts across its shops with a "Verifying your connection" page.
    rate_group = "shopify"
    rate_group_interval = 6
    search_path = (
        "/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=10"
        "&resources%5Boptions%5D%5Bunavailable_products%5D=last"
    )

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        data = _json(html, self.name)
        products = ((data.get("resources") or {}).get("results") or {}).get("products") or []
        offers = []
        for p in products:
            price = money_to_piasters(p.get("price"))
            if not price or price < MIN_PRICE or not p.get("url"):
                continue
            was = money_to_piasters(p.get("compare_at_price_max"))
            tags = " | ".join(str(t) for t in p.get("tags") or [])
            sold_out = (
                not p.get("available") or not_available(tags) or not_available(p.get("title"))
            )
            offers.append(
                Offer(
                    url=self.abs_url(p["url"]),
                    title=html_lib.unescape(p.get("title") or ""),
                    price_piasters=price,
                    was_price_piasters=was if was and was > price else None,
                    stock=StockStatus.OUT_OF_STOCK if sold_out else StockStatus.IN_STOCK,
                    image_url=p.get("image") or None,
                    brand=p.get("vendor") or None,
                )
            )
        return offers


class WooStore(GenericAdapter):
    generic = False
    search_path = "/wp-json/wc/store/v1/products?search={q}&per_page=30"

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        data = _json(html, self.name)
        if not isinstance(data, list):
            raise ParseError(f"{self.name}: unexpected Store API answer")
        offers = []
        for p in data:
            prices = p.get("prices") or {}
            if (prices.get("currency_code") or "EGP").upper() != "EGP":
                continue
            unit = 10 ** int(prices.get("currency_minor_unit") or 0)

            def amount(key: str, prices=prices, unit=unit) -> int | None:
                raw = prices.get(key)
                return round(int(raw) * 100 / unit) if raw and str(raw).isdigit() else None

            price, regular = amount("price"), amount("regular_price")
            if not price or price < MIN_PRICE or not p.get("permalink"):
                continue
            images = p.get("images") or []
            offers.append(
                Offer(
                    url=self.canonical_url(p["permalink"]),
                    title=html_lib.unescape(p.get("name") or ""),
                    price_piasters=price,
                    was_price_piasters=regular if regular and regular > price else None,
                    stock=StockStatus.IN_STOCK
                    if p.get("is_in_stock")
                    else StockStatus.OUT_OF_STOCK,
                    image_url=images[0].get("src") if images else None,
                )
            )
        return offers


class OpenCartStore(GenericAdapter):
    generic = False
    search_path = "/index.php?route=product/search&search={q}&limit=50"

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        tree = LexborHTMLParser(html)
        offers = []
        # Only the result grid: the same page also carries best-seller / featured modules.
        cards = tree.css(".main-products .product-layout") or tree.css("#content .product-layout")
        for card in cards:
            link = _first(card, ".name a", ".caption h4 a", "a.product-img")
            price_node = _first(card, ".price-new", ".price-normal", ".price")
            if link is None or price_node is None or not link.attributes.get("href"):
                continue
            new = _last_amount(price_node.text())
            old_node = card.css_first(".price-old")
            old = _last_amount(old_node.text()) if old_node else None
            if not new or new < MIN_PRICE:
                continue
            img = card.css_first("img")
            out = not_available(card.text())
            offers.append(
                Offer(
                    url=self.canonical_url(self.abs_url(link.attributes["href"])),
                    title=re.sub(
                        r"\s+", " ", link.text() or link.attributes.get("title") or ""
                    ).strip(),
                    price_piasters=new,
                    was_price_piasters=old if old and old > new else None,
                    stock=StockStatus.OUT_OF_STOCK if out else StockStatus.UNKNOWN,
                    image_url=(img.attributes.get("data-src") or img.attributes.get("src"))
                    if img
                    else None,
                )
            )
        if not cards:
            # No result grid at all: a bot wall, or a search with no results.
            self.check_blocked(html)
        return offers


class HtmlCardStore(GenericAdapter):
    """Search results as product cards in the plain HTML, read with per-platform selectors.
    Each selector is a list tried in order (the first match wins)."""

    generic = False
    card_selector: str = ""
    title_selectors: tuple[str, ...] = ()
    price_selectors: tuple[str, ...] = ()
    old_price_selectors: tuple[str, ...] = ()

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        tree = LexborHTMLParser(html)
        cards = tree.css(self.card_selector)
        offers = []
        for card in cards:
            title = _first(card, *self.title_selectors)
            price_node = _first(card, *self.price_selectors)
            if title is None or price_node is None:
                continue
            link = title if title.tag == "a" else title.css_first("a")
            link = link or card.css_first("a[href]")
            href = link.attributes.get("href") if link else None
            price = _last_amount(price_node.text())
            if not href or not price or price < MIN_PRICE:
                continue
            old_node = _first(card, *self.old_price_selectors) if self.old_price_selectors else None
            old = _last_amount(old_node.text()) if old_node else None
            img = card.css_first("img")
            out = not_available(card.text())
            offers.append(
                Offer(
                    url=self.canonical_url(self.abs_url(href)),
                    title=re.sub(r"\s+", " ", title.text()).strip(),
                    price_piasters=price,
                    was_price_piasters=old if old and old > price else None,
                    stock=StockStatus.OUT_OF_STOCK if out else StockStatus.UNKNOWN,
                    image_url=(img.attributes.get("data-src") or img.attributes.get("src"))
                    if img
                    else None,
                )
            )
        if not cards:
            self.check_blocked(html)
        return offers


class Magento2Store(HtmlCardStore):
    search_path = "/catalogsearch/result/?q={q}"
    card_selector = ".products .product-item"
    title_selectors = (".product-item-link",)
    price_selectors = ("[data-price-type=finalPrice] .price", ".price")
    old_price_selectors = (".old-price .price",)


class OdooStore(HtmlCardStore):
    search_path = "/shop?search={q}"
    card_selector = ".oe_product"
    title_selectors = (".o_wsale_products_item_title a", "h6 a", "a[itemprop=name]")
    price_selectors = (".product_price .oe_currency_value", ".oe_currency_value")
    old_price_selectors = ("del .oe_currency_value",)


class PrestaShopStore(HtmlCardStore):
    search_path = "/en/search?controller=search&s={q}"
    card_selector = ".product-miniature"
    title_selectors = (".product-title a", ".product-title")
    price_selectors = (".price",)
    old_price_selectors = (".regular-price",)


class WooHtmlStore(HtmlCardStore):
    """WooCommerce shops whose Store API is switched off: the theme's search page."""

    search_path = "/?s={q}&post_type=product"
    card_selector = ".product.type-product"
    title_selectors = (".wd-entities-title a", ".woocommerce-loop-product__title", "h2 a", "h3 a")
    price_selectors = (".price ins .amount", ".price .amount")
    old_price_selectors = (".price del .amount",)


_PRICE_TEXT = re.compile(
    r"(?:EGP|LE|L\.E|E£|ج\.م\.?|جنيه)\s*(\d[\d,٬.]*)|(\d[\d,٬.]*)\s*(?:EGP|LE|L\.E|E£|ج\.م\.?|جنيه)",
    re.I,
)


def _price_value(raw: str) -> int | None:
    # "700,00" / "21.000,00" (decimal comma) vs "7,600" (thousands comma).
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d\d", raw):
        raw = raw.replace(".", "").replace(",", ".")
    return money_to_piasters(raw.rstrip(".,"))


class LinkCardStore(GenericAdapter):
    """Server-rendered shops with no stable card markup (custom Next.js sites): every link to a
    product page (`product_href`) marks a card; the card is the largest element around it that
    links to no other product, and its prices are the amounts written with a currency."""

    generic = False
    product_href: str = r"/products?/"

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        tree = LexborHTMLParser(html)
        pattern = re.compile(self.product_href)
        offers, seen = [], set()
        for link in tree.css("a[href]"):
            href = self.canonical_url(self.abs_url(link.attributes.get("href") or ""))
            if not pattern.search(href) or href in seen:
                continue
            card, node = None, link
            while node.parent is not None and node.parent.tag != "body":
                hrefs = {
                    self.canonical_url(self.abs_url(a.attributes.get("href") or ""))
                    for a in node.parent.css("a[href]")
                }
                if len({h for h in hrefs if pattern.search(h)}) > 1:
                    break
                node = node.parent
                card = node
            if card is None:
                continue
            amounts = [
                v
                for a, b in _PRICE_TEXT.findall(card.text(separator=" "))
                if (v := _price_value(a or b)) and v >= MIN_PRICE
            ]
            if not amounts:
                continue
            seen.add(href)
            heading = _first(card, "h1", "h2", "h3", "h4")
            img_alt = card.css_first("img[alt]")
            title = (
                (heading.text(separator=" ").strip() if heading else "")
                or link.attributes.get("title", "")
                or (img_alt.attributes.get("alt", "") if img_alt else "")
                or link.text(separator=" ").strip()
            )
            img = card.css_first("img")
            price, top = min(amounts), max(amounts)
            offers.append(
                Offer(
                    url=href,
                    title=re.sub(r"\s+", " ", title).strip(),
                    price_piasters=price,
                    was_price_piasters=top if top > price else None,
                    stock=StockStatus.OUT_OF_STOCK
                    if not_available(card.text())
                    else StockStatus.UNKNOWN,
                    image_url=(img.attributes.get("src") or img.attributes.get("data-src"))
                    if img
                    else None,
                )
            )
        if not offers:
            self.check_blocked(html)
        return offers
