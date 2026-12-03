"""Alembic environment: URL from LO2TA_DB_URL, metadata from lo2ta.core.models."""

from logging.config import fileConfig

from alembic import context

from lo2ta.core.db import make_engine
from lo2ta.core.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str | None:
    # Tests pass an explicit URL via config; otherwise fall back to the environment.
    return config.get_main_option("sqlalchemy.url") or None


def render_item(type_, obj, autogen_context):
    """Render app-level column types as plain SQLAlchemy types in migration files."""
    if type_ == "type" and type(obj).__name__ == "UTCDateTime":
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline() -> None:
    from lo2ta.core.config import db_url

    context.configure(
        url=_url() or db_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(_url())
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite needs batch mode for ALTER TABLE
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
