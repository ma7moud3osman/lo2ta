# Lo2ta — Phase 1 Implementation Plan (Core loop)

> **Hosting update (2026-12-03):** Oracle rejected the card. Hosting is now Supabase + the Mac + GitHub Actions; see spec §7.1. The Oracle, Docker and DuckDNS notes below are kept as history and are optional.

Spec: `docs/superpowers/specs/2026-12-03-lo2ta-design.md` (approved 2026-12-03).

**Phase 1 goal** (spec §8.1):

- A user sends the Telegram bot a product **link** from Amazon.eg, Noon or Jumia.
- The bot shows the offers on that page.
- The user watches it with a target price.
- Three kinds of worker keep checking the price: the hub, the Mac and GitHub Actions.
- History is stored.
- An alert fires when the target price or a new all-time low is reached.

**Out of Phase 1:**

- search by name;
- cross-store matching;
- the honesty score;
- deal discovery and the digest;
- the dashboard.

Phase 1 still stores everything those later features need: the claimed "was" price, the seller and its type, shipping, and stock.

## Builder's choices (spec §9)

| Area | Choice | Why |
|---|---|---|
| Python | 3.12, managed with `uv` | Fast, one lockfile for hub and worker. |
| Hub API | FastAPI + Uvicorn | Small, typed, async. |
| DB | SQLite (WAL) + SQLAlchemy 2 + Alembic | Free, zero-ops. Alembic gives safe forward migrations. |
| Fetching | `httpx`, and Playwright only for `needs_browser` adapters | Plain HTTP first, browser only where required. |
| Parsing | `selectolax` + JSON-LD extraction | Fast, and the JSON-LD extraction is reused later by the generic adapter. |
| Bot | `python-telegram-bot` v21 | Mature, async, free. |
| Tests / lint | `pytest`, `ruff` | — |
| Hub packaging | Docker Compose: hub, plus Caddy for automatic HTTPS | Runs the same way on the Mac and on Oracle (spec §7.14). |

## Layout

```
lo2ta/
  core/       models, settings, money/price utils, i18n (ar, en)
  hub/        api/, scheduler/, leasing/, alerts/
  bot/        handlers, keyboards, message templates (ar/en)
  worker/     runner loop, rate limiter, backoff, hub client
  adapters/   base.py, jsonld.py, amazon_eg.py, noon.py, jumia.py
migrations/   Alembic
tests/        unit + adapter fixtures (saved HTML)
deploy/       docker-compose.yml, Caddyfile, launchd plist, GitHub workflow
```

## Owner actions needed (no cost)

These are needed by the steps noted.

- **A. Telegram bot token** (step 8): create a bot with @BotFather and send me the token privately. I store it in git-ignored `.env`, never in a commit.
- **B. Oracle Always Free account** (step 9): signing up needs a bank card for verification. Until then the hub runs on the Mac (spec §7.14).
- **C. Delivery governorate/zone** (step 5): the one zone all prices are read for (spec §7.10).
- **D. GitHub repo for the scheduled worker** (step 9): needed only when step 9 is reached. This is the one place the "never push" rule meets the design, so I will ask first.

## Steps

Each step is a small local commit on `main`. Each step's verification runs only that step's tests, plus `ruff`.

### 1. Project skeleton

- Add `pyproject.toml` (uv), the package layout, `ruff`/`pytest` config, `.gitignore` (`.env`, `*.db`), `.env.example`, and a README stub.
- **Verify:** `uv run pytest` (empty suite) and `uv run ruff check` pass.

### 2. Data model + first migration

Tables (spec §7.9, §7.11):

| Table | Main fields |
|---|---|
| `users` | Telegram id, role, language, category prefs |
| `sites` | domain, adapter, needs, rate limit, health |
| `products` | — |
| `listings` | site + URL + **seller**; seller type: first-party, trusted or third-party |
| `price_observations` | price, was price, stock, shipping, coupon, worker id |
| `watches` | user, product, target price |
| `alert_log` | sent alerts, used for de-duplication |
| `workers` | — |
| `tasks` | leases |
| `settings` | delivery zone, residential fallback delay |

- Money is stored as integer piasters.
- **Verify:**
  - model tests;
  - `alembic upgrade head` on a fresh DB;
  - migrating the local dev DB forward, never by resetting it.

### 3. Hub API: workers and leasing

- Per-worker token auth.
- `POST /tasks/lease`: route tasks by worker capabilities (`residential`, `browser`).
- `POST /tasks/{id}/result`.
- Lease expiry puts the task back in the queue.
- A failed or blocked task is retried on another qualified worker.
- A residential-only task falls back to cloud workers after the configured delay.
- **Verify:** API tests for routing, expiry, fallback and auth rejection.

### 4. Worker runtime

- `lo2ta-worker run --once | --loop`.
- Pull a lease, then run the adapter.
- Per-site rate limit with jitter.
- Back off exponentially on block or CAPTCHA signals, and never try to solve a CAPTCHA.
- Report results to the hub.
- **Verify:** tests with a fake adapter against an in-process hub.

### 5. Adapters: Amazon.eg, Noon, Jumia

- Contract: `fetch(url, zone) -> list[Offer]`.
  - `Offer` fields: seller name, seller type, price, was price, stock, shipping, coupon.
  - A JSON-LD helper is shared by all adapters.
- Set the delivery zone (cookie or session) where the store needs it.
- Flag `needs_residential_ip` for Amazon and Noon (spec §7.1).
- **Verify:**
  - parser tests on saved HTML fixtures: first-party, third-party, out of stock, and a page with no "was" price;
  - one manual live smoke run per store from the Mac. The result is reported to you, not asserted in tests.

### 6. Scheduler

- Each watched listing gets a check task every 1–3 hours, with jitter (spec §7.8).
- A listing nobody watches is not scheduled.
- **Verify:** scheduler unit tests with a frozen clock.

### 7. Bot message mockups (needs your approval before step 8)

Following your global rule (mockup before UI code), I show you mockups, in Arabic and English, of:

- the add-by-link reply with the offers table;
- the «تابع» and target-price flow;
- the watchlist;
- the target-reached alert;
- the new-lowest-price alert.

Third-party offers carry the «بائع خارجي» mark.

### 8. Telegram bot

- **Access:** allowlist and admin. The admin adds and removes members.
- **Flows:** add by link, show offers, «تابع», set or change the target, list or remove watches, per-user language.
- **Alerts** go only to the watching user:
  - target reached;
  - new all-time low.
- **De-duplication:** one alert per listing per price level; re-alert only on a further meaningful drop (spec §7.5).
- Strings are in `ar` and `en`, in professional Egyptian Arabic.
- **Verify:**
  - handler tests with a fake Telegram client;
  - a manual run on the real bot with your token.

### 9. Run all three workers

- **Hub:** Docker Compose on the Mac first; Oracle when available.
- **Mac worker:** a `launchd` agent.
- **GitHub Actions worker:** an hourly workflow. It needs a repo; I ask before creating or pushing anything.
- **Hub address:** DuckDNS + Caddy, or Cloudflare Tunnel, decided when the hub moves to Oracle.
- **Verify:** all three workers registered, and task leases visibly spread across them by capability.

### 10. End-to-end check

- Add a real product link from each store.
- Confirm observations arrive from more than one worker.
- Set a target just above the current price and confirm the alert arrives once, not repeatedly.

## Definition of done for Phase 1

- Steps 1–10 verified.
- No paid service used.
- Secrets only in `.env`.
- All bot strings in ar and en.
- Migrations are forward-only and safe on existing data.
- Nothing pushed without your explicit say-so.
