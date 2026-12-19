# Lo2ta (لقطة)

Personal price-intelligence tool for Egyptian e-commerce. It tracks prices across stores,
separates real discounts from fake ones, alerts on target prices and sends every deal
the moment it is found — all through a Telegram bot, 100% free to run.

- Design: `docs/superpowers/specs/2026-12-03-lo2ta-design.md`
- Phase 1 plan: `docs/superpowers/plans/2026-12-03-lo2ta-phase1-plan.md`
- Bot message mockups: `docs/mockups/bot-messages.md`

## How it works

```
                 ┌──────────── Supabase Postgres (free) ────────────┐
                 │ products · prices · watches · task queue · outbox│
                 └──────▲─────────────────────────────────▲─────────┘
                        │                                 │
   Mac (while awake, launchd)                     GitHub Actions (every 15 min)
   · Telegram bot: instant replies                · migrate · jobs
   · scheduler · dashboard                        · answers Telegram + sends alerts
   · worker: home IP + Chromium                     only when the Mac bot is offline
     (Amazon, noon, Jumia)                         · worker with Chromium      
```

- There is no server to keep running: the shared database is the hub. Workers lease tasks
  straight from it; chat state, job times and the outbox live in it too, so the Mac and
  GitHub take turns without losing anything.
- The Mac bot writes a heartbeat every minute. GitHub answers Telegram only when that
  heartbeat is older than 5 minutes, so the two never poll Telegram at the same time.
- When the Mac is off, replies wait up to ~15 minutes and stores that need the home connection
  are retried from GitHub after 3 hours (they may be blocked there).
- Each store adapter declares what it needs (`needs_residential_ip`, `needs_browser`); the hub
  only gives a task to a worker that qualifies, falls back to cloud workers after a delay, and
  retries failures on another worker.
- **Stores:** Amazon.eg (home IP), noon (home IP + browser), Jumia; Ubuy (browser; imports,
  prices exclude shipping and customs — an estimated 50% is added as shipping until set from a
  real checkout with `uv run lo2ta-hub set import_fee_pct:ubuy_eg 40`; an Ubuy offer is shown
  or sent only when that final price beats the other stores); product links
  from abroad: Amazon.com (home IP; the landed EGP total with shipping and import charges to
  Egypt) and AliExpress (browser; shipping included, taxes not unless
  `import_fee_pct:aliexpress` is set); ~65 Egyptian
  computer and tech stores searched by platform (Shopify predictive-search JSON, WooCommerce Store
  API, OpenCart, Magento 2, Odoo and PrestaShop search pages, product-link cards on custom
  Next.js shops) plus B.TECH, Sigma and El Nour Tech, and Raya, Saudi Technology and Star
  Computer read in a browser (`lo2ta/adapters/extra.py`, `platforms.py`, `stores.py`); Carrefour,
  Breadfast, Spinneys, DeFacto, Max through the structured-data (generic) adapter; any other store
  link is probed automatically and added if it publishes EGP prices. All Shopify shops share one
  request spacing (Shopify blocks bursts across its shops).
- **Honesty score:** compares the price with the store's *own observed* history (median of
  daily lows over 90/30 days), never with the claimed "was" price; penalises "was" prices that
  were never seen, pre-sale hikes, and prices not cheaper than other stores.
- **Alerts:** target reached / new lowest price (personal, instant); لقطة (shared, sent the
  moment a deal is found; third-party sellers are marked). No daily digest (owner's decision
  2026-12-07).

## Setup

### 1. Database (Supabase, free, no card)

1. Sign in at supabase.com with GitHub and create a project (free plan, region close to
   Egypt, e.g. Frankfurt). Keep the database password.
2. Project Settings → Database → Connection string → **Session pooler** → copy the URI,
   put the password in it, and paste it into `.env` as `LO2TA_DB_URL`.

The free plan pauses a project after a week with no activity; the GitHub job keeps it active.

### 2. The Mac

```bash
brew install uv
uv sync --extra browser
cp .env.example .env            # then fill it in (see below)
uv run lo2ta-hub migrate
uv run lo2ta-hub seed-sites
uv run lo2ta-hub add-worker mac --cap residential --cap browser   # prints the token once
```

Put in `.env`:

- `LO2TA_DB_URL` — the Supabase URI from step 1.
- `LO2TA_TELEGRAM_TOKEN` — from @BotFather (free).
- `LO2TA_ADMIN_TELEGRAM_ID` — your numeric Telegram id (e.g. from @userinfobot).
- `LO2TA_WORKER_TOKEN` — the token printed by `add-worker`.
- `LO2TA_SECRET` — any long random string.

Run the bot and the worker whenever the Mac is awake (launchd keeps them running):

```bash
cp deploy/com.lo2ta.hub.plist deploy/com.lo2ta.worker.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.lo2ta.hub.plist
launchctl load ~/Library/LaunchAgents/com.lo2ta.worker.plist
```

(or in two terminals: `uv run lo2ta-hub serve` and `uv run --extra browser lo2ta-worker run`).

Then send `/start` to the bot. Admin commands: `/adduser <id>`, `/removeuser <id>`, `/users`,
`/zone <governorate>`, `/trust <domain> <seller>`, `/status`. Everyone: `/list`, `/settings`,
`/dashboard`, `/help`, a product link, or a product name.

### 3. GitHub Actions

```bash
uv run lo2ta-hub add-worker github --cap browser  # Chromium on GitHub, not the home connection
```

Add repository secrets (Settings → Secrets and variables → Actions, or `gh secret set NAME`):
`LO2TA_DB_URL`, `LO2TA_WORKER_TOKEN` (the `github` worker's token), `LO2TA_TELEGRAM_TOKEN`,
`LO2TA_ADMIN_TELEGRAM_ID`, `LO2TA_SECRET`. The workflow (`.github/workflows/worker.yml`)
skips itself until the secrets exist, then runs every 15 minutes (free and
unlimited because the repository is public; a private repo would need every 3 hours).

### Dashboard

`/dashboard` links point at `LO2TA_PUBLIC_URL` and are served by `lo2ta-hub serve` on the
Mac, so they open while the Mac is awake — e.g. `http://<mac-name>.local:8000` from a phone
on the home Wi-Fi.

### Optional: an always-on server

`deploy/docker-compose.yml` runs the hub API, a worker, SearXNG (store discovery) and Caddy
on any Linux machine you have. Workers then set `LO2TA_HUB_URL` to it instead of using the
database directly. Not needed for the setup above.

## Development

```bash
uv run pytest -q
uv run ruff check
# the same tests against Postgres (a server URL; each test gets a fresh database):
LO2TA_TEST_PG_URL=postgresql://user@localhost:5432/postgres uv run pytest -q
```

Store parsers are tested on saved, gzipped pages in `tests/fixtures/`; refresh a fixture when a
store changes its markup.
