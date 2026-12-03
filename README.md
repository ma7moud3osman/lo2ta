# Lo2ta (لقطة)

Personal price-intelligence tool for Egyptian e-commerce. It tracks prices across stores,
separates real discounts from fake ones, alerts on target prices and strong deals, and sends a
daily digest — all through a Telegram bot, 100% free to run.

- Design: `docs/superpowers/specs/2026-12-03-lo2ta-design.md`
- Phase 1 plan: `docs/superpowers/plans/2026-12-03-lo2ta-phase1-plan.md`
- Bot message mockups: `docs/mockups/bot-messages.md`

## How it works

```
             ┌──────────────── hub (Oracle Always Free VM, or the Mac) ────────────────┐
 Telegram ⇄  │  bot · scheduler · deal discovery · digest · dashboard · SQLite         │
             │  worker API  (/tasks/lease, /tasks/{id}/result)                          │
             └───────▲────────────────────▲─────────────────────────▲─────────────────┘
                     │ pull tasks          │                         │
             hub-side worker        Mac worker (launchd)      GitHub Actions worker
             (no browser)           home IP + Google Chrome    (every 4 h, 8 min)
```

- Each store adapter declares what it needs (`needs_residential_ip`, `needs_browser`); the hub
  only gives a task to a worker that qualifies, falls back to cloud workers after a delay, and
  retries failures on another worker.
- **Stores:** Amazon.eg (home IP), noon (home IP + browser), Jumia; B.TECH, 2B, Raya, Dream
  2000, Carrefour, Breadfast, Spinneys, DeFacto, Max through the structured-data (generic)
  adapter; any other store link is probed automatically and added if it publishes EGP prices.
- **Honesty score:** compares the price with the store's *own observed* history (median of
  daily lows over 90/30 days), never with the claimed "was" price; penalises "was" prices that
  were never seen, pre-sale hikes, and prices not cheaper than other stores.
- **Alerts:** target reached / new lowest price (personal, instant); لقطة (shared, instant,
  first-party or trusted sellers only); everything else in the 20:00 digest.

## Setup (local, on the Mac)

```bash
brew install uv
uv sync --extra browser
cp .env.example .env            # then fill it in (see below)
uv run lo2ta-hub migrate
uv run lo2ta-hub seed-sites
uv run lo2ta-hub add-worker mac --cap residential --cap browser   # prints the token once
```

Put in `.env`:

- `LO2TA_TELEGRAM_TOKEN` — from @BotFather (free).
- `LO2TA_ADMIN_TELEGRAM_ID` — your numeric Telegram id (e.g. from @userinfobot).
- `LO2TA_WORKER_TOKEN` — the token printed by `add-worker`.
- `LO2TA_SECRET` — any long random string.

Run the hub and the worker (two terminals, or install the launchd agent):

```bash
uv run lo2ta-hub serve
uv run --extra browser lo2ta-worker run
```

Then send `/start` to the bot. Admin commands: `/adduser <id>`, `/removeuser <id>`, `/users`,
`/zone <governorate>`, `/trust <domain> <seller>`, `/status`. Everyone: `/list`, `/settings`,
`/dashboard`, `/help`, a product link, or a product name.

## Hosting the hub for free (Oracle Always Free)

1. Create an Oracle Cloud account (needs a card for verification only) and an Ampere A1 VM
   (Ubuntu). Open ports 80 and 443.
2. Point a free DuckDNS name at the VM; put it in `LO2TA_DOMAIN` and
   `LO2TA_PUBLIC_URL=https://<name>.duckdns.org`.
3. `docker compose -f deploy/docker-compose.yml up -d --build` (hub, cloud worker, SearXNG,
   Caddy with automatic HTTPS). Register the cloud worker:
   `docker compose -f deploy/docker-compose.yml exec hub lo2ta-hub add-worker hub-vm` and put
   its token in `LO2TA_HUB_WORKER_TOKEN`.
4. On the Mac set `LO2TA_HUB_URL=https://<name>.duckdns.org` and install the worker agent:
   `cp deploy/com.lo2ta.worker.plist ~/Library/LaunchAgents/ && launchctl load ~/Library/LaunchAgents/com.lo2ta.worker.plist`.
5. GitHub Actions worker: `lo2ta-hub add-worker github`, then add repository secrets
   `LO2TA_HUB_URL` and `LO2TA_WORKER_TOKEN` (`.github/workflows/worker.yml`).

## Development

```bash
uv run pytest -q
uv run ruff check
```

Store parsers are tested on saved, gzipped pages in `tests/fixtures/`; refresh a fixture when a
store changes its markup.
