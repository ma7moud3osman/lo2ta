"""Price analytics: effective price, reference price, lowest-ever and the Deal Honesty Score
(spec §7.4). Pure functions over observations so they are easy to test and tune."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median

from lo2ta.core.models import PriceObservation, StockStatus

# Reference windows and the minimum history needed to trust them.
LONG_WINDOW = timedelta(days=90)
SHORT_WINDOW = timedelta(days=30)
LONG_MIN_DAYS = 7
SHORT_MIN_DAYS = 3
HIKE_WINDOW = timedelta(days=14)


def effective_price(obs: PriceObservation) -> int:
    """price + shipping − visible coupon (spec §7.4)."""
    return max(obs.price_piasters + (obs.shipping_piasters or 0) - (obs.coupon_piasters or 0), 1)


def daily_lows(observations: Sequence[PriceObservation]) -> dict[date, int]:
    """Lowest in-stock effective price per calendar day (UTC). Frequent re-checks on one day
    must not outweigh days checked once."""
    out: dict[date, int] = {}
    for o in observations:
        if o.stock == StockStatus.OUT_OF_STOCK:
            continue
        d = o.observed_at.date()
        p = effective_price(o)
        if d not in out or p < out[d]:
            out[d] = p
    return out


def reference_price(history: Sequence[PriceObservation], now: datetime) -> int | None:
    """Median of daily lows over 90 days (needs ≥7 days of data), else 30 days (≥3 days).
    The store's claimed "was" price is never used."""
    for window, min_days in ((LONG_WINDOW, LONG_MIN_DAYS), (SHORT_WINDOW, SHORT_MIN_DAYS)):
        cutoff = (now - window).date()
        days = {d: p for d, p in daily_lows(history).items() if d >= cutoff}
        if len(days) >= min_days:
            return int(median(days.values()))
    return None


def history_days(history: Sequence[PriceObservation]) -> int:
    return len(daily_lows(history))


@dataclass
class Honesty:
    score: int | None  # None = not enough history
    reference: int | None
    discount_pct: int | None  # current vs reference, positive = cheaper than usual
    reasons: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if self.score is None:
            return "no_history"
        if self.score >= 70:
            return "real"
        if self.score >= 40:
            return "doubtful"
        return "fake"


def honesty(
    current: PriceObservation,
    history: Sequence[PriceObservation],
    now: datetime,
    cheapest_other: int | None = None,
) -> Honesty:
    """Deal Honesty Score 0–100 for `current` given earlier observations of the same listing.

    Penalties (spec §7.4):
      1. claimed "was" price rarely/never actually observed;
      2. price raised shortly before the drop (pre-sale hike);
      3. claims a discount but is not below its usual price;
      4. not below the cheapest other store for the same confirmed product.
    """
    price = effective_price(current)
    ref = reference_price(history, now)
    if ref is None:
        reasons = []
        score = None
        if cheapest_other is not None and price >= cheapest_other:
            reasons.append("not_cheapest")
        return Honesty(score=score, reference=None, discount_pct=None, reasons=reasons)

    score = 100
    reasons: list[str] = []
    lows = daily_lows(history)
    cutoff = (now - LONG_WINDOW).date()
    recent = {d: p for d, p in lows.items() if d >= cutoff}

    was = current.was_price_piasters
    if was:
        seen_days = sum(1 for p in recent.values() if p >= was * 0.98)
        if seen_days == 0:
            score -= 40
            reasons.append("was_never_seen")
        elif seen_days < 3:
            score -= 25
            reasons.append("was_rarely_seen")

    hike_cutoff = (now - HIKE_WINDOW).date()
    hike = [p for d, p in lows.items() if d >= hike_cutoff]
    if hike and max(hike) > ref * 1.10 and price < max(hike):
        score -= 35
        reasons.append("pre_sale_hike")

    discount_pct = round((ref - price) * 100 / ref)
    if was and discount_pct <= 2:
        score -= 30
        reasons.append("not_below_usual")

    if cheapest_other is not None and price >= cheapest_other:
        score -= 20
        reasons.append("not_cheapest")

    return Honesty(
        score=max(0, min(100, score)), reference=ref, discount_pct=discount_pct, reasons=reasons
    )


def lowest(observations: Sequence[PriceObservation]) -> PriceObservation | None:
    in_stock = [o for o in observations if o.stock != StockStatus.OUT_OF_STOCK]
    return min(in_stock, key=effective_price, default=None)
