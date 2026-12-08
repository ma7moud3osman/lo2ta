"""search watches: follow a whole kind of product

Revision ID: 7d3e9f1a2b64
Revises: 5c1e7a2b9d40
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d3e9f1a2b64"
down_revision: str | Sequence[str] | None = "5c1e7a2b9d40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "search_watches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("queries", sa.JSON(), nullable=False),
        sa.Column("require_any", sa.JSON(), nullable=False),
        sa.Column("exclude", sa.JSON(), nullable=False),
        sa.Column("min_price_piasters", sa.Integer()),
        sa.Column("max_price_piasters", sa.Integer()),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("searches") as batch:
        batch.add_column(sa.Column("watch_id", sa.Integer()))
        batch.create_foreign_key(
            "fk_searches_watch_id", "search_watches", ["watch_id"], ["id"], ondelete="CASCADE"
        )
    # The daily digest was removed (2026-12-07); its hour setting is no longer used.
    op.execute(sa.text("DELETE FROM settings WHERE key = 'digest_hour'"))


def downgrade() -> None:
    settings = sa.table("settings", sa.column("key", sa.String), sa.column("value", sa.JSON))
    existing = {r[0] for r in op.get_bind().execute(sa.select(settings.c.key))}
    if "digest_hour" not in existing:
        op.bulk_insert(settings, [{"key": "digest_hour", "value": 20}])
    with op.batch_alter_table("searches") as batch:
        batch.drop_constraint("fk_searches_watch_id", type_="foreignkey")
        batch.drop_column("watch_id")
    op.drop_table("search_watches")
