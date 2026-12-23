# Search watches (متابعة بحث) — design

Approved by the owner 2026-12-08.

## Intent
Follow a whole kind of product (e.g. "every non-gaming wireless 75% mechanical keyboard"), not one
product, and get a message only when something in it is worth buying.

## Behaviour
- A search watch has: a name, one or more store search queries, rules on the title
  (groups of words where each group must match at least one word, plus excluded words), an
  optional maximum price, an optional minimum price (skips small generic items such as cheap
  mice in a large-mouse watch), and an owner.
- Every 12 hours (6 until 2026-12-23, more than the workers could finish) each active watch re-runs its queries silently on every store (same search
  tasks as the bot's search; no message about the search itself), one query every 3 minutes
  so stores are not hit in a burst. A store that fails is retried; the run's searches are
  closed after 11 hours.
- Each in-stock result that passes the title rules is sent to the owner when either:
  1. it is a real discount by its own price history (same honesty rules as deals: at least
     `DIGEST_MIN`% below usual with honesty ≥ `INSTANT_MIN_HONESTY`), or
  2. its price is at or below the watch's maximum price.
- The same offer is not sent again unless its price drops meaningfully (alert log, kind
  `search_watch`). At most 8 messages per watch per run; the rest follow on later runs.

## Approaches considered
1. **Specific products only** — simple, misses new products.
2. **Search watch only** — catches everything, no fixed list.
3. **Both (chosen)** — 20 concrete products were added to the watchlist now; search watches
   catch new products and deals across each whole category.

Creation: the owner chose that Claude creates and manages search watches on request; there is
no bot screen to create or edit them (2026-12-08).

## Message
Same look as the لقطة alert (image, short name, specs, price, store link, open-store / details /
watch buttons). Header «🔎 متابعة: {name}», and a reason line: the real-discount reason or
«أقل من حدك ({max})». Mockup approved 2026-12-08.

## First watches (owner's rules)
- كيبورد ميكانيكال لاسلكي — wireless, mechanical, ~75% (F-row + arrows, compact), not gaming;
  max 2,500 EGP.
- ماوس لاسلكي مريح — wireless, rechargeable, large ergonomic (MX Master class), not vertical,
  not gaming; max 2,500 EGP, min 600 EGP.
- إكسسوارات اللابتوب — USB-C docks, hubs, cables and adapters; real discounts only.
