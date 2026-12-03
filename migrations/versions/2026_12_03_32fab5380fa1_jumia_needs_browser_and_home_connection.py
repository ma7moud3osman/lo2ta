"""jumia needs browser and home connection

Revision ID: 32fab5380fa1
Revises: bf9634e2c1d9
Create Date: 2026-12-03 20:35:10.839864

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '32fab5380fa1'
down_revision: Union[str, Sequence[str], None] = 'bf9634e2c1d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Jumia now needs a real browser from a home connection (owner decision 2026-12-03).
    Idempotent: only touches the jumia site row if it exists."""
    op.execute(
        "UPDATE sites SET needs_browser = 1, needs_residential_ip = 1 "
        "WHERE adapter = 'jumia'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE sites SET needs_browser = 0, needs_residential_ip = 0 "
        "WHERE adapter = 'jumia'"
    )
