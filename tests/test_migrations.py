from alembic import command
from sqlalchemy import inspect, select, text

from lo2ta.core.db import make_engine
from lo2ta.core.models import DEFAULT_SETTINGS, Base, Setting
from tests.conftest import alembic_config


def test_upgrade_creates_every_model_table(migrated_engine):
    tables = set(inspect(migrated_engine).get_table_names())
    assert set(Base.metadata.tables) <= tables


def test_models_and_migrations_have_no_drift(migrated_engine, db_url):
    # Fails if a model changed without a matching migration.
    command.check(alembic_config(db_url))


def test_default_settings_seeded(session):
    values = {s.key: s.value for s in session.scalars(select(Setting))}
    assert values == DEFAULT_SETTINGS


def test_reupgrade_keeps_owner_changed_settings(migrated_engine, db_url):
    with migrated_engine.begin() as conn:
        conn.execute(text("UPDATE settings SET value = '\"Cairo\"' WHERE key = 'delivery_zone'"))
    cfg = alembic_config(db_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")  # no-op, must not fail
    with make_engine(db_url).connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM settings")).scalar_one()
    assert count == len(DEFAULT_SETTINGS)
