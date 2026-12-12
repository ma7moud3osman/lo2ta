"""raya search needs a browser

Revision ID: 4c8e2a9d1f37
Revises: 7d3e9f1a2b64
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "4c8e2a9d1f37"
down_revision: str | Sequence[str] | None = "7d3e9f1a2b64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Raya's search results are drawn by the page's scripts, so its tasks go to a worker with a
    browser (stores searched for every watch, owner's decision 2026-12-12). Idempotent."""
    op.execute("UPDATE sites SET needs_browser = TRUE WHERE adapter = 'raya'")


def downgrade() -> None:
    op.execute("UPDATE sites SET needs_browser = FALSE WHERE adapter = 'raya'")
