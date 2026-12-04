"""Cross-store product matching without AI (spec §7.3, §7.12).

- Electronics/appliances: brand + model is the key; storage, RAM, colour, condition and
  region/warranty are identity attributes — a conflict means "different product".
- Grocery: brand + size; prices compared per unit (kg / litre / piece).
- Fashion: no cross-store matching; each listing is its own product.
- Uncertain matches are asked: to the user who triggered them, or to the admin for discovery.
  Answers are stored (MatchFeedback) so the same question is never asked twice.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from lo2ta.core.i18n import t
from lo2ta.core.models import (
    Category,
    DealEvent,
    DealLevel,
    Listing,
    MatchFeedback,
    MatchStatus,
    Product,
    Role,
    User,
)

BRANDS = [
    "samsung",
    "apple",
    "xiaomi",
    "redmi",
    "poco",
    "oppo",
    "realme",
    "vivo",
    "honor",
    "huawei",
    "infinix",
    "tecno",
    "itel",
    "nokia",
    "motorola",
    "oneplus",
    "google",
    "lenovo",
    "hp",
    "dell",
    "asus",
    "acer",
    "msi",
    "lg",
    "sony",
    "tcl",
    "toshiba",
    "sharp",
    "philips",
    "panasonic",
    "tornado",
    "fresh",
    "zanussi",
    "ariston",
    "beko",
    "bosch",
    "kenwood",
    "braun",
    "black+decker",
    "white whale",
    "unionaire",
    "carrier",
    "midea",
    "gree",
    "haier",
    "hisense",
    "jbl",
    "anker",
    "baseus",
    "logitech",
    "canon",
    "nikon",
    "lenovo",
    "dyson",
    "tefal",
    "moulinex",
    "delonghi",
    "nescafe",
    "nestle",
    "juhayna",
    "almarai",
    "domty",
    "persil",
    "ariel",
    "pampers",
    "molto",
    "nike",
    "adidas",
    "puma",
    "defacto",
    "lc waikiki",
    "american eagle",
    "zara",
    "h&m",
]
# Model families that identify the brand when the title omits it (e.g. noon titles).
FAMILY_BRANDS = {
    "galaxy": "samsung",
    "iphone": "apple",
    "redmi": "xiaomi",
    "poco": "xiaomi",
    "pixel": "google",
    "realme": "realme",
    "oppo": "oppo",
    "vivo": "vivo",
    "honor": "honor",
    "infinix": "infinix",
    "tecno": "tecno",
}
COLORS = [
    "black",
    "white",
    "silver",
    "gold",
    "blue",
    "green",
    "red",
    "pink",
    "purple",
    "gray",
    "grey",
    "graphite",
    "olive",
    "yellow",
    "orange",
    "titanium",
    "navy",
    "beige",
    "brown",
    "lavender",
    "mint",
    "cream",
    "violet",
    "lilac",
    "cyan",
    "teal",
    "aqua",
    "turquoise",
    "coral",
    "rose",
    "bronze",
    "copper",
    "champagne",
    "ivory",
    "charcoal",
    "midnight",
    "starlight",
    "natural",
    "desert",
    "sage",
    "sand",
    "peach",
    "awesome graphite",
    "awesome pink",
    "awesome olive",
    "أسود",
    "أبيض",
    "فضي",
    "ذهبي",
    "أزرق",
    "أخضر",
    "أحمر",
    "وردي",
    "بنفسجي",
    "رمادي",
    "كحلي",
    "بيج",
    "بني",
    "برتقالي",
    "سماوي",
    "تركواز",
]
# RAM/storage as stores write them: "8GB(4+4)RAM", "8+8GB RAM", "(4+4/128)", "128GB/4GB",
# "8GB - 256GB", "4GB RAM 128GB". Extended ("virtual") RAM is ignored: physical RAM counts.
_GB = re.compile(r"(\d{1,4})\s?(gb|tb|جيجا)\b", re.I)
_RAM_EXT = re.compile(r"(\d{1,2})\s?gb\s?\(\s?(\d{1,2})\s?\+\s?\d{1,2}\s?\)", re.I)
_RAM_PLUS = re.compile(r"\b(\d{1,2})\s?\+\s?\d{1,2}\s?gb\s?(?:ram|رام)", re.I)
_RAM_PLUS_STORAGE = re.compile(r"\(\s?(\d{1,2})\s?(?:\+\s?\d{1,2}\s?)?/\s?(\d{2,4})\s?\)")
_RAM_WORD = re.compile(r"(\d{1,2})\s?gb\s*(?:ram|رام)|(?:ram|رام)\s*(\d{1,2})\s?gb(?!\s?/)", re.I)
_STORAGE_SIZES = {16, 32, 64, 128, 256, 512}
MAX_RAM_GB = 24
_MODEL_CODE = re.compile(r"\b([A-Z]{1,4}-?[A-Z]?\d{2,5}[A-Z]{0,3})\b")
_FAMILY = re.compile(
    r"\b(galaxy\s+(?:[a-z]\d{1,3}|s\d{2}|z\s?(?:fold|flip)\s?\d)(?:\s?(?:ultra|plus|\+|fe))?"
    r"|iphone\s?\d{1,2}(?:\s?(?:pro\s?max|pro|plus|mini|air|e))?"
    r"|redmi\s?(?:note\s?)?\d{1,2}[a-z]?(?:\s?(?:pro\s?max|pro\+?|plus|ultra|lite))?"
    r"|(?:poco|realme|oppo|vivo|honor|infinix|tecno)\s?[a-z]*\s?\d{1,3}[a-z]?"
    r"(?:\s?(?:pro\s?max|pro\+?|plus|max|ultra|lite|neo|prime|power|play)\b"
    r"|\s(?:s|x|i|c)(?![a-z0-9]))?"
    r"|pixel\s?\d{1,2}a?(?:\s?pro)?)",
    re.I,
)
_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s?(kg|كجم|كيلو|g|gm|جم|جرام|ml|مل|l|ltr|لتر)\b", re.I)
_PACK = re.compile(r"(\d+)\s?(?:x|×|pcs|pieces|قطعة|حبة)\b", re.I)


@dataclass
class Identity:
    brand: str | None = None
    model: str | None = None
    storage: str | None = None
    ram: str | None = None
    color: str | None = None
    condition: str | None = None  # "refurbished" | None (new)
    region: str | None = None  # "international" | "middle_east" | "local" | None
    unit_size: int | None = None  # grams / ml (x pack)
    unit: str | None = None  # "g" | "ml"
    extra: dict = field(default_factory=dict)

    def key(self) -> str | None:
        if not self.brand or not self.model:
            return None
        return "|".join([self.brand, self.model, self.storage or "", self.ram or ""])

    def attributes(self) -> dict:
        return {
            "storage": self.storage,
            "ram": self.ram,
            "color": self.color,
            "condition": self.condition,
            "region": self.region,
        }


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("‏", " ").split())


LOCAL_SIGNS = (
    "local version",
    "local warranty",
    "official warranty",
    "tax paid",
    "ضمان محلي",
    "ضمان الوكيل",
    "الضمان المحلي",
)


# Words that qualify a colour ("Midnight Black", "Titanium Silver", "Natural Titanium"):
# the plain colour wins when both appear.
WEAK_COLORS = {"midnight", "titanium", "natural", "desert", "starlight", "sand", "sage"}


def _color(low: str) -> str | None:
    found = []
    for c in COLORS:
        for m in re.finditer(rf"(?<![a-z\u0600-\u06ff]){re.escape(c)}(?![a-z\u0600-\u06ff])", low):
            found.append((m.start(), c.split()[-1]))
    if not found:
        return None
    found.sort()
    strong = [c for _, c in found if c not in WEAK_COLORS]
    color = (strong or [c for _, c in found])[-1]
    return "gray" if color == "grey" else color


def _memory(low: str) -> tuple[str | None, str | None]:
    """(ram, storage) from a normalised title."""
    ram = storage = None
    if m := _RAM_EXT.search(low):
        ram = m.group(2)
    elif m := _RAM_PLUS.search(low):
        ram = m.group(1)
    elif m := _RAM_PLUS_STORAGE.search(low):
        if int(m.group(1)) <= MAX_RAM_GB and int(m.group(2)) in _STORAGE_SIZES | {1024}:
            ram, storage = m.group(1), m.group(2)
    elif m := _RAM_WORD.search(low):
        ram = m.group(1) or m.group(2)
    for g in _GB.finditer(low):
        value, unit = int(g.group(1)), g.group(2).lower()
        if unit == "tb":
            storage = storage or f"{value}tb"
            continue
        if ram is not None and value == int(ram):
            continue
        if value >= 32:
            storage = storage or str(value)
        elif ram is None and value <= MAX_RAM_GB:
            ram = str(value)
    gb = lambda v: v if v is None or v.endswith("tb") else f"{v}gb"  # noqa: E731
    return gb(ram), gb(storage)


def extract_identity(title: str, brand_hint: str | None = None) -> Identity:
    low = _norm(title)
    ident = Identity()
    brand = _norm(brand_hint) if brand_hint and brand_hint.lower() != "generic" else None
    if not brand:
        brand = next(
            (b for b in BRANDS if re.search(rf"(?<![a-z]){re.escape(b)}(?![a-z])", low)), None
        )
    fam = _FAMILY.search(low)
    if not brand and fam:
        brand = next(
            (b for word, b in FAMILY_BRANDS.items() if fam.group(1).startswith(word)), None
        )
    if brand in ("redmi", "poco"):
        brand = "xiaomi"
    ident.brand = brand
    if fam:
        ident.model = re.sub(r"\s+", "", fam.group(1)).replace("+", "plus")
        ident.extra["model_text"] = " ".join(fam.group(1).split())
    else:
        code = _MODEL_CODE.search(title)
        if code:
            ident.model = code.group(1).lower().replace("-", "")
            ident.extra["model_text"] = code.group(1)
    ident.ram, ident.storage = _memory(low)
    if ident.model or ident.storage or ident.ram:  # colour only identifies devices
        ident.color = _color(low)
    refurbished = ("refurbished", "renewed", "used", "مستعمل", "مجدد")
    ident.condition = "refurbished" if any(w in low for w in refurbished) else "new"
    if "international" in low or "global version" in low:
        ident.region = "international"
    elif "middle east" in low:
        ident.region = "middle_east"
    elif any(w in low for w in LOCAL_SIGNS):
        ident.region = "local"
    # Weights/volumes are for groceries; "5G"/"4G" on a phone is the network, not grams.
    size = None
    if not (ident.storage or ident.ram):
        size = next(
            (m for m in _SIZE.finditer(low) if not re.fullmatch(r"[2-5]g", m.group(0))), None
        )
    if size:
        value = float(size.group(1).replace(",", "."))
        unit = size.group(2).lower()
        if unit in ("kg", "كجم", "كيلو"):
            ident.unit_size, ident.unit = round(value * 1000), "g"
        elif unit in ("l", "ltr", "لتر"):
            ident.unit_size, ident.unit = round(value * 1000), "ml"
        elif unit in ("ml", "مل"):
            ident.unit_size, ident.unit = round(value), "ml"
        else:
            ident.unit_size, ident.unit = round(value), "g"
        after = low[size.end() :]
        pack = re.match(r"\s*[x×]\s?(\d+)\b", after) or _PACK.search(low)
        if pack and ident.unit_size:
            ident.unit_size *= int(pack.group(1))
    return ident


def compare(a: Identity, b: Identity) -> str:
    """'same' | 'uncertain' | 'different'."""
    if not a.brand or not b.brand or a.brand != b.brand:
        return "different"
    if a.model and b.model:
        if a.model != b.model:
            return "different"
    elif a.unit_size and b.unit_size:
        if a.unit_size != b.unit_size or a.unit != b.unit:
            return "different"
        return "uncertain"  # same brand + size, product line unknown
    else:
        return "different"
    uncertain = False
    for attr in ("storage", "ram", "color", "condition"):
        va, vb = getattr(a, attr), getattr(b, attr)
        if va and vb and va != vb:
            return "different"
        if (va is None) != (vb is None) and attr in ("storage", "condition"):
            uncertain = True
    # International imports differ from the regional/official version (warranty, bands, SIM);
    # "Middle East" and "local/official" are the same devices here. Unknown region: no conflict.
    ra, rb = (_region_group(x.region) for x in (a, b))
    if ra and rb and ra != rb:
        return "different"
    return "uncertain" if uncertain else "same"


def _region_group(region: str | None) -> str | None:
    if region is None:
        return None
    return "international" if region == "international" else "regional"


def category_of(hint: str | None, title: str) -> Category | None:
    text = f"{hint or ''} {title}".lower()
    rules = [
        (
            Category.FASHION,
            (
                "fashion",
                "shoes",
                "clothing",
                "sneaker",
                "shirt",
                "dress",
                "ملابس",
                "حذاء",
                "jeans",
                "t-shirt",
                "abaya",
                "bag",
            ),
        ),
        (
            Category.GROCERY,
            (
                "grocer",
                "supermarket",
                "food",
                "beverage",
                "snack",
                "coffee",
                "detergent",
                "diaper",
                "بقالة",
                "سوبرماركت",
            ),
        ),
        (
            Category.APPLIANCES,
            (
                "appliance",
                "refrigerator",
                "fridge",
                "washing",
                "washer",
                "air condition",
                "microwave",
                "oven",
                "cooker",
                "heater",
                "vacuum",
                "dishwasher",
                "blender",
                "ثلاجة",
                "غسالة",
                "تكييف",
            ),
        ),
        (
            Category.ELECTRONICS,
            (
                "phone",
                "mobile",
                "tablet",
                "laptop",
                "computer",
                "electronic",
                "tv",
                "television",
                "headphone",
                "earbuds",
                "watch",
                "camera",
                "console",
                "موبايل",
                "لابتوب",
            ),
        ),
    ]
    for cat, words in rules:
        if any(w in text for w in words):
            return cat
    return None


def identity_for_product(product: Product) -> Identity:
    v = product.variant or {}
    return Identity(
        brand=product.brand,
        model=product.model,
        storage=v.get("storage"),
        ram=v.get("ram"),
        color=v.get("color"),
        condition=v.get("condition"),
        region=v.get("region"),
        unit_size=product.unit_size,
        unit=product.unit,
    )


def apply_identity(product: Product, ident: Identity, title: str, category) -> None:
    product.title = product.title or title[:500]
    product.brand = product.brand or ident.brand
    product.model = product.model or ident.model
    product.variant = {
        **{k: v for k, v in ident.attributes().items() if v},
        **(product.variant or {}),
    }
    product.unit_size = product.unit_size or ident.unit_size
    product.unit = product.unit or ident.unit
    product.category = product.category or category
    product.match_key = product.match_key or ident.key()


def _feedback(session: Session, listing_id: int, product_id: int) -> bool | None:
    fb = session.scalar(
        select(MatchFeedback).where(
            MatchFeedback.listing_id == listing_id, MatchFeedback.product_id == product_id
        )
    )
    return fb.same if fb else None


def attach_listing(
    session: Session,
    listing: Listing,
    *,
    brand_hint: str | None = None,
    category_hint: str | None = None,
    ask_chat: int | None = None,
    prefer_product_id: int | None = None,
) -> Product:
    """Give `listing` a product: an existing matching one, or a new one. Uncertain matches are
    linked with status UNCERTAIN and a question is queued (to `ask_chat` or the admin)."""
    if listing.product_id is not None:
        return listing.product
    ident = extract_identity(listing.title, brand_hint)
    category = category_of(category_hint, listing.title)
    candidates: list[Product] = []
    if category != Category.FASHION and ident.brand and (ident.model or ident.unit_size):
        if prefer_product_id:
            preferred = session.get(Product, prefer_product_id)
            if preferred is not None:
                candidates.append(preferred)
        q = select(Product).where(Product.brand == ident.brand)
        q = (
            q.where(Product.model == ident.model)
            if ident.model
            else q.where(Product.unit_size == ident.unit_size)
        )
        candidates += [p for p in session.scalars(q.limit(50)) if p not in candidates]
    best_uncertain = None
    for product in candidates:
        fb = _feedback(session, listing.id, product.id) if listing.id else None
        if fb is False:
            continue
        verdict = "same" if fb else compare(ident, identity_for_product(product))
        if verdict == "same":
            listing.product_id = product.id
            listing.match_status = MatchStatus.CONFIRMED if fb else MatchStatus.AUTO
            session.flush()
            return product
        if verdict == "uncertain" and best_uncertain is None:
            best_uncertain = product
    if best_uncertain is not None:
        listing.product_id = best_uncertain.id
        listing.match_status = MatchStatus.UNCERTAIN
        session.flush()
        ask_match(session, listing, best_uncertain, ask_chat)
        return best_uncertain
    product = Product(title="")
    apply_identity(product, ident, listing.title, category)
    session.add(product)
    session.flush()
    listing.product_id = product.id
    listing.match_status = MatchStatus.CONFIRMED
    session.flush()
    return product


def _same_variant(a: Listing, b: Listing) -> bool:
    ia, ib = extract_identity(a.title), extract_identity(b.title)
    return ia.key() == ib.key() and ia.attributes() == ib.attributes()


def ask_match(session: Session, listing: Listing, product: Product, chat_id: int | None) -> None:
    from lo2ta.hub.cards import enqueue

    # One question per product variant: if an identical variant is already waiting, wait too.
    if any(
        other.id != listing.id
        and other.match_status == MatchStatus.UNCERTAIN
        and _same_variant(other, listing)
        for other in product.listings
    ):
        return

    if chat_id is None:
        admin = session.scalar(
            select(User).where(User.role == Role.ADMIN, User.active.is_(True)).limit(1)
        )
        if admin is None:
            return
        chat_id, lang = admin.telegram_id, admin.language
    else:
        user = session.scalar(select(User).where(User.telegram_id == chat_id))
        lang = user.language if user else "ar"
    other = next((lst for lst in product.listings if lst.id != listing.id and lst.title), None)
    a = f"{other.title[:150]} ({other.site.name})" if other else product.title[:150]
    b = f"{listing.title[:150]} ({listing.site.name if listing.site else ''})"
    enqueue(
        session,
        chat_id,
        t("confirm_match", lang, a=a, b=b),
        [
            [
                {"text": t("btn_same", lang), "data": f"same:{listing.id}"},
                {"text": t("btn_different", lang), "data": f"diff:{listing.id}"},
            ]
        ],
    )


def record_match_answer(session: Session, user: User, listing_id: int, same: bool, now: datetime):
    from lo2ta.bot.logic import Reply

    listing = session.get(Listing, listing_id)
    if listing is None or listing.product_id is None:
        return []
    product_id = listing.product_id
    if _feedback(session, listing.id, product_id) is None:
        session.add(
            MatchFeedback(
                listing_id=listing.id,
                product_id=product_id,
                same=same,
                user_id=user.id,
                created_at=now,
            )
        )
    if same:
        listing.match_status = MatchStatus.CONFIRMED
        for other in list(listing.product.listings):
            if other.match_status == MatchStatus.UNCERTAIN and _same_variant(other, listing):
                other.match_status = MatchStatus.CONFIRMED
        from lo2ta.hub.deals import release_held

        release_held(session, listing, now)
    else:
        product = listing.product
        # Deals computed against the wrong product are not deals: drop the held ones.
        for ev in session.scalars(
            select(DealEvent).where(
                DealEvent.level == DealLevel.HELD,
                DealEvent.listing_id.in_([lst.id for lst in product.listings]),
            )
        ):
            session.delete(ev)
        # Rematch this listing and every waiting listing of the same variant (they were never
        # asked about separately, see ask_match).
        same_variant = [
            other
            for other in list(product.listings)
            if other.id != listing.id
            and other.match_status == MatchStatus.UNCERTAIN
            and _same_variant(other, listing)
        ]
        for lst in [listing, *same_variant]:
            if lst is not listing and _feedback(session, lst.id, product_id) is None:
                session.add(
                    MatchFeedback(
                        listing_id=lst.id,
                        product_id=product_id,
                        same=False,
                        user_id=user.id,
                        created_at=now,
                    )
                )
            lst.product_id = None
            lst.match_status = MatchStatus.CONFIRMED
            session.flush()
            attach_listing(session, lst)
    return [Reply(t("match_saved", user.language))]


# Bump when extraction/compare rules change: existing products and waiting questions are then
# re-decided with the new rules (see `run_due_jobs`). Admin answers always win.
MATCHING_VERSION = 2


def rematch_all(session: Session, now: datetime) -> dict:
    """Re-derive every product's identity from its title and re-check automatic and waiting
    matches. Clear cases are decided; only genuinely unclear ones keep waiting for an answer."""
    from lo2ta.hub.deals import release_held

    stats = {"products": 0, "decided_same": 0, "decided_different": 0, "still_unclear": 0}
    for product in session.scalars(select(Product).where(Product.title != "")):
        if category_of(None, product.title) == Category.FASHION:
            continue
        ident = extract_identity(product.title, product.brand)
        if ident.brand == product.brand and ident.model:
            product.model = ident.model
            product.variant = {k: v for k, v in ident.attributes().items() if v}
            product.match_key = ident.key()
            stats["products"] += 1
    session.flush()
    rows = session.scalars(
        select(Listing).where(
            Listing.product_id.is_not(None),
            Listing.match_status.in_([MatchStatus.AUTO, MatchStatus.UNCERTAIN]),
        )
    ).all()
    for listing in rows:
        product = listing.product
        if _feedback(session, listing.id, product.id) is not None:
            continue
        verdict = compare(extract_identity(listing.title), identity_for_product(product))
        if verdict == "same":
            if listing.match_status == MatchStatus.UNCERTAIN:
                listing.match_status = MatchStatus.AUTO
                release_held(session, listing, now)
                stats["decided_same"] += 1
        elif verdict == "different":
            for ev in session.scalars(
                select(DealEvent).where(
                    DealEvent.level == DealLevel.HELD, DealEvent.listing_id == listing.id
                )
            ):
                session.delete(ev)
            listing.product_id = None
            listing.match_status = MatchStatus.CONFIRMED
            session.flush()
            attach_listing(session, listing)
            stats["decided_different"] += 1
        elif listing.match_status == MatchStatus.UNCERTAIN:
            stats["still_unclear"] += 1
    return stats
