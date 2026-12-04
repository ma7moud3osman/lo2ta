"""Grocery identity (spec §7.3): brand + total size or count + what kind of product it is.

Two grocery listings are the same product only when brand, total size (or item count) and
diaper size agree, no trait conflicts (full-cream vs skimmed milk, chicken vs beef noodles, gel vs
powder detergent, green vs black tea...), and most of the shorter title's words appear in the
longer one. Anything else is a different product: groceries never need a question.
"""

import re
import unicodedata

SIZE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s?(kgs?|كجم|كيلو|gms?|grams?|gr|g|جم|جرام|ml|مل|litres?|liters?|ltr|l|لتر)\b",
    re.I,
)
# "4 x 1 Liter", "8x3.5G", "130gx5", "Pack of 3", "6 Pack", "12 pieces", "x 6"
_N_X_SIZE = re.compile(r"\b(\d{1,3})\s?[x×*]\s?$")
_SIZE_X_N = re.compile(r"^\s?[x×*]\s?(\d{1,3})\b")
_PACK = re.compile(
    r"\b(?:pack|set|box|case)\s+of\s+(\d{1,3})\b|\b(\d{1,3})\s?-?\s?(?:value\s+)?(?:pack|packs|pieces|pcs|units|bottles|cans)\b"
    r"|\b(\d{1,3})\s?(?:قطعة|حبة|عبوة)",
    re.I,
)
# Products sold by the piece: the count identifies them ("25 teabags", "70 diapers").
_COUNT = re.compile(
    r"(?<!in-)(?<!in )\b(\d{1,4})\s?(?:enveloped\s+)?(?:tea\s?bags?|teabags?|bags|sachets?|sticks?"
    r"|tablets?|capsules?|pods?"
    r"|baby\s+diapers|diapers?|wipes|rolls|count|units)\b",
    re.I,
)
_DIAPER_SIZE = re.compile(r"\bsize\s?(\d{1,2}\+?)", re.I)

# Mutually exclusive values: two listings with different values in one group differ.
TRAITS: dict[str, dict[str, tuple[str, ...]]] = {
    "kind": {
        "milk": ("milk", "لبن", "حليب"),
        "yogurt": ("yogurt", "yoghurt", "yogo", "laban", "زبادي"),
        "juice": ("juice", "عصير"),
        "tea": ("tea", "teabags", "شاي"),
        "coffee": ("coffee", "nescafe", "cappuccino", "latte", "قهوة"),
        "oil": ("oil", "زيت"),
        "ghee": ("ghee", "سمن"),
        "cheese": ("cheese", "جبنة", "جبن"),
        "rice": ("rice", "أرز", "رز"),
        "pasta": ("pasta", "spaghetti", "penne", "macaroni", "fusilli", "مكرونة"),
        "noodles": ("noodles", "noodle", "ramen", "indomie"),
        "detergent": ("detergent", "مسحوق"),
        "dish": (
            "washing up",
            "washing-up",
            "dishwashing",
            "dish wash",
            "dishwasher",
            "صابون أطباق",
        ),
        "diaper": ("diaper", "diapers", "pants", "حفاض", "حفاضات"),
        "soft drink": ("soft drink", "cola", "pepsi", "7up", "mirinda", "sprite", "fanta"),
        "spread": ("spread",),
        "water": ("mineral water", "drinking water", "مياه"),
    },
    "fat": {
        "full": ("full cream", "full fat", "whole", "كامل الدسم"),
        "skim": ("skimmed", "skim", "fat free", "خالي الدسم"),
        "low": ("half fat", "low fat", "semi skimmed", "light", "lite", "قليل الدسم"),
    },
    "sugar": {"reduced": ("less sugar", "low sugar", "no sugar", "sugar free", "zero", "diet")},
    "flavour": {
        w: (w,)
        for w in (
            "chocolate",
            "strawberry",
            "vanilla",
            "banana",
            "mango",
            "peach",
            "mint",
            "lemon",
            "lime",
            "apple",
            "orange",
            "berries",
            "berry",
            "raspberry",
            "hibiscus",
            "anise",
            "chamomile",
            "cinnamon",
            "ginger",
            "jasmine",
            "lavender",
            "rose",
            "citrus",
            "honey",
            "caramel",
            "hazelnut",
            "coconut",
            "pineapple",
            "guava",
            "grape",
            "cherry",
            "chicken",
            "beef",
            "meat",
            "vegetable",
            "shrimp",
            "curry",
            "carbonara",
            "bbq",
            "twist",
        )
    }
    | {"plain": ("pure", "plain")},
    "tea": {"black": ("black tea",), "green": ("green tea",), "herbal": ("herbal",)},
    "range": {"classic": ("classic",), "gold": ("gold",), "decaf": ("decaf",)},
    "form": {
        "gel": ("gel",),
        "powder": ("powder",),
        "liquid": ("liquid",),
        "tablets": ("tablets",),
        "capsules": ("capsules", "pods"),
    },
    "machine": {
        "automatic": ("automatic", "front load"),
        "top": ("top load",),
        "hand": ("hand wash", "manual", "low foam"),
    },
    "garment": {
        "color": ("color", "colour"),
        "dark": ("black & dark", "dark"),
        "white": ("white",),
    },
    "oiltype": {
        w: (w,)
        for w in ("sunflower", "corn", "olive", "mixed", "soya", "soybean", "canola", "palm")
    },
    "rice": {"basmati": ("basmati",), "egyptian": ("egyptian",), "brown": ("brown rice",)},
    "mix": {"2in1": ("2-in-1", "2 in 1", "2in1"), "3in1": ("3-in-1", "3 in 1", "3in1")},
    "shade": {"white": ("white",), "yellow": ("yellow",)},
    "line": {
        "baby dry": ("baby dry", "baby-dry"),
        "premium care": ("premium care",),
        "extra care": ("extra care",),
    },
}
_STOP = {
    "with",
    "for",
    "and",
    "the",
    "pack",
    "packs",
    "size",
    "new",
    "offer",
    "save",
    "online",
    "exclusive",
    "each",
    "piece",
    "pieces",
    "pcs",
    "bottle",
    "bottles",
    "carton",
    "jar",
    "box",
    "bag",
    "bags",
    "pouch",
    "can",
    "cans",
    "tin",
    "value",
    "family",
    "mega",
    "jumbo",
    "case",
    "units",
    "made",
    "from",
    "contains",
    "natural",
    "fresh",
    "rich",
    "taste",
    "best",
    "quality",
    "liter",
    "litre",
    "liters",
    "litres",
    "ltr",
    "kgs",
    "gms",
    "gram",
    "grams",
    "plastic",
    "may",
    "vary",
    "per",
    "only",
    "free",
    "baby",
}
_BRAND_PREFIXES = {"el", "al", "abu", "abou", "the", "dr", "mr"}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().replace("’", "'").split())


def brand_guess(title: str) -> str | None:
    """Grocery titles start with the brand ("Juhayna ...", "El Arosa ...", "D'amore ...")."""
    words = re.findall(r"[a-z][a-z'&]*|[؀-ۿ]+", normalise(title))
    if not words:
        return None
    brand = words[0]
    if brand in _BRAND_PREFIXES and len(words) > 1:
        brand = f"{brand} {words[1]}"
    return brand if len(brand) >= 2 else None


def _has(low: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z؀-ۿ]){re.escape(phrase)}(?![a-z؀-ۿ])", low) is not None


def traits(low: str) -> dict[str, list[str]]:
    found = {}
    for group, values in TRAITS.items():
        hit = sorted(v for v, phrases in values.items() if any(_has(low, p) for p in phrases))
        if hit:
            found[group] = hit
    return found


def size_and_count(low: str) -> tuple[int | None, str | None]:
    """Total size in g/ml, or the item count ("pc") for things sold by the piece."""
    low = re.sub(r"\b\d\s?-?\s?in\s?-?\s?\d\b", " ", low)  # "All-in-1 Pods" is not 1 pod
    multiplier = 1
    if m := _PACK.search(low):
        multiplier = int(next(g for g in m.groups() if g))
    if m := _COUNT.search(low):
        return int(m.group(1)) * multiplier, "pc"
    size = next((m for m in SIZE.finditer(low) if not re.fullmatch(r"[2-5]g", m.group(0))), None)
    if size is None:
        return None, None
    value = float(size.group(1).replace(",", "."))
    unit = size.group(2).lower()
    if unit in ("kg", "kgs", "كجم", "كيلو"):
        total, unit = value * 1000, "g"
    elif unit in ("l", "ltr", "liter", "liters", "litre", "litres", "لتر"):
        total, unit = value * 1000, "ml"
    elif unit in ("ml", "مل"):
        total, unit = value, "ml"
    else:
        total, unit = value, "g"
    before = low[: size.start()]
    if m := _N_X_SIZE.search(before):
        total *= int(m.group(1))  # "4 x 1 Liter", "6 x 1 liter", "8x3.5g"
        if multiplier not in (1, int(m.group(1))):
            total *= multiplier  # "2 Value Pack (6 x 1 Liter)"
    elif m := _SIZE_X_N.match(low[size.end() :]):
        total *= int(m.group(1))  # "130g x 5"
    else:
        total *= multiplier
    return round(total), unit


# Words that describe the kind of product, not its line ("Dettol *Cool* Soap Bar").
_GENERIC = {
    phrase
    for values in TRAITS.values()
    for phrases in values.values()
    for phrase in phrases
    if " " not in phrase and phrase not in ("yellow", "white")
} | {
    "soap",
    "bar",
    "bars",
    "bath",
    "bathing",
    "hand",
    "wash",
    "handwash",
    "laundry",
    "jar",
    "instant",
    "flavor",
    "flavour",
    "flavored",
    "flavoured",
    "scent",
    "fragrance",
    "korean",
    "spicy",
    "hot",
    "cleaner",
    "floor",
    "anti",
    "bacterial",
    "antibacterial",
    "dishwasher",
    "drink",
    "drinks",
    "pet",
    "multipack",
    "edge",
    "ultra",
    "set",
    "plain",
    "granules",
    "roast",
    "medium",
    "cup",
    "mug",
    "sachet",
    "sachets",
    "carbonated",
    "infuse",
    "selection",
    "label",
    "yellow",
    "spices",
    "washloads",
    "washload",
    "mainstream",
    "spice",
    "pure",
    "offer",
    "egp",
    "piece",
    "single",
    "units",
}


_TOKEN = re.compile(r"[a-z\u0600-\u06ff]{3,}|\b\d+x\b")  # words, and "3x" (Buldak 3X Spicy)


def line_words(low: str, brand: str | None) -> list[str]:
    """The product line: first two distinctive words after the brand ("Re-Energize", "Gold")."""
    skip = set(_STOP) | _GENERIC | set((brand or "").split())
    words = [w for w in _TOKEN.findall(low) if w not in skip]
    return words[:2]


def signature(low: str, brand: str | None) -> list[str]:
    skip = set(_STOP) | set((brand or "").split())
    words = re.findall(r"[a-z؀-ۿ]{3,}", low)
    return sorted({w for w in words if w not in skip})


def grocery_attributes(title: str, brand: str | None) -> dict:
    low = normalise(title)
    attrs = {
        "traits": traits(low),
        "words": signature(low, brand),
        "line": line_words(low, brand),
    }
    if sizes := _DIAPER_SIZE.findall(low):
        attrs["size"] = "+".join(dict.fromkeys(sizes))  # "4+5" for a two-size pack
    return attrs


def compare_grocery(a: dict, b: dict) -> str:
    if a.get("size") and b.get("size") and a["size"] != b["size"]:
        return "different"
    ta, tb = a.get("traits", {}), b.get("traits", {})
    for group in set(ta) & set(tb):
        va, vb = set(ta[group]), set(tb[group])
        # Flavours and ranges must be exactly the same ("chicken" vs "chicken carbonara",
        # "Gold" vs "Gold Classic" differ).
        if (group in ("flavour", "range") and va != vb) or not va & vb:
            return "different"
    wa, wb = set(a.get("words", [])), set(b.get("words", []))
    if not wa or not wb:
        return "different"
    # Each title's product line must appear in the other ("Dettol Cool" vs "Dettol Original").
    if not set(a.get("line", [])) <= wb or not set(b.get("line", [])) <= wa:
        return "different"
    overlap = len(wa & wb) / min(len(wa), len(wb))
    return "same" if overlap >= 0.5 else "different"
