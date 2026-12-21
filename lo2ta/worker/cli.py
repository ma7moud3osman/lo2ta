"""`lo2ta-worker run` — the same worker runs on the hub VM, the owner's Mac and GitHub Actions."""

import argparse
import logging
import os
import sys

from lo2ta.core.config import load_env
from lo2ta.worker.fetcher import Fetcher, browser_available
from lo2ta.worker.runner import DirectHub, HubClient, run_once, run_parallel, usable_adapters


def main(argv: list[str] | None = None) -> None:
    load_env()
    p = argparse.ArgumentParser(prog="lo2ta-worker")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--once", action="store_true", help="do at most one task, then exit")
    run.add_argument("--max-minutes", type=float, help="stop after this long (GitHub Actions)")
    run.add_argument("--idle-sleep", type=float, default=60)
    run.add_argument("--no-browser", action="store_true")
    run.add_argument(
        "--exit-when-idle", action="store_true", help="stop when no task is waiting (phone bursts)"
    )
    run.add_argument(
        "--threads",
        type=int,
        default=int(os.environ.get("LO2TA_WORKER_THREADS", "4")),
        help="parallel task loops (only one uses the browser)",
    )
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    logging.getLogger("httpx").setLevel(logging.WARNING)  # its URLs carry the bot token
    hub_url = os.environ.get("LO2TA_HUB_URL", "").strip()
    token = os.environ.get("LO2TA_WORKER_TOKEN", "").strip()
    if not token:
        sys.exit("LO2TA_WORKER_TOKEN must be set (see .env.example)")

    browser = not args.no_browser and browser_available()
    adapters = usable_adapters(browser)
    logging.info("worker starting; browser=%s adapters=%s", browser, ",".join(adapters))
    if hub_url:
        hub = HubClient(hub_url, token)
    else:  # central database mode (Supabase)
        from lo2ta.core.db import make_engine, make_session_factory

        hub = DirectHub(make_session_factory(make_engine()), token)
    fetcher = Fetcher()
    try:
        if args.once:
            run_once(hub, fetcher, adapters)
        else:
            max_seconds = args.max_minutes * 60 if args.max_minutes else None
            done = run_parallel(
                hub,
                fetcher,
                adapters,
                args.threads,
                idle_sleep=args.idle_sleep,
                max_seconds=max_seconds,
                exit_when_idle=args.exit_when_idle,
            )
            logging.info("worker finished; %d task(s) done", done)
    finally:
        fetcher.close()


if __name__ == "__main__":
    main()
