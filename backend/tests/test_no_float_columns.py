"""Money and quantity must be NUMERIC in every table, including new ones.

Phase 1's equivalent test checked one table and six hard-coded column names,
so any table added later went unchecked. This iterates the whole schema, in
both the ORM metadata and the live database.
"""

from sqlalchemy import Float, text

from ledger.db import engine
from ledger.models import Base


def test_no_orm_column_is_a_float():
    offenders = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, Float)
    ]
    assert offenders == []


def test_no_live_column_is_a_float():
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type IN ('real', 'double precision')"
        )).scalars().all()
    assert rows == []
