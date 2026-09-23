from datetime import date

from sqlalchemy import Date, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base, Money, Quantity
from ledger.models.base import Price as PriceNumeric


class DailyValuation(Base):
    """One position's value on one calendar day.

    Derived state, like tax_lots: dropped and rebuilt from the ledger and the
    price store by `ledger valuations rebuild`. Never edit it by hand.
    """

    __tablename__ = "daily_valuations"

    valuation_date: Mapped[date] = mapped_column(Date, primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    quantity: Mapped[object] = mapped_column(Quantity)
    # Null when there is no price on or before the date; the row still exists.
    price: Mapped[object | None] = mapped_column(PriceNumeric, nullable=True)
    price_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    market_value: Mapped[object | None] = mapped_column(Money, nullable=True)
    # The REMAINING cost, from the replay.
    cost_basis: Mapped[object] = mapped_column(Money)
    unrealized_gain: Mapped[object | None] = mapped_column(Money, nullable=True)
