import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from lo2ta.core.config import normalize_db_url
from lo2ta.core.db import make_engine, make_session_factory

ROOT = Path(__file__).resolve().parents[1]


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture
def db_url(tmp_path):
    """SQLite by default. Set LO2TA_TEST_PG_URL (a Postgres server URL) to run the same tests
    against a fresh Postgres database each, as used in production (Supabase)."""
    pg = os.environ.get("LO2TA_TEST_PG_URL")
    if not pg:
        yield f"sqlite:///{tmp_path / 'test.db'}"
        return
    import psycopg

    name = f"t_{uuid.uuid4().hex[:12]}"
    server = pg.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(server, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    yield normalize_db_url(server.rsplit("/", 1)[0] + "/" + name)
    with psycopg.connect(server, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def migrated_engine(db_url):
    command.upgrade(alembic_config(db_url), "head")
    engine = make_engine(db_url)
    yield engine
    engine.dispose()


@pytest.fixture
def session(migrated_engine):
    with make_session_factory(migrated_engine)() as s:
        yield s
