"""schema.org Product/Offer extraction from JSON-LD (shared by store adapters and the generic
adapter used for long-tail stores, spec §7.2)."""

import json
import re
from collections.abc import Iterator

from lo2ta.adapters.base import money_to_piasters
from lo2ta.core.models import StockStatus
from lo2ta.core.schemas import Offer

_LD = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I
)


def _walk(node) -> Iterator[dict]:
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "mainEntity", "itemListElement", "item"):
            if key in node:
                yield from _walk(node[key])


def _types(node: dict) -> set[str]:
    t = node.get("@type")
    return set(t) if isinstance(t, list) else {t}


def ld_nodes(html: str) -> Iterator[dict]:
    for raw in _LD.findall(html):
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            # Some stores emit trailing commas / control chars; try a light repair.
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw.strip()), strict=False)
            except json.JSONDecodeError:
                continue
        yield from _walk(data)


def ld_products(html: str) -> list[dict]:
    return [n for n in ld_nodes(html) if "Product" in _types(n) or "ProductGroup" in _types(n)]


def stock_from_availability(value: str | None) -> StockStatus:
    if not value:
        return StockStatus.UNKNOWN
    v = value.lower()
    if "instock" in v or "limitedavailability" in v or "onlineonly" in v:
        return StockStatus.IN_STOCK
    # Pre-order / back-order / pre-sale: not buyable now (owner's decision 2026-12-12).
    not_now = ("outofstock", "soldout", "discontinued", "preorder", "backorder", "presale")
    if any(word in v for word in not_now):
        return StockStatus.OUT_OF_STOCK
    return StockStatus.UNKNOWN


def _name(value) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or "")
    return str(value or "")


def _image(value) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl")
    return str(value) if value else None


def _strikethrough(offer: dict) -> int | None:
    specs = offer.get("priceSpecification")
    for spec in specs if isinstance(specs, list) else [specs]:
        if isinstance(spec, dict) and "strikethrough" in str(spec.get("priceType", "")).lower():
            return money_to_piasters(spec.get("price"))
    return None


def offers_from_product(product: dict, url: str | None = None) -> list[Offer]:
    """One Offer per schema.org Offer; currency must be EGP (or unspecified)."""
    raw_offers = product.get("offers") or []
    if isinstance(raw_offers, dict):
        if "AggregateOffer" in _types(raw_offers) and "offers" in raw_offers:
            raw_offers = raw_offers["offers"]
        else:
            raw_offers = [raw_offers]
    brand = _name(product.get("brand")) or None
    out: list[Offer] = []
    for o in raw_offers:
        if not isinstance(o, dict):
            continue
        currency = (o.get("priceCurrency") or "EGP").upper()
        if currency not in ("EGP", "LE", "E£"):
            continue
        price = money_to_piasters(o.get("price") or o.get("lowPrice"))
        if not price:
            continue
        out.append(
            Offer(
                url=url or o.get("url") or product.get("url"),
                title=_name(product.get("name")),
                seller_name=_name(o.get("seller")),
                price_piasters=price,
                was_price_piasters=_strikethrough(o),
                stock=stock_from_availability(o.get("availability")),
                image_url=_image(product.get("image")),
                brand=brand,
                model=str(product.get("model") or product.get("mpn") or "") or None,
            )
        )
    return out
