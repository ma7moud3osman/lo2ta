"""Database engine and session factory.

SQLite runs in WAL mode so the hub API, bot and scheduler can read while one writes,
and foreign keys are enforced (SQLite leaves them off by default).
"""

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from lo2ta.core.config import db_url, normalize_db_url


def make_engine(url: str | None = None) -> Engine:
    url = normalize_db_url(url or db_url())
    if url.startswith("sqlite"):
        if url.startswith("sqlite:///") and ":memory:" not in url:
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url)
    else:
        # Remote Postgres (Supabase): small pool, drop dead connections after laptop sleep.
        engine = create_engine(
            url, pool_pre_ping=True, pool_size=3, max_overflow=2, pool_recycle=300
        )
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def _sqlite_pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
