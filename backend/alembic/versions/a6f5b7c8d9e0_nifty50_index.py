"""track the NIFTY 50 index

Revision ID: a6f5b7c8d9e0
Revises: f5e4a6b7c8d9
Create Date: 2026-12-01 00:00:00.000000

Strictly additive: inserts one INDEX instrument unless the database already
has NIFTY 50 (under any spelling) or the id. Runs against the owner's data.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a6f5b7c8d9e0"
down_revision: Union[str, Sequence[str], None] = "f5e4a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NIFTY_ID = "NIFTY50"
NIFTY_KEY = "nifty 50"

instruments = sa.table(
    "instruments",
    sa.column("id", sa.String),
    sa.column("symbol", sa.String),
    sa.column("exchange", sa.String),
    sa.column("name", sa.String),
    sa.column("asset_class", sa.String),
    sa.column("valuation_method", sa.String),
    sa.column("currency", sa.String),
    sa.column("is_active", sa.Boolean),
)


def _key(name: str | None) -> str:
    # Same normalisation as ledger.pricing.nse_indices.index_key; a migration
    # must not import application code that may change later.
    return " ".join((name or "").split()).casefold()


def ensure_nifty50(bind) -> bool:
    """Insert NIFTY 50 unless present. True when a row was added."""
    if bind.execute(sa.select(instruments.c.id).where(instruments.c.id == NIFTY_ID)).first():
        return False
    index_symbols = bind.execute(
        sa.select(instruments.c.symbol).where(instruments.c.exchange == "INDEX")
    ).scalars()
    if any(_key(symbol) == NIFTY_KEY for symbol in index_symbols):
        return False
    bind.execute(sa.insert(instruments).values(
        id=NIFTY_ID, name="NIFTY 50", symbol="Nifty 50", exchange="INDEX",
        asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR",
        is_active=True,
    ))
    return True


def remove_nifty50(bind) -> None:
    """Delete the row only if nothing refers to it."""
    bind.execute(sa.text(
        "DELETE FROM instruments WHERE id = :id AND exchange = 'INDEX'"
        " AND symbol = 'Nifty 50' AND name = 'NIFTY 50'"
        " AND NOT EXISTS (SELECT 1 FROM prices WHERE instrument_id = :id)"
        " AND NOT EXISTS (SELECT 1 FROM transactions WHERE instrument_id = :id)"
    ), {"id": NIFTY_ID})


def upgrade() -> None:
    ensure_nifty50(op.get_bind())


def downgrade() -> None:
    remove_nifty50(op.get_bind())
