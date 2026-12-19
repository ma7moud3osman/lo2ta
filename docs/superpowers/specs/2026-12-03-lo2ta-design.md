# Lo2ta (لقطة) — Design

Date: 2026-12-03 · Status: draft for owner approval

## 1. Intent

A personal price-intelligence tool for the Egyptian e-commerce market. It:

- collects prices and offers from Egyptian online stores — the big ones and the small or little-known ones;
- tells **real** discounts apart from fake ones (a price inflated before a "sale", or a "was" price that never really existed);
- catches **لقطات**: big real discounts, a store far cheaper than every other store, and obvious pricing errors;
- tracks products the user plans to buy, keeps their price history, and alerts when a target price is reached.

**Why:** in Egyptian stores the "before discount" price can't be trusted, and checking many stores by hand is slow. The owner wants to buy at the truly best moment and price.

## 2. Users & scope

- **Who:** the owner plus a small circle of family and friends. Each person has their own watchlist and target prices. Deal discovery (instant alerts) is shared by everyone.
- **Later:** it may grow into a public product. Do not over-build for that now, but avoid decisions that block it (e.g. keep a `user_id` on all personal data).
- **Categories, all four from the start:**
  - electronics and mobiles;
  - home appliances;
  - supermarket and daily goods;
  - fashion and shoes.

## 3. Goals

1. Add a product by **name or link** through the Telegram bot. The bot returns prices from every known store, sorted cheapest first, each with the effective price, a discount-honesty score and the lowest price ever seen.
2. Keep a **price history** per listing, viewable as a chart for any chosen period.
3. Accept a **target price** per watched product and alert as soon as it is reached on any store.
4. **Discover deals on its own** in the four categories:
   - instant alerts for strong deals only;
   - ~~one daily digest for the remaining good deals~~ — removed 2026-12-07: every deal, smaller ones and third-party ones included, is sent the moment it is found; there is no daily digest.
5. Grow the store list automatically. Discovering new Egyptian stores is part of the system, not a one-off manual list.

## 4. Non-goals (for now)

- No public website or app store presence.
- No buying on the user's behalf. No affiliate links or revenue.
- No crawling of full store catalogs. Deal discovery scans deals, offers and category pages for the four categories only.
- No mobile app. Telegram plus a web dashboard cover it.
- No reliance on AI in the core flow (see §7).

## 5. Anti-goals — failure even if it "works"

- **It costs money.** Every component must be **100% free**: hosting, database, AI, notifications, domain. This is a hard constraint.
- **It cries wolf.** A fake discount flagged as a لقطة, or a flood of alerts. One false "لقطة" costs more trust than one missed deal.
- **It gets the owner's home connection banned** from Amazon or Noon by hitting them too hard.
- **It merges two different products** (e.g. international vs local warranty, 128 vs 256 GB) and shows a misleading "cheaper elsewhere".

## 6. Approaches considered

| Approach | Trade-off |
|---|---|
| **A. Python everywhere** (chosen) | One language for workers, bot and dashboard. Python has the strongest scraping and analysis tools. The same worker code runs unchanged in all three places. Downside: the dashboard is simple, not a full admin panel. |
| B. Laravel + Filament hub, Python workers | Rich admin panel in tools the owner knows, but two stacks to maintain, and PHP is weak at headless-browser scraping. |
| C. TypeScript everywhere | Strong anti-blocking crawler libraries, but weaker statistics and analysis tools. |

**Chosen: A.** The owner picked it because the workers are the core of the system and run in three places, so a single language keeps maintenance low.

## 7. Decided design

### 7.1 Runtime topology — shared database, Mac and GitHub Actions (owner decision, revised 2026-12-03)

Oracle Cloud rejected the owner's card, so there is no always-on server. The owner chose **Supabase + the Mac + GitHub Actions**, all free.

**Hub = the shared database.** A free Supabase Postgres project holds everything: products, prices, watches, the task queue, the outbox of Telegram messages, chat state and job times. Every process connects to it directly; nothing needs to be reachable from outside.

**The Mac, while awake** (launchd agents):

- `lo2ta-hub serve`: the Telegram bot (instant replies), the scheduler and the dashboard. It writes a heartbeat to the database every minute.
- `lo2ta-worker run`: the home connection plus Playwright's Chromium (never the installed Google Chrome), for the stores that block cloud servers or need a browser (Amazon, Noon, Jumia).

**GitHub Actions, every 15 minutes** (public repo, unlimited free minutes; owner's decision 2026-12-19, the Mac no longer runs Lo2ta):

- applies migrations;
- `lo2ta-hub tick`: runs the due jobs (re-checks, deal scans). Only when the Mac heartbeat is older than 5 minutes, it also answers waiting Telegram messages and sends queued alerts. This keeps the two from polling Telegram at the same time;
- a worker with Chromium (browser stores; owner's decision 2026-12-19) for about 4 minutes, then one more `tick` to send what it produced.

**Routing:**

- Each store adapter declares what it needs:
  - `needs_residential_ip` (Amazon, Noon, Jumia);
  - `needs_browser` (pages built by JavaScript: Noon, Jumia, Carrefour);
  - a per-site rate limit.
- A worker only leases tasks it qualifies for. A task is held as a *lease* with an expiry.
- Failed, blocked or expired tasks go back in the queue for another worker that qualifies.
- A residential-only task falls back to cloud workers only after a set delay (3 hours). Monitoring degrades instead of stopping when the Mac is off.
- Workers identify themselves with a per-worker token.

**Accepted trade-offs:** while the Mac is off, bot replies and alerts wait up to ~15 minutes, and browser-only stores are not checked. The dashboard opens only while the Mac is awake.

**Optional:** the HTTP worker API and `deploy/docker-compose.yml` remain for running an always-on hub on any machine later.

### 7.2 Store coverage & discovery

**Tier 1 — hand-written adapters for major stores.** They read search results, product pages and deals pages. Starting set, per category:

- **Electronics and appliances:** Amazon.eg, Noon, Jumia, B.TECH, Carrefour Egypt, Raya, 2B, Dream 2000.
- **Grocery:** Carrefour, Breadfast, Spinneys and similar.
- **Fashion:** Noon, Jumia, Namshi, DeFacto, Max and similar.

The builder finalises the list by checking which stores are live and reachable.

**Tier 2 — one generic adapter for every other store.** It tries, in order:

1. schema.org `Product` / `Offer` structured data (JSON-LD or microdata);
2. OpenGraph and product meta tags;
3. platform endpoints: Shopify `products.json`, WooCommerce Store API, and Egyptian platforms such as YouCan, ExpandCart and EasyOrders where they expose structured data.

**Tier 3 — automatic discovery of new stores:**

- **Search:** run product searches through a self-hosted **SearXNG** on the hub (free, no API key). Collect Egyptian store domains not yet known: `.eg` domains, prices in EGP, or Egypt shipping.
- **Shared links:** any store link a user sends the bot becomes a candidate.
- **Testing a candidate:** run the generic adapter on it. If it extracts a valid price in EGP, add the store automatically and message the admin right away. If not, park it and list it for review.

### 7.3 Product matching across stores

Matching rules depend on the category:

**Electronics and appliances:**

- Normalise brand and model number; this is the primary key.
- Variant attributes are part of the identity: storage, RAM, colour, warranty (local or international), region or version, new or refurbished.
- Never merge across a differing variant attribute.

**Grocery:**

- Match on brand, product line and size or pack.
- Compare by **unit price** (per kg, litre or piece), so different pack sizes stay comparable.

**Fashion:**

- No cross-store matching in the first version, because there is no reliable shared product id.
- Value comes from the price history of a listing inside the same store: is the discount real, and is this the lowest price it has had?

**Uncertain matches:**

- The bot asks the user who triggered the match: **«نفس المنتج» / «مختلف»**.
- The answer is stored as a confirmed alias or a confirmed non-match, so the system learns without AI.

**No AI in the first version.** A later, optional fallback for hard matches may use only free options:

- a local model on the Mac (e.g. Ollama);
- or a provider's free tier.

It must work when the AI is absent.

### 7.4 Discount honesty — "Deal Honesty Score" (0–100)

**Inputs per listing.** Every observation of a listing stores:

- current price;
- claimed "was" price (crossed-out or list price);
- stock status;
- seller (marketplace third party or the store itself);
- shipping cost;
- visible coupon.

**Reference price.** The median of observed prices over the last 90 days, falling back to 30 days. It counts only when there is enough observation coverage. *Never* the store's claimed "was" price.

**Penalty signals:**

1. The claimed "was" price was rarely or never actually observed in history.
2. The price was raised shortly before the drop (pre-sale hike within about 14 days).
3. The "was" price is above the brand's official or most common market price, where known.
4. The "sale" price is not below the cheapest other store for the same matched product.

**Cold start.** A new listing has no history. It shows «لا يوجد سجل كافٍ» and is judged on comparison with other stores only. It can never trigger a "price error" alert.

**Effective price** = price + shipping − visible coupon. Bank and instalment offers are a later phase.

### 7.5 Deal levels (starting thresholds; configurable, to be tuned on real data)

**Instant لقطة** — any one of these:

- effective price at least 25% below the 90-day reference **and** honesty score at least 70;
- at least 20% below the next-cheapest store for the same confirmed matched product;
- suspected pricing error: at least 50% below the reference, with enough history.

**Daily digest:**

- real drops of about 10–25%;
- new all-time lows.

**Watchlist alerts:**

- always instant: target reached, or a new all-time low on a watched product;
- sent only to the user who watches it.

**De-duplication:** at most one alert per listing per price level. Re-alert only on a further meaningful drop.

### 7.6 Telegram bot (primary interface)

**Who can use it:** an allowlist of Telegram user ids. The owner is admin and can add or remove members.

**Add a product:**

- Send a name, e.g. «سامسونج A55 256», or a product link from any store.
- Reply: a cross-store table sorted by effective price. Each row has the store, price, honesty score, lowest price ever and link.
- A button **«تابع»** starts watching the product, then asks for a target price.

**Other actions:**

- manage the watchlist;
- change or clear target prices;
- view history (a chart image, or a dashboard link);
- confirm or reject a match (§7.3);
- answer «اشترِ الآن أم انتظر» (later phase, §8).

**Delivery:**

- instant alerts to everyone for shared لقطات;
- personal alerts for watched products;
- one daily digest at a fixed time.

### 7.7 Web dashboard (secondary)

- Served by the hub. No paid hosting, no separate front-end build.
- Sign-in: a short-lived link from the bot (`/dashboard`). No passwords.
- Pages:
  - price-history chart per product, with a period selector and all stores overlaid;
  - deals feed with honesty breakdown;
  - stores list and their health (last success, block rate).
- Per the owner's global UI rules, show screen mockups and get approval **before** building any dashboard screen. The same goes for the layout of bot alert and digest messages.

### 7.8 Being a good citizen (protects anti-goal 3)

- Per-site rate limits with random delays between requests.
- Re-check intervals depend on priority:
  - watched products: often, e.g. every 1–3 hours;
  - deals-page scans: a few times a day;
  - everything else: daily.
- Unchanged pages are not fetched again within the interval.
- Back off automatically when a store returns blocks or CAPTCHAs.
- The system **never** tries to solve CAPTCHAs.

### 7.9 Data model (logical)

- `User`: Telegram id, role, language.
- `Site`: domain, tier, adapter, needs, rate limit, health.
- `Product`: canonical; category, brand, model, variant attributes, unit size.
- `Listing`: site + URL, linked to a `Product`; match status: confirmed, auto or uncertain.
- `PriceObservation`: listing, time, price, claimed "was" price, stock, seller, shipping, coupon, worker id.
- `Watch`: user, product, target price, active.
- `DealEvent`: listing, level, score breakdown, alerted-to, time.
- `MatchFeedback`, `SiteCandidate`, `Task`/`Lease`, `Worker`.

### 7.10 Delivery location (owner decision)

- All prices, shipping and stock are read for **one delivery governorate/zone shared by all users**.
- The owner sets it as a hub setting.
- Adapters for zone-based stores set the location (cookie or session) before reading.

### 7.11 Marketplace sellers (owner decision)

**Listing identity.** A listing is **store page + seller**. Each seller on a product page has its own price history. A change of seller must never look like a price drop or a price hike.

**Seller types:**

- **First-party:** the store itself, e.g. "Sold by Amazon" or "Noon Express"-type official selling.
- **Trusted sellers:** an allowlist of official brand stores, kept by the admin.
- **Third-party:** every other seller.

**Display.** Third-party offers are shown everywhere, marked **«بائع خارجي»**, with a warranty warning where the warranty isn't official or local.

**Alerts:**

- **Shared instant لقطة alerts** come only from first-party or trusted sellers.
- Third-party deals are sent instantly too, marked «بائع خارجي» (2026-12-07).
- Watchlist target alerts include third-party offers, with the warning.

### 7.12 Confirming discovered matches (owner decision)

- An uncertain cross-store match found by automatic discovery goes to the **admin only**: one bot message with «نفس المنتج» / «مختلف».
- The shared "cheaper elsewhere" لقطة is sent only after the admin confirms. Until then it is held.
- Matches a user triggers themselves (§7.3) are still confirmed by that user.

### 7.13 Per-user alert preferences (assistant's call)

- Each user chooses which of the four categories send them **shared** instant alerts and the digest. All four are on by default.
- They can also mute shared alerts entirely.
- Watchlist alerts are never muted by these settings.

### 7.14 Hub portability (assistant's call)

- The hub is packaged so it can run unchanged on any machine.
- The same code runs against SQLite (development) or Postgres (Supabase, production); tests run on both.
- If an always-on machine becomes available, it can run `lo2ta-hub serve` and a worker against the same database with no code change.
- SearXNG and the headless browser are optional on the hub. Without them, discovery and browser-only adapters simply wait for a capable worker.

### 7.15 Language

- Bot messages and the dashboard are **Arabic by default**, with an English toggle (owner's global rule: en plus Egyptian Arabic).
- The Arabic is professional, never colloquial.

## 8. Phasing (suggested)

1. **Core loop.**
   - hub, one worker running in all three places, task leasing;
   - 3 Tier-1 adapters: Amazon.eg, Noon, Jumia;
   - add a product **by link**, watch it, target-price alert, price-history storage.
2. **Cross-store.**
   - add by **name** (search across Tier-1 stores);
   - matching, effective price, honesty score;
   - remaining Tier-1 stores.
3. **Deal discovery.**
   - deals and category page scans for the four categories;
   - instant لقطات and the daily digest.
4. **Long tail.**
   - generic adapter;
   - SearXNG discovery;
   - automatic store onboarding.
5. **Insight.**
   - dashboard charts;
   - «اشترِ الآن أم انتظر» from seasonal history (White Friday, Ramadan, 11.11, Eid);
   - bank and instalment offers.

## 9. Left to the builder

- Library choices (HTTP client, headless browser, bot framework, web framework, charting).
- Database engine. Decided: Supabase Postgres in production (shared by all processes); SQLite for local development.
- How to package and deploy the hub and worker (e.g. containers or systemd).
- Free tunnel or DNS option. Public vs private GitHub repo for the scheduled worker.
- The exact Tier-1 store list per category, after checking which stores are reachable.
- Fine-tuning the thresholds in §7.4–7.5 once real data exists.

## 10. Owner's calls vs assistant's calls

- **Owner decided:**
  - personal tool first, for a small circle;
  - 100% free;
  - all three workers together;
  - all four categories;
  - instant alerts for strong deals plus a daily digest;
  - Python everywhere;
  - project location;
  - one shared delivery governorate;
  - third-party sellers shown with a warning and excluded from shared instant alerts;
  - discovered uncertain matches confirmed by the admin only.
- **Assistant proposed (owner may override):**
  - Telegram as the main interface, with the web dashboard secondary;
  - no AI in the first version;
  - the honesty-score signals and starting thresholds;
  - no cross-store matching for fashion in the first version;
  - the phasing in §8;
  - per-user category settings for shared alerts (§7.13);
  - a portable hub, falling back to the Mac (§7.14).
