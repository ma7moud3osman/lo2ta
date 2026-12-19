"""github worker has a browser

Revision ID: b2d4f6a8c0e1
Revises: 9a1b7c3e5d20
Create Date: 2026-12-19
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2d4f6a8c0e1"
down_revision: str | Sequence[str] | None = "9a1b7c3e5d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _set_browser(on: bool) -> None:
    conn = op.get_bind()
    query = sa.text("SELECT id, capabilities FROM workers WHERE name = 'github'")
    row = conn.execute(query).first()
    if row is None:
        return
    caps = row[1] if isinstance(row[1], list) else json.loads(row[1] or "[]")
    new = sorted({*caps, "browser"}) if on else [c for c in caps if c != "browser"]
    if new != caps:
        conn.execute(
            sa.text("UPDATE workers SET capabilities = :caps WHERE id = :id").bindparams(
                sa.bindparam("caps", type_=sa.JSON)
            ),
            {"caps": new, "id": row[0]},
        )


def upgrade() -> None:
    """The GitHub run now installs Chromium, so its worker takes browser stores too (owner's
    decision 2026-12-19: the Mac no longer runs Lo2ta). Idempotent."""
    _set_browser(True)


def downgrade() -> None:
    _set_browser(False)
