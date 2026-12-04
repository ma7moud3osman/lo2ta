"""Hub admin commands: `lo2ta-hub <command>`."""

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import select

from lo2ta.core.db import make_engine, make_session_factory
from lo2ta.core.models import Role, User, Worker
from lo2ta.hub.api.app import hash_token, new_token
from lo2ta.hub.settings_store import set_setting

ROOT = Path(__file__).resolve().parents[2]


def _session():
    return make_session_factory(make_engine())()


def cmd_migrate(_args) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")


def cmd_add_worker(args) -> None:
    token = new_token()
    with _session() as s:
        if s.scalar(select(Worker).where(Worker.name == args.name)):
            sys.exit(f"worker '{args.name}' already exists (use rotate-worker)")
        s.add(Worker(name=args.name, token_hash=hash_token(token), capabilities=args.cap or []))
        s.commit()
    print(f"Worker '{args.name}' created. Token (shown once, put it in that worker's .env):")
    print(token)


def cmd_rotate_worker(args) -> None:
    token = new_token()
    with _session() as s:
        worker = s.scalar(select(Worker).where(Worker.name == args.name))
        if worker is None:
            sys.exit(f"no worker '{args.name}'")
        worker.token_hash = hash_token(token)
        if args.cap is not None:
            worker.capabilities = args.cap
        s.commit()
    print(token)


def cmd_list_workers(_args) -> None:
    with _session() as s:
        for w in s.scalars(select(Worker).order_by(Worker.id)):
            print(f"{w.id}\t{w.name}\t{','.join(w.capabilities)}\tlast_seen={w.last_seen_at}")


def cmd_set(args) -> None:
    with _session() as s:
        set_setting(s, args.key, json.loads(args.value))
        s.commit()


def cmd_add_admin(args) -> None:
    with _session() as s:
        user = s.scalar(select(User).where(User.telegram_id == args.telegram_id))
        if user is None:
            user = User(telegram_id=args.telegram_id)
            s.add(user)
        user.role = Role.ADMIN
        user.active = True
        s.commit()
    print(f"Telegram user {args.telegram_id} is now admin.")


def cmd_seed_sites(_args) -> None:
    from lo2ta.adapters.registry import seed_sites

    with _session() as s:
        added = seed_sites(s)
        s.commit()
    print(f"{added} site(s) added.")


def cmd_serve(args) -> None:
    from lo2ta.hub.server import serve

    serve(host=args.host, port=args.port, with_bot=not args.no_bot)


def cmd_tick(_args) -> None:
    import logging

    from lo2ta.core.config import load_env
    from lo2ta.hub.tick import tick

    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its URLs carry the bot token
    print(json.dumps(tick(make_session_factory(make_engine()))))


def main(argv: list[str] | None = None) -> None:
    from lo2ta.core.config import load_env

    load_env()  # so every command (migrate included) uses LO2TA_DB_URL from .env
    p = argparse.ArgumentParser(prog="lo2ta-hub")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(fn=cmd_migrate)

    aw = sub.add_parser("add-worker", help="register a worker and print its token")
    aw.add_argument("name")
    aw.add_argument("--cap", action="append", choices=["residential", "browser"])
    aw.set_defaults(fn=cmd_add_worker)

    rw = sub.add_parser("rotate-worker", help="issue a new token for a worker")
    rw.add_argument("name")
    rw.add_argument("--cap", action="append", choices=["residential", "browser"])
    rw.set_defaults(fn=cmd_rotate_worker)

    sub.add_parser("list-workers").set_defaults(fn=cmd_list_workers)

    st = sub.add_parser("set", help="set a hub setting, value as JSON (e.g. '\"Cairo\"')")
    st.add_argument("key")
    st.add_argument("value")
    st.set_defaults(fn=cmd_set)

    aa = sub.add_parser("add-admin", help="make a Telegram user the admin")
    aa.add_argument("telegram_id", type=int)
    aa.set_defaults(fn=cmd_add_admin)

    sub.add_parser("seed-sites", help="add known stores").set_defaults(fn=cmd_seed_sites)

    sv = sub.add_parser("serve", help="run hub API, scheduler and Telegram bot")
    sv.add_argument("--host", default="0.0.0.0")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--no-bot", action="store_true")
    sv.set_defaults(fn=cmd_serve)

    sub.add_parser(
        "tick", help="run due jobs; answer Telegram and send alerts if the Mac bot is offline"
    ).set_defaults(fn=cmd_tick)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
