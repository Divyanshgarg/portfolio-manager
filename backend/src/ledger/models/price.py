from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base
from ledger.models.base import Price as PriceNumeric


class DailyPrice(Base):
    """An as-traded close or NAV. Never adjusted for a corporate action.

    The ledger applies splits and bonuses to quantity, so an adjusted price
    would count each one twice. See the Phase 2a spec §2.

    Reference data rather than a ledger: re-fetching a day replaces its row,
    so this table deliberately has no append-only trigger.
    """

    __tablename__ = "prices"

    instrument_id: Mapped[str] = mapped_column(
        ForeignKey("instruments.id"), primary_key=True
    )
    price_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[object] = mapped_column(PriceNumeric)
    source: Mapped[str] = mapped_column(String(20))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PriceFetchLog(Base):
    """Which dates each source has already been asked about.

    What makes backfill resumable: a date recorded `ok` or `no_trading` is
    skipped next time, while `failed` is retried.
    """

    __tablename__ = "price_fetch_log"

    source: Mapped[str] = mapped_column(String(20), primary_key=True)
    fetch_date: Mapped[date] = mapped_column(Date, primary_key=True)
    outcome: Mapped[str] = mapped_column(String(12))
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
