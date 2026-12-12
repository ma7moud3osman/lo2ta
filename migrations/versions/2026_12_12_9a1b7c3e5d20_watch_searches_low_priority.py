"""queued search-watch tasks take the new low priority

Revision ID: 9a1b7c3e5d20
Revises: 4c8e2a9d1f37
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "9a1b7c3e5d20"
down_revision: str | Sequence[str] | None = "4c8e2a9d1f37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Search-watch store searches already queued move below people's searches (priority 5, as
    new ones are created). Idempotent: touches only pending tasks of watch searches."""
    op.execute(
        "UPDATE tasks SET priority = 5 WHERE status = 'pending' AND kind = 'fetch_listing' "
        "AND priority = 90 AND id IN (SELECT t.id FROM tasks t JOIN searches s "
        "ON s.id = CAST(t.payload ->> 'search_id' AS INTEGER) WHERE s.watch_id IS NOT NULL)"
        if op.get_bind().dialect.name == "postgresql"
        else "UPDATE tasks SET priority = 5 WHERE status = 'pending' AND kind = 'fetch_listing' "
        "AND priority = 90 AND id IN (SELECT t.id FROM tasks t JOIN searches s "
        "ON s.id = CAST(json_extract(t.payload, '$.search_id') AS INTEGER) "
        "WHERE s.watch_id IS NOT NULL)"
    )


def downgrade() -> None:
    pass  # queue priorities are transient
