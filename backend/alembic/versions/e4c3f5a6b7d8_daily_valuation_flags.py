"""daily valuation stale and price_adjusted flags

Revision ID: e4c3f5a6b7d8
Revises: d3b2e4f5a6c7
Create Date: 2026-10-07 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e4c3f5a6b7d8"
down_revision: Union[str, Sequence[str], None] = "d3b2e4f5a6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for name in ("stale", "price_adjusted"):
        op.add_column(
            "daily_valuations",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    for name in ("price_adjusted", "stale"):
        op.drop_column("daily_valuations", name)
