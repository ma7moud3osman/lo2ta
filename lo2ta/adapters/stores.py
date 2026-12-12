"""Egyptian stores on their own (non-platform) sites, each with its own search reader.
Product pages publish schema.org data, so they go through the generic adapter."""

import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import money_to_piasters
from lo2ta.adapters.generic import GenericAdapter
from lo2ta.adapters.platforms import MIN_PRICE, _last_amount
from lo2ta.core.models import StockStatus
from lo2ta.core.schemas import Offer


class SigmaAdapter(GenericAdapter):
    """sigma-computer.com (Next.js, results rendered on the server)."""

    name = "sigma"
    display_name = "Sigma Computer"
    generic = False
    domains = ("sigma-computer.com", "www.sigma-computer.com")
    base_url = "https://sigma-computer.com"
    search_path = "/en/search?q={q}"

    def canonical_url(self, url: str) -> str:
        # The product is the `id` query parameter: /en/item?id=<slug>.
        parts = urlsplit(url)
        item_id = parse_qs(parts.query).get("id", [""])[0]
        query = urlencode({"id": item_id}) if item_id else ""
        return urlunsplit(("https", "sigma-computer.com", parts.path, query, ""))

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        tree = LexborHTMLParser(html)
        offers = []
        links = tree.css('a[title][href*="/item?id="]')
        for link in links:
            card = link.parent.parent if link.parent else None
            if card is None:
                continue
            old_node = card.css_first(".line-through, del, s")
            old = _last_amount(old_node.text()) if old_node else None
            price_node = card.css_first("p.font-bold")
            price = _last_amount(price_node.text()) if price_node else None
            if not price or price < MIN_PRICE:
                continue
            img = card.css_first("img")
            src = (img.attributes.get("srcset") or img.attributes.get("src") or "") if img else ""
            text = card.text().lower()
            offers.append(
                Offer(
                    url=self.canonical_url(self.abs_url_keep(link.attributes["href"])),
                    title=re.sub(r"\s+", " ", link.attributes.get("title") or link.text()).strip(),
                    price_piasters=price,
                    was_price_piasters=old if old and old > price else None,
                    stock=StockStatus.OUT_OF_STOCK
                    if "out of stock" in text
                    else StockStatus.IN_STOCK,
                    image_url=src.split(" ")[0] or None,
                )
            )
        if not links:
            self.check_blocked(html)
        return offers

    def abs_url_keep(self, href: str) -> str:
        return href if href.startswith("http") else self.base_url + href


class ElnourAdapter(GenericAdapter):
    """elnour-tech.com (Laravel + Inertia): the search results are the page's JSON props."""

    name = "elnour"
    display_name = "El Nour Tech"
    generic = False
    domains = ("elnour-tech.com", "www.elnour-tech.com")
    base_url = "https://elnour-tech.com"
    search_path = "/en/search?q={q}"
    search_model_words_only = True  # its search matches the whole phrase only

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        node = LexborHTMLParser(html).css_first("script[data-page]")
        if node is None:
            self.check_blocked(html)
            return []
        try:
            products = json.loads(node.text()).get("props", {}).get("products") or []
        except json.JSONDecodeError:
            return []
        offers = []
        for p in products:
            price_info = p.get("price") or {}
            if (price_info.get("currency") or "EGP").upper() != "EGP" or not p.get("slug"):
                continue
            sale = price_info.get("sale") if price_info.get("on_sale") else None
            price = money_to_piasters(sale or price_info.get("base"))
            base = money_to_piasters(price_info.get("base"))
            if not price or price < MIN_PRICE:
                continue
            name = p.get("name") or {}
            title = name.get("en") or name.get("ar") if isinstance(name, dict) else str(name)
            image = (p.get("primary_image") or {}).get("url")
            in_stock = (p.get("stock") or {}).get("in_stock")
            offers.append(
                Offer(
                    url=f"{self.base_url}/en/product/{p['slug']}/",
                    title=title or "",
                    price_piasters=price,
                    was_price_piasters=base if base and base > price else None,
                    stock=StockStatus.IN_STOCK if in_stock else StockStatus.OUT_OF_STOCK,
                    image_url=self.base_url + image if image and image.startswith("/") else image,
                )
            )
        return offers


_NEXT_PUSH = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', re.S)


def next_flight_data(html: str) -> str:
    """The React Server Components payload a Next.js page streams into its HTML."""
    out = []
    for chunk in _NEXT_PUSH.findall(html):
        try:
            out.append(json.loads(f'"{chunk}"'))
        except json.JSONDecodeError:
            continue
    return "".join(out)


def json_objects_with(text: str, key: str):
    """Every JSON object in `text` that contains `"key":` (decoded from its opening brace)."""
    decoder = json.JSONDecoder()
    needle = f'"{key}":'
    seen = set()
    for m in re.finditer(re.escape(needle), text):
        start = text.rfind("{", 0, m.start())
        while start != -1:
            try:
                obj, _ = decoder.raw_decode(text, start)
            except json.JSONDecodeError:
                start = text.rfind("{", 0, start)
                continue
            if isinstance(obj, dict) and key in obj and start not in seen:
                seen.add(start)
                yield obj
            break


class BtechAdapter(GenericAdapter):
    """btech.com (Next.js): search results are in the page's streamed React data."""

    name = "btech"
    display_name = "B.TECH"
    generic = False
    domains = ("btech.com", "www.btech.com")
    base_url = "https://btech.com"
    search_path = "/en/s?q={q}"

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        data = next_flight_data(html)
        if not data:
            self.check_blocked(html)
            return []
        offers, seen = [], set()
        for item in json_objects_with(data, "offer_id"):
            price_info = item.get("price") if isinstance(item.get("price"), dict) else None
            slug = item.get("slug")
            if not price_info or not slug or slug in seen:
                continue
            seen.add(slug)
            price = money_to_piasters(price_info.get("final_price"))
            base = money_to_piasters(price_info.get("base_price"))
            if not price or price < MIN_PRICE:
                continue
            thumb = item.get("thumbnail_url")
            offers.append(
                Offer(
                    url=f"{self.base_url}/en/p/{slug}",
                    title=str(item.get("name") or ""),
                    price_piasters=price,
                    was_price_piasters=base if base and base > price else None,
                    stock=StockStatus.IN_STOCK
                    if item.get("is_in_stock")
                    else StockStatus.OUT_OF_STOCK,
                    image_url=f"https://media.btech.com/catalogs/{thumb}" if thumb else None,
                    brand=item.get("brand") or None,
                )
            )
        return offers
