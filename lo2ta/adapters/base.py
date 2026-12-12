"""Store adapter contract.

An adapter turns store HTML into `Offer`s. Fetching (HTTP vs browser, rate limits, blocks) is
the worker's job; adapters stay pure parsers so they can be tested on saved HTML fixtures.
"""

import re
from typing import ClassVar
from urllib.parse import quote, quote_plus, urljoin, urlsplit, urlunsplit

from lo2ta.core.schemas import Offer


class BlockedError(Exception):
    """The store refused us (CAPTCHA, 403, bot wall). Never retried by solving anything."""


class ParseError(Exception):
    """The page loaded but holds no recognisable product data."""


class Adapter:
    name: ClassVar[str]
    display_name: ClassVar[str] = ""
    domains: ClassVar[tuple[str, ...]]
    base_url: ClassVar[str]
    needs_browser: ClassVar[bool] = False
    needs_residential_ip: ClassVar[bool] = False
    # Marketplace: an offer with no named seller is not assumed to be the store itself.
    marketplace: ClassVar[bool] = False
    # CSS selector the browser waits for before reading the page (client-rendered parts).
    wait_for_selector: ClassVar[str | None] = None
    # Markers that mean we got a bot wall instead of the page.
    block_markers: ClassVar[tuple[str, ...]] = ()
    # Stores on one platform share its bot protection (e.g. every Shopify shop): requests to
    # any of them are spaced by `rate_group_interval` seconds, on top of the per-host limit.
    rate_group: ClassVar[str | None] = None
    rate_group_interval: ClassVar[float] = 0

    # --- product page -----------------------------------------------------------------------
    def canonical_url(self, url: str) -> str:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme or "https", parts.netloc, parts.path, "", ""))

    def parse_product(self, html: str, url: str) -> list[Offer]:
        raise NotImplementedError

    # --- search / listing pages (cross-store search, deal discovery) -----------------------
    search_path: ClassVar[str | None] = None  # e.g. "/s?k={q}"
    # Stores whose search matches the whole phrase only ("lexar nm790" and "nm790 1tb" find
    # nothing, "nm790" does): send the first model word (letters + digits, not a capacity such
    # as 1tb), else the full query.
    search_model_words_only: ClassVar[bool] = False

    def search_url(self, query: str) -> str | None:
        if not self.search_path:
            return None
        if self.search_model_words_only:
            models = [
                w
                for w in query.split()
                if re.search(r"\d", w)
                and re.search(r"[a-z]", w, re.I)
                and not re.fullmatch(r"\d+(?:gb|tb|g|t|mb|w|hz|mm|cm|m)", w, re.I)
            ]
            query = models[0] if models else query
        # In the path a space must be %20 ("/search/wd%20blue"); in the query string "+".
        path, sep, rest = self.search_path.partition("?")
        return (
            self.base_url
            + path.format(q=quote(query, safe=""))
            + sep
            + rest.format(q=quote_plus(query))
        )

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        """Parse a search results / category / deals page into offers (one per product)."""
        raise NotImplementedError

    # Deals and category pages scanned for deal discovery, per category (spec §7.2).
    deal_pages: ClassVar[dict[str, list[str]]] = {}

    def check_blocked(self, html: str) -> None:
        low = html[:200_000].lower()
        if any(m in low for m in self.block_markers):
            raise BlockedError(f"{self.name}: bot wall detected")

    def abs_url(self, href: str) -> str:
        return self.canonical_url(urljoin(self.base_url, href))


_MONEY = re.compile(r"(\d[\d,]*(?:\.\d+)?)")


def money_to_piasters(text: str | float | int | None) -> int | None:
    """'EGP 13,200.00' / '24,855' / 24855 -> piasters. Returns None when no number found."""
    if text is None:
        return None
    if isinstance(text, int | float):
        return round(float(text) * 100) if text > 0 else None
    cleaned = text.replace("\xa0", " ").replace("٬", ",").replace("٫", ".")
    cleaned = cleaned.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    m = _MONEY.search(cleaned)
    if not m:
        return None
    value = float(m.group(1).replace(",", ""))
    return round(value * 100) if value > 0 else None
