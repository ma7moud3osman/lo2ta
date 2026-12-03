"""`lo2ta-hub tick`: one pass of hub work for GitHub Actions — periodic jobs, and (only when the
Mac bot is offline) answering waiting Telegram messages and sending queued alerts."""

import logging
import os
from datetime import UTC, datetime

from lo2ta.bot.send import TelegramApi, bot_is_live, drain_outbox, process_updates
from lo2ta.hub.jobs import run_due_jobs

log = logging.getLogger("lo2ta.tick")


def tick(session_factory, api: TelegramApi | None = None, clock=None) -> dict:
    clock = clock or (lambda: datetime.now(UTC))
    token = os.environ.get("LO2TA_TELEGRAM_TOKEN", "").strip()
    api = api or (TelegramApi(token) if token else None)
    out = {"jobs": [], "updates": 0, "sent": 0, "bot_live": False}
    with session_factory() as session:
        out["jobs"] = run_due_jobs(session, clock())
        session.commit()
        out["bot_live"] = bot_is_live(session, clock())
        if api is not None and not out["bot_live"]:
            try:
                out["updates"] = process_updates(session, api, clock())
            except Exception:  # e.g. 409: the Mac bot just started polling
                session.rollback()
                log.exception("reading Telegram updates failed")
            out["sent"] = drain_outbox(session, api, clock())
        session.commit()
    log.info("tick: %s", out)
    return out
