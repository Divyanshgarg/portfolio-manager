"""tax lot remaining cost

Revision ID: c2a1d3e4f5b6
Revises: b1f0c2d3e4a5
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c2a1d3e4f5b6"
down_revision: Union[str, Sequence[str], None] = "b1f0c2d3e4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: existing rows have no correct value until recompute runs, and
    # a null says so honestly where a default of 0 would be a wrong number.
    op.add_column("tax_lots", sa.Column("remaining_cost", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("tax_lots", "remaining_cost")
