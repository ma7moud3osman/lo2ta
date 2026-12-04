"""How products look in Telegram: a short name, specs on their own, store links, the image.

Messages built here use Telegram HTML; every value that comes from a store is escaped.
"""

import html
import re
from datetime import datetime

from lo2ta.core.i18n import t
from lo2ta.hub.matching import extract_identity

AR_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)  # fmt: skip
_CUT = re.compile(r"\s*(?:,|\||\(|\[|\s[-–—]\s?|\s/\s|:)")
NAME_MAX = 60


def esc(text: str | None) -> str:
    return html.escape(text or "", quote=False)


def link(url: str, text: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{esc(text)}</a>'


def visible_length(text: str) -> int:
    """Length Telegram counts for an HTML caption (tags removed, entities decoded)."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def fmt_date(when: datetime, lang: str) -> str:
    if lang == "ar":
        return f"{when.day} {AR_MONTHS[when.month - 1]}"
    return when.strftime("%-d %b")


def _tidy(words: str) -> str:
    """'XIAOMI REDMI Note 17' -> 'Xiaomi Redmi Note 17' (short codes like LG, SSD stay)."""
    return " ".join(w.capitalize() if w.isupper() and len(w) > 3 else w for w in words.split())


def display_name(title: str, brand: str | None = None) -> str:
    """Brand + model for devices ("Samsung Galaxy A56"); the title's first phrase otherwise."""
    ident = extract_identity(title, brand)
    model_text = ident.extra.get("model_text")
    if model_text and ident.brand and not ident.grocery:
        pattern = r"\s*".join(re.escape(w) for w in model_text.split())
        found = re.search(pattern, title, re.I)
        model = _tidy(found.group(0)) if found else model_text.title()
        if model.lower().startswith(ident.brand):
            return model
        own = re.search(re.escape(ident.brand), title, re.I)
        brand_txt = own.group(0) if own and not own.group(0).islower() else ident.brand.title()
        return f"{_tidy(brand_txt)} {model}"
    name = _CUT.split(title.strip(), maxsplit=1)[0].strip() or title.strip()
    if len(name) > NAME_MAX:
        name = name[:NAME_MAX].rsplit(" ", 1)[0] + "…"
    name = _tidy(name)
    return name[:1].upper() + name[1:]


def _amount(value: int, unit: str, lang: str) -> str:
    if unit == "g" and value >= 1000:
        return f"{value / 1000:g} {t('unit_kg', lang)}"
    if unit == "ml" and value >= 1000:
        return f"{value / 1000:g} {t('unit_l', lang)}"
    return f"{value:g} {t(f'unit_{unit}', lang)}"


def _size(spec: str, lang: str) -> str:
    parts = []
    for part in spec.split():
        m = re.fullmatch(r"([\d.]+)(in|hp|mm)", part)
        if m:
            parts.append(f"{m.group(1)} {t(f'unit_{m.group(2)}', lang)}")
    return " · ".join(parts)


def spec_items(title: str, brand: str | None, lang: str) -> list[tuple[str, str]]:
    """(label, value) pairs worth showing, in reading order."""
    i = extract_identity(title, brand)
    items: list[tuple[str, str]] = []
    if i.ram:
        items.append((t("spec_ram", lang), i.ram.upper()))
    if i.storage:
        items.append((t("spec_storage", lang), i.storage.upper()))
    if i.color:
        color = re.sub(r"^(light|dark|sky|ice|icy)", r"\1 ", i.color).title()
        items.append((t("spec_color", lang), color))
    if i.network:
        network = {"5g": "5G", "4g": "4G", "wifi": "Wi-Fi", "bt": "Bluetooth"}[i.network]
        items.append((t("spec_network", lang), network))
    if i.sim:
        items.append((t("spec_sim", lang), t(f"sim_{i.sim}", lang)))
    if i.spec:
        items.append((t("spec_size", lang), _size(i.spec, lang)))
    if i.region:
        items.append((t("spec_version", lang), t(f"region_{i.region}", lang)))
    if i.condition == "refurbished":
        items.append((t("spec_condition", lang), t("cond_refurbished", lang)))
    if i.grocery and i.unit_size and i.unit:
        label = {"g": "spec_weight", "ml": "spec_volume", "pc": "spec_count"}[i.unit]
        items.append((t(label, lang), _amount(i.unit_size, i.unit, lang)))
    if i.grocery and i.grocery.get("size"):
        items.append((t("spec_size", lang), i.grocery["size"]))
    return items


def spec_line(title: str, brand: str | None, lang: str) -> str:
    """Compact one-line specs for lists: '8GB · 256GB · Graphite · 5G'."""
    skip = {t("spec_version", lang), t("spec_sim", lang), t("spec_condition", lang)}
    return " · ".join(value for label, value in spec_items(title, brand, lang) if label not in skip)


def spec_block(title: str, brand: str | None, lang: str) -> list[str]:
    """Card specs: two 'label: value' pairs per line."""
    pairs = [f"{esc(label)}: {esc(value)}" for label, value in spec_items(title, brand, lang)]
    return [" · ".join(pairs[k : k + 2]) for k in range(0, len(pairs), 2)]
