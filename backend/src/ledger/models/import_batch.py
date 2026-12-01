from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base


class ImportBatch(Base):
    """One committed import. `rows` is the snapshot it was built from, with
    Decimals as strings, so an undo can say exactly what the file contained."""

    __tablename__ = "import_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    client_id: Mapped[str] = mapped_column(String(40))
    as_of: Mapped[date] = mapped_column(Date)
    file_name: Mapped[str] = mapped_column(String(255))
    committed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    undone_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rows: Mapped[list] = mapped_column(JSONB)

    __table_args__ = (
        Index("ix_import_batches_client_live", "client_id",
              postgresql_where=undone_at.is_(None)),
    )
