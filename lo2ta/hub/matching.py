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
    "lime",
    "burgundy",
    "glacier",
    "ultramarine",
    "moonstone",
    "cobalt",
    "jade",
    "amber",
    "plum",
    "onyx",
    "obsidian",
    "porcelain",
    "blush",
    "denim",
    "frost",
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
_RAM_G_STORAGE = re.compile(r"\b(\d{1,2})\s?gb?\s?\+\s?(\d{2,4})\s?gb?\b", re.I)  # "8G+256G"
_RAM_PLUS_STORAGE = re.compile(r"\(\s?(\d{1,2})\s?(?:\+\s?\d{1,2}\s?)?/\s?(\d{2,4})\s?\)")
_RAM_WORD = re.compile(r"(\d{1,2})\s?gb?\s*(?:ram|رام)|(?:ram|رام)\s*(\d{1,2})\s?gb(?!\s?/)", re.I)
_STORAGE_SIZES = {16, 32, 64, 128, 256, 512}
MAX_RAM_GB = 24
_MODEL_CODE = re.compile(
    r"\b(\d{0,3}(?:[A-Z]{1,4}-)?[A-Z]{1,5}-?[A-Z]?\d{2,5}[A-Z0-9]{0,6}(?:-[A-Z0-9]{1,6})?)\b"
)
# Specs that look like model codes: HDR10, DDR5, USB3, IP68, R32/R410A gas, Apple chips...
_NOT_A_MODEL = re.compile(
    r"(?:hdr\d+|ddr\d|lpddr\d\w*|usb\d|ip\d\d|r\d{2,3}a?|wifi\d|ax\d+|a\d{2}|m\d|rtx\d+|gtx\d+"
    r"|\d+[a-z]?|webos\d+|wifi\d\w?|bt\d+|win\d+|\d+(?:mah|hz|mp|w|v|btu|l|kg|mm|cm|nm))",
    re.I,
)
_FAMILY = re.compile(
    r"\b(galaxy\s+tab\s+[a-z]\d{1,2}(?:\s?(?:fe\s?(?:\+|plus)|fe|ultra|plus|\+|lite))?"
    r"|galaxy\s+(?:watch|buds)\s?\d{1,2}(?:\s?(?:pro|ultra|classic|fe))?"
    r"|galaxy\s+(?:[a-z]\d{1,3}|s\d{2}|z\s?(?:fold|flip)\s?\d)(?:\s?(?:ultra|plus|\+|fe))?"
    r"|iphone\s?\d{1,2}(?:\s?(?:pro\s?max|pro|plus|mini|air|e))?"
    r"|redmi\s?(?:note\s?)?\d{1,2}[a-z]?(?:\s?note)?(?:\s?(?:pro\s?max|pro\+?|plus|ultra|lite))?"
    r"|(?:poco|realme|oppo|vivo|honor|infinix|tecno)\s?[a-z]*\s?\d{1,3}[a-z]?"
    r"(?:\s?(?:pro\s?max|pro\+?|plus|max|ultra|lite|neo|prime|power|play)\b"
    r"|\s(?:s|x|i|c)(?![a-z0-9]))?"
    r"|pixel\s?\d{1,2}a?(?:\s?pro)?)",
    re.I,
)


@dataclass
class Identity:
    brand: str | None = None
    model: str | None = None
    storage: str | None = None
    ram: str | None = None
    color: str | None = None
    condition: str | None = None  # "refurbished" | None (new)
    region: str | None = None  # "international" | "middle_east" | "local" | None
    network: str | None = None  # "5g" | "4g" (Galaxy A17 4G and 5G are different phones)
    sim: str | None = None  # "esim" (eSIM only) | "single" (one SIM, maybe + eSIM) | "dual"
    spec: str | None = None  # screen inches / horsepower: "55in", "1.5hp"
    unit_size: int | None = None  # grams / ml (x pack), or a count for unit "pc"
    grocery: dict | None = None  # see lo2ta.hub.grocery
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
            "network": self.network,
            "sim": self.sim,
            "spec": self.spec,
            "grocery": self.grocery,
        }


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("‏", " ").split())


# Accessories mention the phone they fit ("Case for Galaxy A56"), so they look like the phone.
# They never match a device; each accessory stays its own product.
ACCESSORY_WORDS = (
    "case",
    "cover",
    "protector",
    "tempered glass",
    "screen guard",
    "charger",
    "cable",
    "adapter",
    "holder",
    "wallet",
    "power bank",
    "powerbank",
    "stand",
    "mount",
    "skin",
    "lens film",
    "pouch",
    "glass",
    "screen guard",
    "snap on screen",
    "stylus",
    "s pen",
    "headphones",
    "earphones",
    "جراب",
    "اسكرينة",
    "سكرينة",
    "واقي",
    "شاحن",
    "كابل",
    "حافظة",
)
_INCLUDED = re.compile(
    r"(?:with|\+|includes?|including|مع)\s+(?:[a-z\u0600-\u06ff]+\s+){0,3}?(?:charger|case|cover|cable|شاحن|جراب)"
    r"|(?:charger|case|cable)\s+(?:included|in the box)",
    re.I,
)


def is_accessory(title: str) -> bool:
    # Free gifts don't make a phone an accessory: "... 256GB With Free Xiaomi Power Bank".
    low = re.sub(r"(?:\bwith|\+)\s+(?:a\s+)?free\b.*$", " ", _norm(title))
    low = _INCLUDED.sub(" ", low)
    low = re.sub(r"\b(?:built|designed|made|optimi[sz]ed)\s+for\b", " ", low)
    if re.match(r"(?:for|compatible with|لـ?\s)\s", low):
        return True
    # "... For Samsung Galaxy A56", "Compatible with iPhone 16", "متوافق مع هاتف Realme"
    fits = "|".join(re.escape(w) for w in (*BRANDS, *FAMILY_BRANDS))
    if re.search(
        rf"\b(?:for|compatible with|fits|متوافق مع)\s+(?:the\s+|هاتف\s+)?(?:{fits})\b", low
    ):
        return True
    return any(
        re.search(rf"(?<![a-z\u0600-\u06ff]){re.escape(w)}s?(?![a-z\u0600-\u06ff])", low)
        for w in ACCESSORY_WORDS
    )


def _is_bundle(low: str) -> bool:
    """ "TV ... + Samsung Galaxy A17": two products sold together are their own product."""
    if "bundle" in low or "باقة" in low:
        return True
    brands = "|".join(re.escape(b) for b in BRANDS)
    return re.search(rf"\s\+\s+(?:{brands})\b", low) is not None  # "+ Free ..." is a gift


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
WEAK_COLORS = {
    "midnight",
    "titanium",
    "natural",
    "desert",
    "starlight",
    "sand",
    "sage",
    "moonstone",
    "cobalt",
    "frost",
}
# Joined colour names ("Jetblack", "Icyblue", "Graygreen", "Silverblue") end in a base colour.
BASE_COLORS = (
    "black",
    "white",
    "blue",
    "green",
    "gray",
    "grey",
    "silver",
    "gold",
    "pink",
    "purple",
    "violet",
    "orange",
    "yellow",
)


def _color(low: str) -> str | None:
    base = "|".join(BASE_COLORS)
    # "Light Gray"/"LightGray" and "Gray" are different colours of the same phone.
    shaded = [
        (m.start(), m.group(1) + m.group(2).replace("grey", "gray"))
        for m in re.finditer(rf"\b(light|sky|ice|icy|dark)\s?({base})\b", low)
    ]
    if shaded:
        return shaded[-1][1]
    found = [(m.start(), m.group(2)) for m in re.finditer(rf"\b([a-z]{{2,}})({base})\b", low)]
    for c in COLORS:
        for m in re.finditer(rf"(?<![a-z\u0600-\u06ff]){re.escape(c)}(?![a-z\u0600-\u06ff])", low):
            found.append((m.start(), c.split()[-1]))
    if not found:
        return None
    found.sort()
    strong = [c for _, c in found if c not in WEAK_COLORS]
    color = (strong or [c for _, c in found])[-1]
    return "gray" if color == "grey" else color


_INCH = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)\s?(?:-\s?)?(?:inch(?:es)?|in\b|\"|”|بوصة)", re.I)
_HP = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s?(?:hp|حصان)\b", re.I)


def _spec(low: str) -> str | None:
    parts = []
    if m := _INCH.search(low):
        parts.append(f"{float(m.group(1)):g}in")
    if m := _HP.search(low):
        parts.append(f"{float(m.group(1)):g}hp")
    if m := re.search(r"\b(3[8-9]|4[0-9]|5[0-2])\s?mm\b", low):  # watch case size
        parts.append(f"{m.group(1)}mm")
    return " ".join(parts) or None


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
    elif (m := _RAM_G_STORAGE.search(low)) and int(m.group(2)) in _STORAGE_SIZES | {1024}:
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
    category = category_of(None, title)
    if category == Category.FASHION:
        return ident  # fashion is never matched across stores (sizes/colours per page)
    if category == Category.GROCERY:
        return _grocery_identity(ident, title, brand_hint)
    if is_accessory(title) or _is_bundle(low):
        ident.extra["accessory"] = True
        return ident  # no model: never matched to a device or another store's accessory
    if fam:
        ident.model = re.sub(r"\s+", "", fam.group(1)).replace("+", "plus")
        ident.model = re.sub(r"^redmi(\d+[a-z]?)note", r"redminote\1", ident.model)
        ident.extra["model_text"] = " ".join(fam.group(1).split())
    else:
        codes = [
            c
            for c in _MODEL_CODE.findall(title.upper())
            if not _NOT_A_MODEL.fullmatch(c.replace("-", ""))
        ]
        if codes:
            code = max(codes, key=len)  # the SKU-like one ("UA55M70HAUXEG" beats "M70")
            ident.model = code.lower().replace("-", "")
            ident.extra["model_text"] = code
    ident.ram, ident.storage = _memory(low)
    if ident.model or ident.storage or ident.ram:
        if re.search(r"\b5g\b", low):
            ident.network = "5g"
        elif re.search(r"\b(?:4g|lte)\b", low):
            ident.network = "4g"
        elif re.search(r"\bwi-?fi\b", low):  # tablets: Wi-Fi only vs cellular
            ident.network = "wifi"
        elif "watch" in (ident.model or "") and re.search(r"\b(?:gps|bluetooth|bt)\b", low):
            ident.network = "bt"  # watches: Bluetooth/GPS only vs LTE
        # eSIM only / one physical SIM (+ eSIM) / two physical SIMs are different versions.
        if re.search(r"\(?e-?sim\s*only\)?|\(esim\)", low):
            ident.sim = "esim"
        elif re.search(r"(?:nano|physical)\s*sim\s*(?:\+|&|and)\s*e-?sim|single[\s-]?sim", low):
            ident.sim = "single"
        elif re.search(r"dual[\s-]?sim", low):
            ident.sim = "dual"
    ident.spec = _spec(low)
    if ident.model or ident.storage or ident.ram:  # colour only identifies devices
        ident.color = _color(low)
    refurbished = ("refurbished", "renewed", "used", "مستعمل", "مجدد")
    ident.condition = "refurbished" if any(w in low for w in refurbished) else "new"
    if "international" in low or re.search(
        r"\b(?:global|us|usa|eu|uk|hk|japan|china|indian?)\s+version\b", low
    ):
        ident.region = "international"
    elif "middle east" in low:
        ident.region = "middle_east"
    elif any(w in low for w in LOCAL_SIGNS):
        ident.region = "local"
    # Uncategorised things without a model (oil, soap...) are compared like groceries.
    if not (ident.model or ident.storage or ident.ram):
        return _grocery_identity(ident, title, brand_hint)
    return ident


def _grocery_identity(ident: Identity, title: str, brand_hint: str | None) -> Identity:
    from lo2ta.hub import grocery

    hint = _norm(brand_hint) if brand_hint and brand_hint.lower() != "generic" else None
    ident.brand = hint or grocery.brand_guess(title) or ident.brand
    ident.color = None
    low = grocery.normalise(title)
    if _is_bundle(low) or re.search(
        rf"\s(?:\+|plus)\s+(?:free\s+)?{re.escape(ident.brand or '-')}\b", low
    ):
        return ident  # "620ml + Fairy Lemon 620ml": a bundle is its own product
    ident.unit_size, ident.unit = grocery.size_and_count(grocery.normalise(title))
    ident.grocery = grocery.grocery_attributes(title, ident.brand)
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
        if a.grocery and b.grocery:
            from lo2ta.hub.grocery import compare_grocery

            return compare_grocery(a.grocery, b.grocery)
        return "different"  # no evidence it is the same thing
    else:
        return "different"
    uncertain = False
    screen = any(re.match(r"(?:2[4-9]|[3-9]\d|1\d\d)(?:\.\d+)?in", x.spec or "") for x in (a, b))
    for attr in ("storage", "ram", "color", "condition", "network", "sim", "spec"):
        if screen and attr in ("storage", "ram"):  # a TV's memory doesn't identify the model
            continue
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


CATEGORY_WORDS: list[tuple[Category, tuple[str, ...]]] = [
    # Groceries first: "dishwasher tablets", "diaper pants" and "tea bags" are groceries.
    (
        Category.GROCERY,
        (
            "grocery",
            "groceries",
            "supermarket",
            "food",
            "beverage",
            "snack",
            "coffee",
            "nescafe",
            "tea",
            "teabags",
            "milk",
            "yogurt",
            "yoghurt",
            "juice",
            "cheese",
            "ghee",
            "rice",
            "pasta",
            "spaghetti",
            "noodles",
            "ramen",
            "sugar",
            "flour",
            "detergent",
            "softener",
            "diaper",
            "diapers",
            "pampers",
            "molfix",
            "wipes",
            "shampoo",
            "soap",
            "tissue",
            "tissues",
            "dishwashing",
            "washing up",
            "washing-up",
            "bleach",
            "toothpaste",
            "dishwasher tablets",
            "dishwasher salt",
            "cooking oil",
            "sunflower oil",
            "corn oil",
            "olive oil",
            "mixed oil",
            "soft drink",
            "mineral water",
            "biscuit",
            "biscuits",
            "chips",
            "بقالة",
            "سوبرماركت",
            "لبن",
            "شاي",
            "قهوة",
            "زيت",
            "أرز",
            "مكرونة",
            "مسحوق",
            "حفاضات",
        ),
    ),
    (
        Category.FASHION,
        (
            "fashion",
            "clothing",
            "apparel",
            "footwear",
            "shoe",
            "shoes",
            "sneaker",
            "sneakers",
            "trainer",
            "trainers",
            "boot",
            "boots",
            "sandal",
            "sandals",
            "slipper",
            "slippers",
            "flip flops",
            "t-shirt",
            "tshirt",
            "t-shirts",
            "shirt",
            "shirts",
            "polo",
            "jeans",
            "pants",
            "trousers",
            "chino",
            "chinos",
            "shorts",
            "hoodie",
            "hoody",
            "hoodies",
            "sweatshirt",
            "sweatpants",
            "joggers",
            "jacket",
            "coat",
            "dress",
            "skirt",
            "blouse",
            "abaya",
            "hijab",
            "scarf",
            "socks",
            "underwear",
            "boxer",
            "pajama",
            "pyjama",
            "handbag",
            "backpack",
            "ملابس",
            "حذاء",
            "قميص",
            "بنطلون",
            "فستان",
            "عباية",
            "تيشيرت",
            "جاكيت",
            "شنطة",
        ),
    ),
    (
        Category.APPLIANCES,
        (
            "appliance",
            "appliances",
            "refrigerator",
            "fridge",
            "freezer",
            "washing machine",
            "washer",
            "dryer",
            "air conditioner",
            "conditioner",
            "microwave",
            "oven",
            "cooker",
            "heater",
            "vacuum",
            "dishwasher",
            "blender",
            "mixer",
            "kettle",
            "iron",
            "fan",
            "ثلاجة",
            "غسالة",
            "تكييف",
            "بوتاجاز",
            "سخان",
        ),
    ),
    (
        Category.ELECTRONICS,
        (
            "phone",
            "smartphone",
            "mobile",
            "tablet",
            "laptop",
            "computer",
            "electronics",
            "tv",
            "television",
            "headphone",
            "headphones",
            "earbuds",
            "watch",
            "smartwatch",
            "camera",
            "console",
            "موبايل",
            "لابتوب",
            "تلفزيون",
        ),
    ),
]


def category_of(hint: str | None, title: str) -> Category | None:
    text = _norm(f"{hint or ''} {title}")
    for cat, words in CATEGORY_WORDS:
        if any(
            re.search(rf"(?<![a-z\u0600-\u06ff]){re.escape(w)}(?![a-z\u0600-\u06ff])", text)
            for w in words
        ):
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
        network=v.get("network"),
        sim=v.get("sim"),
        spec=v.get("spec"),
        grocery=v.get("grocery"),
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
MATCHING_VERSION = 4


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
        elif ident.grocery and not product.model:
            product.brand = ident.brand
            product.unit_size, product.unit = ident.unit_size, ident.unit
            product.variant = {k: v for k, v in ident.attributes().items() if v}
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
