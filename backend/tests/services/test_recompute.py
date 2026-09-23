from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from ledger.domain.enums import TxnType
from ledger.models import LotConsumption, TaxLot
from ledger.services.ledger_service import LedgerService
from ledger.services.recompute import RecomputeService


def buy(svc, day, qty, px):
    return svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                    txn_type=TxnType.BUY, trade_date=day,
                    quantity=Decimal(qty), price=Decimal(px))


def test_rebuild_writes_one_lot_per_buy(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    buy(svc, date(2023, 8, 8), "180", "1318.60")
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.lots_written == 2
    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 2


def test_cost_per_unit_is_derived_from_total_cost_not_copied(seeded):
    """cost_per_unit is persisted for reporting; total_cost is authoritative.

    Setting cost_per_unit = total_cost survived mutation testing because no
    test asserted it. Includes a cost that does not divide evenly, to pin the
    4dp rounding rather than only the tidy case.
    """
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    seeded.commit()
    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.total_cost == Decimal("264576.00")
    assert lot.cost_per_unit == Decimal("1102.4000")
    assert lot.cost_per_unit != lot.total_cost


def test_cost_per_unit_rounds_to_four_places_when_it_does_not_divide(seeded):
    svc = LedgerService(seeded)
    # 3 units at 100.01 plus 1.00 of fees = 301.03, which is not divisible by 3.
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("3"),
             price=Decimal("100.01"), fees=Decimal("1"))
    seeded.commit()
    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.total_cost == Decimal("301.03")
    assert lot.cost_per_unit == Decimal("100.3433")


def test_a_same_day_buy_and_sell_rebuilds_rather_than_crashing(seeded):
    """The end-to-end form of the ordering defect.

    Both bookings return fine; the failure only appeared at rebuild, and an
    unscoped rebuild replays every instrument in one call, so one bad pair
    took the entire portfolio view down.
    """
    svc = LedgerService(seeded)
    buy(svc, date(2026, 1, 5), "100", "1000")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 1, 5), quantity=Decimal("40"),
             price=Decimal("1500"))
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.lots_written == 1
    assert report.consumptions_written == 1
    lot = seeded.scalar(select(TaxLot))
    assert lot.remaining_quantity == Decimal("60.0000")


def test_a_cash_event_with_no_instrument_produces_no_lot(seeded):
    """A cash-only row must not become a lot, and must not break the rebuild.

    ledger_events() filters NULL-instrument rows because LedgerEvent's
    instrument_id is non-optional and replay keys its working book on
    (account_id, instrument_id). books.setdefault runs for EVERY event
    regardless of type, so without the filter a None instrument id reaches
    that key and the closing sorted(books.items()) raises TypeError comparing
    None against a string. The filter is therefore load-bearing: it prevents a
    crash rather than a miscount, and this test fails against its removal.
    """
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id=None, txn_type=TxnType.INTEREST,
             trade_date=date(2021, 6, 1), quantity=Decimal("0"),
             price=Decimal("0"), amount=Decimal("50"))
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.lots_written == 1
    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 1
    assert seeded.scalar(select(TaxLot)).instrument_id == "HDFCBANK"


def test_rebuild_records_fifo_consumptions_for_a_sale(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    buy(svc, date(2023, 8, 8), "180", "1318.60")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 19), quantity=Decimal("300"),
             price=Decimal("1542.80"))
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.consumptions_written == 2
    rows = list(seeded.scalars(select(LotConsumption).order_by(LotConsumption.id)))
    assert sum(r.quantity for r in rows) == Decimal("300.0000")


def test_rebuild_is_idempotent(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    seeded.commit()

    rc = RecomputeService(seeded)
    rc.rebuild()
    seeded.commit()
    rc.rebuild()
    seeded.commit()

    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 1


def test_rebuild_after_a_reversal_reflects_the_corrected_state(seeded):
    svc = LedgerService(seeded)
    good = buy(svc, date(2021, 3, 12), "240", "1102.40")
    bad = buy(svc, date(2022, 1, 1), "999", "1.00")
    seeded.commit()
    svc.reverse(bad.id, reason="fat finger")
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lots = list(seeded.scalars(select(TaxLot)))
    assert len(lots) == 1
    assert lots[0].open_txn_id == good.id


def test_a_fully_sold_lot_is_written_as_closed(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 19), quantity=Decimal("240"),
             price=Decimal("1542.80"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.is_closed is True
    assert lot.remaining_quantity == Decimal("0.0000")
    assert lot.original_quantity == Decimal("240.0000")
    # A fully consumed lot's remaining cost is zero, never its acquisition
    # cost (240 x 1102.40 = 264576.00) -- pinned here at the persisted TaxLot,
    # not just at replay()'s pure LotRecord.
    assert lot.remaining_cost == Decimal("0.00")


def test_consumptions_link_back_to_the_sell_transaction(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    sell = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                    txn_type=TxnType.SELL, trade_date=date(2026, 9, 19),
                    quantity=Decimal("100"), price=Decimal("1542.80"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    row = seeded.scalar(select(LotConsumption))
    assert row.sell_txn_id == sell.id


def test_rebuilding_one_instrument_leaves_other_instruments_intact(seeded):
    """A scoped rebuild must not destroy derived state it is not rebuilding.

    The deletes were originally unconditional while the replay was scoped, so
    `recompute --instrument X` wiped every instrument's lots and rebuilt only
    X's. The ledger could restore them, but nothing said so at the time.
    """
    from sqlalchemy import func

    from ledger.models import Instrument

    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY",
                          name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()

    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id="INFY", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("50"),
             price=Decimal("900"))
    seeded.commit()

    rc = RecomputeService(seeded)
    rc.rebuild()
    seeded.commit()
    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 2

    rc.rebuild(instrument_id="HDFCBANK")
    seeded.commit()

    by_instrument = dict(
        seeded.execute(
            select(TaxLot.instrument_id, func.count()).group_by(TaxLot.instrument_id)
        ).all()
    )
    assert by_instrument == {"HDFCBANK": 1, "INFY": 1}


def test_remaining_quantity_reflects_partial_consumption(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 19), quantity=Decimal("100"),
             price=Decimal("1542.80"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.original_quantity == Decimal("240.0000")
    assert lot.remaining_quantity == Decimal("140.0000")
    assert lot.is_closed is False


def test_rebuild_persists_remaining_cost_beside_acquisition_cost(seeded):
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 1, 1), quantity=Decimal("3"),
             price=Decimal("1000"), fees=Decimal("1"))
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2022, 1, 1), quantity=Decimal("1"),
             price=Decimal("2000"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.total_cost == Decimal("3001.00")
    assert lot.remaining_cost == Decimal("2000.67")


def test_rebuild_persists_the_exact_fifo_remaining_cost_across_two_partial_sells(seeded):
    """Pins that recompute persists replay()'s exact remaining_cost rather than
    recomputing its own rounded proportional figure. The single-sell test
    above rounds identically after Postgres's NUMERIC(18,2) truncates on
    write; two sells make the rounded proportional formula diverge by a
    paisa -- see test_two_partial_sells_pin_the_exact_fifo_remaining_cost_not_a_rounded_proportion
    in test_replay.py for the arithmetic (2000.31 proportional vs 2000.30 exact).
    """
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 1, 1), quantity=Decimal("7"),
             price=Decimal("1000.01"), fees=Decimal("1"))
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2022, 1, 1), quantity=Decimal("2"),
             price=Decimal("2000"))
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2023, 1, 1), quantity=Decimal("3"),
             price=Decimal("2000"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.remaining_cost == Decimal("2000.30")
