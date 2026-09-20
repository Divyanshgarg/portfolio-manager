from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base, Money, Price, Quantity


class Transaction(Base):
    """Append-only. Never UPDATE, never DELETE — corrections are reversing rows."""

    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    instrument_id: Mapped[str | None] = mapped_column(
        ForeignKey("instruments.id"), nullable=True
    )
    txn_type: Mapped[str] = mapped_column(String(20))
    trade_date: Mapped[date] = mapped_column(Date)
    settlement_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    quantity: Mapped[object] = mapped_column(Quantity, default=0)
    price: Mapped[object] = mapped_column(Price, default=0)
    gross_amount: Mapped[object] = mapped_column(Money, default=0)
    fees: Mapped[object] = mapped_column(Money, default=0)
    taxes: Mapped[object] = mapped_column(Money, default=0)
    net_amount: Mapped[object] = mapped_column(Money, default=0)

    currency: Mapped[str] = mapped_column(String(3), default="INR")
    fx_rate: Mapped[object] = mapped_column(Price, default=1)

    ratio_from: Mapped[int | None] = mapped_column(nullable=True)
    ratio_to: Mapped[int | None] = mapped_column(nullable=True)

    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="MANUAL")
    external_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reverses_txn_id: Mapped[str | None] = mapped_column(
        ForeignKey("transactions.id"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_txn_replay", "instrument_id", "account_id", "trade_date"),
        Index("ix_txn_external_ref", "external_ref", unique=True,
              postgresql_where=external_ref.isnot(None)),
    )
