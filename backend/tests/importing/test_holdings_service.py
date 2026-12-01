from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from ledger.domain.enums import TxnType
from ledger.importing.holdings_service import (
    ImportBlocked,
    ImportNotFound,
    UndoBlocked,
    commit_holdings_import,
    undo_import,
)
from ledger.importing.zerodha_holdings import HoldingRow, HoldingsSnapshot
from ledger.models import DailyValuation, ImportBatch, Instrument, Transaction
from ledger.pricing.amfi import SchemeInfo
from ledger.repositories.transactions import TransactionRepository
from ledger.services.ledger_service import LedgerService
from ledger.services.portfolio import PortfolioService

TODAY = date(2026, 12, 1)
AS_OF = date(2026, 11, 29)
FUND_ISIN = "INF879O01027"
NOTES = "Opening balance from Zerodha holdings as on 2026-11-29"


def eq(symbol, isin, qty, price, long_term=None, row=24):
    lt = None if long_term is None else Decimal(long_term)
    return HoldingRow("equity", row, symbol, isin, "Banks", Decimal(qty), Decimal(price), lt, ())


def mf(qty="12.3450", price="80.1234"):
    return HoldingRow("mf", 12, "Parag Parikh Flexi Cap", FUND_ISIN, "Equity - Flexi Cap",
                      Decimal(qty), Decimal(price), None, ())  # fmt: skip


def snap(*rows):
    invested = {sheet: sum((r.quantity * r.average_price for r in rows if r.sheet == sheet),
                           Decimal("0")) for sheet in ("equity", "mf")}  # fmt: skip
    return HoldingsSnapshot("AB1234", AS_OF, tuple(rows), (), invested)


def schemes():
    return {FUND_ISIN: SchemeInfo(code="122639", name="Parag Parikh Flexi Cap Fund - Direct")}


def standard():
    return snap(
        eq("HDFCBANK", "INE040A01034", "10.0000", "1551.9500", long_term="4.0000"),
        eq("INFY", "INE009A01021", "5", "1450.50", row=25),
        mf(),
    )


def commit(session, snapshot, account="ACC1"):
    return commit_holdings_import(session, snapshot, account, file_name="holdings.xlsx",
                                  today=TODAY, scheme_lookup=schemes)  # fmt: skip


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_commit_books_one_buy_per_holding(seeded):
    result = commit(seeded, standard())
    batch = result.batch

    txns = seeded.scalars(select(Transaction).order_by(Transaction.external_ref)).all()
    assert len(txns) == 3
    for t in txns:
        assert t.txn_type == TxnType.BUY.value
        assert t.source == "IMPORT"
        assert t.import_batch_id == batch.id
        assert t.notes == NOTES
        assert t.trade_date == AS_OF
        assert t.fees == 0 and t.taxes == 0
    assert {t.external_ref for t in txns} == {
        "zerodha-holdings:AB1234:2026-11-29:INE040A01034",
        "zerodha-holdings:AB1234:2026-11-29:INE009A01021",
        f"zerodha-holdings:AB1234:2026-11-29:{FUND_ISIN}",
    }

    held = {h.instrument_id: h for h in PortfolioService(seeded).holdings(TODAY)}
    assert held["HDFCBANK"].quantity == Decimal("10")
    assert held["HDFCBANK"].cost_basis == Decimal("15519.50")
    infy = seeded.scalar(select(Instrument).where(Instrument.isin == "INE009A01021"))
    fund = seeded.scalar(select(Instrument).where(Instrument.isin == FUND_ISIN))
    assert held[infy.id].quantity == Decimal("5")
    assert held[infy.id].cost_basis == Decimal("7252.50")
    assert held[fund.id].quantity == Decimal("12.3450")
    assert held[fund.id].cost_basis == Decimal("989.12")

    assert set(result.created_instrument_ids) == {infy.id, fund.id}
    assert (infy.symbol, infy.exchange, infy.valuation_method, infy.currency) == (
        "INFY",
        "NSE",
        "MARKET_PRICE",
        "INR",
    )
    assert (fund.amfi_scheme_code, fund.name, fund.asset_class) == (
        "122639",
        "Parag Parikh Flexi Cap Fund - Direct",
        "EQUITY",
    )

    stored = seeded.get(ImportBatch, batch.id)
    assert (stored.source, stored.account_id, stored.client_id, stored.as_of,
            stored.file_name, stored.undone_at) == (
        "zerodha_holdings", "ACC1", "AB1234", AS_OF, "holdings.xlsx", None)  # fmt: skip
    assert stored.rows[0]["long_term_quantity"] == "4.0000"
    assert stored.rows[0]["quantity"] == "10.0000"
    assert stored.rows[0]["average_price"] == "1551.9500"
    assert stored.rows[1]["long_term_quantity"] is None

    # The valuation series was rebuilt in the same transaction.
    assert count(seeded, DailyValuation) > 0


def test_same_isin_twice_creates_one_instrument_and_two_buys(seeded):
    result = commit(seeded, snap(
        eq("INFY", "INE009A01021", "5", "1450.50", row=24),
        eq("INFY", "INE009A01021", "3", "1500.00", row=25),
    ))  # fmt: skip

    assert len(result.created_instrument_ids) == 1
    assert count(seeded, Instrument) == 2  # HDFCBANK + INFY
    refs = sorted(t.external_ref for t in seeded.scalars(select(Transaction)))
    base = "zerodha-holdings:AB1234:2026-11-29:INE009A01021"
    assert refs == [base, f"{base}~2"]
    (infy,) = PortfolioService(seeded).holdings(TODAY)
    assert infy.quantity == Decimal("8")


def test_second_commit_is_refused_and_ledger_unchanged(seeded):
    commit(seeded, standard())
    before = (count(seeded, Transaction), count(seeded, Instrument), count(seeded, ImportBatch))

    with pytest.raises(ImportBlocked) as exc:
        commit(seeded, standard())

    assert any("already has transactions" in m for m in exc.value.messages)
    assert (count(seeded, Transaction), count(seeded, Instrument),
            count(seeded, ImportBatch)) == before  # fmt: skip


def test_failure_mid_commit_leaves_nothing_behind(seeded, monkeypatch):
    real_book = LedgerService.book
    calls = {"n": 0}

    def flaky(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk on fire")
        return real_book(self, *args, **kwargs)

    monkeypatch.setattr(LedgerService, "book", flaky)
    with pytest.raises(RuntimeError, match="disk on fire"):
        commit(seeded, standard())

    assert count(seeded, Transaction) == 0
    assert count(seeded, ImportBatch) == 0
    assert seeded.scalars(select(Instrument.id)).all() == ["HDFCBANK"]
    assert count(seeded, DailyValuation) == 0


def test_undo_reverses_every_row_and_allows_a_fresh_import(seeded):
    batch = commit(seeded, standard()).batch

    undone = undo_import(seeded, batch.id, today=TODAY)

    assert undone.undone_at is not None
    assert seeded.get(ImportBatch, batch.id).undone_at is not None
    repo = TransactionRepository(seeded)
    assert repo.live_in_account("ACC1") == []
    reversals = seeded.scalars(
        select(Transaction).where(Transaction.reverses_txn_id.is_not(None))
    ).all()
    assert len(reversals) == 3
    assert all(r.notes.endswith(f"undo import {batch.id}") for r in reversals)
    assert PortfolioService(seeded).holdings(TODAY) == []
    assert count(seeded, DailyValuation) == 0  # the series was rebuilt from as_of

    again = commit(seeded, standard()).batch
    refs = [t.external_ref for t in repo.live_in_batch(again.id)]
    assert len(refs) == 3 and all(r.endswith("~2") for r in refs)


def test_undo_after_a_manual_sale_is_refused(seeded):
    batch = commit(seeded, standard()).batch
    LedgerService(seeded).book("ACC1", "HDFCBANK", TxnType.SELL, TODAY,
                               Decimal("2"), Decimal("1600"))  # fmt: skip
    seeded.commit()
    before = count(seeded, Transaction)

    with pytest.raises(
        UndoBlocked, match="Reverse the transactions entered after this import first."
    ):
        undo_import(seeded, batch.id, today=TODAY)

    assert count(seeded, Transaction) == before
    assert seeded.get(ImportBatch, batch.id).undone_at is None


def test_second_undo_is_refused(seeded):
    batch = commit(seeded, standard()).batch
    undo_import(seeded, batch.id, today=TODAY)
    before = count(seeded, Transaction)

    with pytest.raises(UndoBlocked, match="This import was already undone."):
        undo_import(seeded, batch.id, today=TODAY)
    assert count(seeded, Transaction) == before


def test_undo_unknown_batch(seeded):
    with pytest.raises(ImportNotFound):
        undo_import(seeded, "no-such-batch", today=TODAY)
