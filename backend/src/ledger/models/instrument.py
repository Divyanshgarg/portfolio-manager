from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    isin: Mapped[str | None] = mapped_column(String(12), unique=True, nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(10), nullable=True)
    amfi_scheme_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    asset_class: Mapped[str] = mapped_column(String(20))
    sub_class: Mapped[str | None] = mapped_column(String(30), nullable=True)
    valuation_method: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
