from decimal import Decimal

import pytest
from sqlalchemy import inspect, text

from ledger.db import SessionLocal, engine
from ledger.models import Account, Base, Instrument, Transaction


def test_all_tables_are_created():
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert {
        "accounts",
        "instruments",
        "transactions",
        "tax_lots",
        "lot_consumptions",
        "corporate_actions",
    } <= names


def test_money_columns_are_numeric_not_float():
    Base.metadata.create_all(engine)
    cols = {c["name"]: c for c in inspect(engine).get_columns("transactions")}
    for name in ("quantity", "price", "gross_amount", "fees", "taxes", "net_amount"):
        assert "NUMERIC" in str(cols[name]["type"]).upper(), name


def test_decimal_survives_a_round_trip_without_precision_loss():
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        # TRUNCATE, not DELETE — the append-only trigger blocks row deletes.
        s.execute(text("TRUNCATE transactions, instruments, accounts CASCADE"))
        s.commit()

        acc = Account(id="ACC1", name="Zerodha", institution="Zerodha",
                      account_type="DEMAT", currency="INR")
        inst = Instrument(id="HDFCBANK", isin="INE040A01034", symbol="HDFCBANK",
                          name="HDFC Bank", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR")
        s.add_all([acc, inst])
        s.flush()

        s.add(Transaction(
            id="T1", account_id="ACC1", instrument_id="HDFCBANK",
            txn_type="BUY", trade_date="2021-03-12",
            quantity=Decimal("240.0000"), price=Decimal("1102.4000"),
            gross_amount=Decimal("264576.00"), fees=Decimal("0.00"),
            taxes=Decimal("0.00"), net_amount=Decimal("264576.00"),
            currency="INR", source="MANUAL",
        ))
        s.commit()

        got = s.get(Transaction, "T1")
        assert got.price == Decimal("1102.4000")
        assert got.net_amount == Decimal("264576.00")
        assert isinstance(got.price, Decimal)


def test_transactions_cannot_be_updated_or_deleted():
    """The guard is a row-level trigger, so it only fires when a row matches.

    This test depends on the row inserted by the round-trip test above; asserting
    against an empty table would pass without the trigger existing at all.
    """
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        assert s.get(Transaction, "T1") is not None, "precondition: T1 must exist"

    with SessionLocal() as s:
        with pytest.raises(Exception, match="append-only"):
            s.execute(text("UPDATE transactions SET quantity = 1 WHERE id = 'T1'"))
            s.commit()

    with SessionLocal() as s:
        with pytest.raises(Exception, match="append-only"):
            s.execute(text("DELETE FROM transactions WHERE id = 'T1'"))
            s.commit()


def test_import_batches_table_exists_with_its_partial_index():
    names = inspect(engine).get_table_names()
    assert "import_batches" in names
    indexes = {i["name"] for i in inspect(engine).get_indexes("import_batches")}
    assert "ix_import_batches_client_live" in indexes
