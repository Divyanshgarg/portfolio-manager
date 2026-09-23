"""daily valuations

Revision ID: d3b2e4f5a6c7
Revises: c2a1d3e4f5b6
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d3b2e4f5a6c7"
down_revision: Union[str, Sequence[str], None] = "c2a1d3e4f5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "daily_valuations",
        sa.Column("valuation_date", sa.Date(), primary_key=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("instrument_id", sa.String(36), sa.ForeignKey("instruments.id"),
                  primary_key=True),
        sa.Column("quantity", sa.Numeric(20, 4), nullable=False),
        sa.Column("price", sa.Numeric(18, 4), nullable=True),
        sa.Column("price_date", sa.Date(), nullable=True),
        sa.Column("market_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("cost_basis", sa.Numeric(18, 2), nullable=False),
        sa.Column("unrealized_gain", sa.Numeric(18, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("daily_valuations")
