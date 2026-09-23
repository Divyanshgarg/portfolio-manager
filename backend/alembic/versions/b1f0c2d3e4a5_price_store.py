"""price store

Revision ID: b1f0c2d3e4a5
Revises: 5cf07b58abec
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b1f0c2d3e4a5"
down_revision: Union[str, Sequence[str], None] = "5cf07b58abec"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "prices",
        sa.Column("instrument_id", sa.String(36), sa.ForeignKey("instruments.id"),
                  primary_key=True),
        sa.Column("price_date", sa.Date(), primary_key=True),
        sa.Column("close", sa.Numeric(18, 4), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "price_fetch_log",
        sa.Column("source", sa.String(20), primary_key=True),
        sa.Column("fetch_date", sa.Date(), primary_key=True),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("detail", sa.String(500), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("price_fetch_log")
    op.drop_table("prices")
