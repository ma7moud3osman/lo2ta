"""`lo2ta-hub serve`: one process running the worker API, the scheduler and the Telegram bot."""

import logging
import os
import threading
import time
from datetime import UTC, datetime

import uvicorn

from lo2ta.core.config import load_env
from lo2ta.core.db import make_engine, make_session_factory
from lo2ta.hub.alerts.service import task_replies, watch_alerts
from lo2ta.hub.api.app import create_app
from lo2ta.hub.jobs import run_due_jobs

log = logging.getLogger("lo2ta.hub")
SCHEDULER_TICK_S = 60


def default_hooks():
    from lo2ta.hub.deals import deal_hook
    from lo2ta.hub.discovery import probe_hook
    from lo2ta.hub.search import search_hook

    return [probe_hook, task_replies, watch_alerts, search_hook, deal_hook]


def scheduler_loop(session_factory, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            with session_factory() as session:
                run_due_jobs(session, datetime.now(UTC))
                session.commit()
        except Exception:
            log.exception("scheduler tick failed")
        stop.wait(SCHEDULER_TICK_S)


def serve(host: str = "0.0.0.0", port: int = 8000, with_bot: bool = True) -> None:
    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    engine = make_engine()
    factory = make_session_factory(engine)
    app = create_app(factory, ingest_hooks=default_hooks())
    from lo2ta.hub.dashboard import mount_dashboard

    mount_dashboard(app, factory)

    stop = threading.Event()
    threading.Thread(target=scheduler_loop, args=(factory, stop), daemon=True).start()

    token = os.environ.get("LO2TA_TELEGRAM_TOKEN", "").strip()
    if with_bot and token:
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="info"))
        threading.Thread(target=server.run, daemon=True).start()
        from lo2ta.bot.app import build_application

        log.info("starting Telegram bot")
        build_application(token, factory).run_polling(drop_pending_updates=False)
        server.should_exit = True
        time.sleep(1)
    else:
        if with_bot:
            log.warning("LO2TA_TELEGRAM_TOKEN not set: running without the Telegram bot")
        uvicorn.run(app, host=host, port=port, log_level="info")
    stop.set()
