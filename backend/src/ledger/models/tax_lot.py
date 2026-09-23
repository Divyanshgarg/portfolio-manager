from datetime import date

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base, Money, Price, Quantity


class TaxLot(Base):
    """Derived from the ledger. Dropped and rebuilt by recompute."""

    __tablename__ = "tax_lots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    open_txn_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"))
    acquired_on: Mapped[date] = mapped_column(Date)
    original_quantity: Mapped[object] = mapped_column(Quantity)
    remaining_quantity: Mapped[object] = mapped_column(Quantity)
    cost_per_unit: Mapped[object] = mapped_column(Price)
    # Acquisition cost: what the whole lot cost to buy, fees included. It does
    # NOT shrink as the lot is sold down -- use remaining_cost for that.
    total_cost: Mapped[object] = mapped_column(Money)
    # What the unsold part still carries. Null only on rows written before this
    # column existed; `ledger recompute` fills it.
    remaining_cost: Mapped[object | None] = mapped_column(Money, nullable=True)
    grandfathered_fmv: Mapped[object | None] = mapped_column(Price, nullable=True)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False)


class LotConsumption(Base):
    """One row per (sell, lot) FIFO match. Derived; rebuilt by recompute."""

    __tablename__ = "lot_consumptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sell_txn_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"))
    tax_lot_id: Mapped[str] = mapped_column(ForeignKey("tax_lots.id"))
    quantity: Mapped[object] = mapped_column(Quantity)
    proceeds: Mapped[object] = mapped_column(Money)
    cost_basis: Mapped[object] = mapped_column(Money)
    realized_gain: Mapped[object] = mapped_column(Money)
    holding_days: Mapped[int] = mapped_column(Integer)
    # gain_type and tax_rule_version are populated by the Phase 4 tax engine.
    gain_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    tax_rule_version: Mapped[str | None] = mapped_column(String(30), nullable=True)
