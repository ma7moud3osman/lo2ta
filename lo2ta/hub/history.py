"""Price history summary and «buy now or wait» advice (plan phase 5)."""

from datetime import date, datetime, timedelta
from statistics import median

from sqlalchemy.orm import Session

from lo2ta.core.i18n import SEASONS, fmt_price, t
from lo2ta.core.models import Category, Product, User
from lo2ta.core.pricing import daily_lows
from lo2ta.hub.cards import history, product_rows, product_title

# Approximate start dates of Egyptian sale seasons (Ramadan follows the lunar calendar).
RAMADAN_STARTS = [date(2027, 2, 8), date(2028, 1, 28), date(2029, 1, 16), date(2030, 1, 5)]
SEASON_CATEGORIES = {Category.ELECTRONICS, Category.APPLIANCES, Category.FASHION, None}
WAIT_WINDOW_DAYS = 30


def _white_friday(year: int) -> date:
    d = date(year, 11, 30)
    while d.weekday() != 4:  # last Friday of November
        d -= timedelta(days=1)
    return d


def upcoming_season(today: date, category: Category | None) -> tuple[str, int] | None:
    candidates = []
    for year in (today.year, today.year + 1):
        candidates.append(("white_friday", _white_friday(year) - timedelta(days=7)))
        candidates.append(("eleven_eleven", date(year, 11, 11)))
        candidates.append(("back_to_school", date(year, 9, 1)))
    if category in (Category.GROCERY, Category.FASHION, None):
        candidates += [("ramadan", d - timedelta(days=10)) for d in RAMADAN_STARTS]
    if category not in SEASON_CATEGORIES and category != Category.GROCERY:
        return None
    future = [
        (name, (d - today).days)
        for name, d in candidates
        if 0 < (d - today).days <= WAIT_WINDOW_DAYS
    ]
    return min(future, key=lambda x: x[1]) if future else None


def advice(
    product: Product, current: int | None, lows: dict[date, int], today: date, lang: str
) -> str:
    if current is None or len(lows) < 3:
        return t("advice_neutral", lang)
    window = [p for d, p in lows.items() if (today - d).days <= 90]
    floor = min(window)
    usual = median(window)
    if current <= floor * 1.03:
        return t("advice_buy", lang)
    if current > usual * 1.10:
        return t("advice_wait_high", lang, pct=round((current - usual) * 100 / usual))
    season = upcoming_season(today, product.category)
    if season:
        name, days = season
        return t("advice_wait_season", lang, season=SEASONS[name][lang], days=days)
    return t("advice_neutral", lang)


def summary_lines(session: Session, product: Product, lang: str, now: datetime) -> list[str]:
    lows: dict[date, int] = {}
    for listing in product.listings:
        for d, p in daily_lows(history(session, listing.id)).items():
            lows[d] = min(p, lows.get(d, p))
    rows = product_rows(session, product, now)
    current = rows[0].price if rows else None
    lines = [f"📈 {product_title(product)[:200]}", ""]
    for days in (30, 90):
        window = [p for d, p in lows.items() if (now.date() - d).days <= days]
        if window:
            label = f"{days} {'يومًا' if lang == 'ar' else 'days'}"
            lines.append(
                f"{label}: {fmt_price(min(window), lang)} – {fmt_price(max(window), lang)}"
                f" · {'المتوسط' if lang == 'ar' else 'median'} "
                f"{fmt_price(int(median(window)), lang)}"
            )
    if current is not None:
        lines.append(f"{'الآن' if lang == 'ar' else 'Now'}: {fmt_price(current, lang)}")
    lines.append(t("buy_or_wait", lang, advice=advice(product, current, lows, now.date(), lang)))
    return lines


def history_reply(session: Session, user: User, product_id: int, now: datetime):
    from lo2ta.bot.logic import Reply
    from lo2ta.hub.dashboard import product_url

    product = session.get(Product, product_id)
    if product is None:
        return []
    lines = summary_lines(session, product, user.language, now)
    url = product_url(user, product.id, now)
    buttons = [[{"text": t("btn_history", user.language), "url": url}]] if url else None
    return [Reply("\n".join(lines), buttons)]
