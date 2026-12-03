"""Amazon Egypt (amazon.eg). Plain HTTP works from a home connection; cloud IPs get walls."""

import re

from selectolax.lexbor import LexborHTMLParser

from lo2ta.adapters.base import Adapter, ParseError, money_to_piasters
from lo2ta.core.models import StockStatus
from lo2ta.core.schemas import Offer

_ASIN = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})")


def _text(tree, selector: str) -> str:
    node = tree.css_first(selector)
    return " ".join(node.text().split()) if node else ""


class AmazonEgAdapter(Adapter):
    name = "amazon_eg"
    display_name = "Amazon Egypt"
    domains = ("amazon.eg", "www.amazon.eg")
    base_url = "https://www.amazon.eg"
    needs_residential_ip = True
    marketplace = True
    block_markers = ("api-services-support@amazon.com", "/errors/validatecaptcha", "robot check")
    search_path = "/s?k={q}&language=en_AE"
    deal_pages = {
        "electronics": [
            "https://www.amazon.eg/s?i=electronics&rh=p_n_pct-off-with-tax%3A25-&language=en_AE",
        ],
        "appliances": [
            "https://www.amazon.eg/s?i=appliances&rh=p_n_pct-off-with-tax%3A25-&language=en_AE",
        ],
        "grocery": [
            "https://www.amazon.eg/s?i=grocery&rh=p_n_pct-off-with-tax%3A25-&language=en_AE",
        ],
        "fashion": [
            "https://www.amazon.eg/s?i=fashion&rh=p_n_pct-off-with-tax%3A40-&language=en_AE",
        ],
    }

    def canonical_url(self, url: str) -> str:
        m = _ASIN.search(url)
        return f"{self.base_url}/dp/{m.group(1)}" if m else super().canonical_url(url)

    def parse_product(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        tree = LexborHTMLParser(html)
        title = _text(tree, "#productTitle")
        price = None
        for sel in (
            "#corePrice_feature_div .priceToPay .a-offscreen",
            ".priceToPay .a-offscreen",
            "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
            "#corePrice_feature_div .a-price .a-offscreen",
            "#apex_desktop .a-price .a-offscreen",
        ):
            price = money_to_piasters(_text(tree, sel))
            if price:
                break
        if not price:
            m = re.search(r'"priceAmount":\s*([0-9.]+)', html)
            price = money_to_piasters(m.group(1)) if m else None
        if not title:
            raise ParseError("amazon: no product title")
        availability = _text(tree, "#availability").lower()
        if not price:
            # Listed but no buy-box price: currently unavailable.
            if "unavailable" in availability or "out of stock" in availability:
                return []
            raise ParseError("amazon: no price")
        was = money_to_piasters(
            _text(tree, ".basisPrice .a-offscreen") or _text(tree, ".a-text-price .a-offscreen")
        )
        seller = ""
        for sel in (
            "#merchantInfoFeature_feature_div .offer-display-feature-text-message",
            "#sellerProfileTriggerId",
            "#merchant-info a",
        ):
            seller = _text(tree, sel)
            if seller:
                break
        if "in stock" in availability or "left in stock" in availability:
            stock = StockStatus.IN_STOCK
        elif "unavailable" in availability or "out of stock" in availability:
            stock = StockStatus.OUT_OF_STOCK
        else:
            stock = StockStatus.UNKNOWN
        shipping = None
        m = re.search(r'data-csa-c-delivery-price="([^"]+)"', html)
        if m:
            shipping = 0 if m.group(1).strip().upper() == "FREE" else money_to_piasters(m.group(1))
        img = tree.css_first("#landingImage")
        return [
            Offer(
                url=self.canonical_url(url),
                title=title,
                seller_name=seller,
                first_party=seller.lower().startswith("amazon") if seller else None,
                price_piasters=price,
                was_price_piasters=was if was and was > price else None,
                stock=stock,
                shipping_piasters=shipping,
                image_url=img.attributes.get("data-old-hires") or img.attributes.get("src")
                if img
                else None,
                brand=_text(tree, "#bylineInfo").removeprefix("Visit the ").removesuffix(" Store")
                or None,
            )
        ]

    def parse_listing(self, html: str, url: str) -> list[Offer]:
        self.check_blocked(html)
        tree = LexborHTMLParser(html)
        offers: list[Offer] = []
        for card in tree.css('[data-component-type="s-search-result"]'):
            asin = card.attributes.get("data-asin")
            if not asin:
                continue
            price = money_to_piasters(_text(card, ".a-price:not(.a-text-price) .a-offscreen"))
            if not price:
                continue
            titles = [" ".join(h.text().split()) for h in card.css("h2")]
            title = max(titles, key=len) if titles else ""
            brand = titles[0] if len(titles) > 1 else None
            if brand and not title.lower().startswith(brand.lower()):
                title = f"{brand} {title}"
            was = money_to_piasters(_text(card, ".a-text-price .a-offscreen"))
            img = card.css_first("img.s-image")
            offers.append(
                Offer(
                    url=f"{self.base_url}/dp/{asin}",
                    title=title,
                    price_piasters=price,
                    was_price_piasters=was if was and was > price else None,
                    image_url=img.attributes.get("src") if img else None,
                    brand=brand,
                )
            )
        return offers
