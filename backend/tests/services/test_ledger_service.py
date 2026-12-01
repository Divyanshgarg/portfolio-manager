from datetime import date
from decimal import Decimal

import pytest

from ledger.domain.enums import TxnType
from ledger.services.ledger_service import (
    AlreadyReversed,
    DuplicateExternalRef,
    LedgerService,
    TransactionNotFound,
)


def test_book_computes_amounts_and_persists(seeded):
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
        trade_date=date(2021, 3, 12), quantity=Decimal("240"),
        price=Decimal("1102.40"), fees=Decimal("24.50"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("264576.00")
    assert t.net_amount == Decimal("264600.50")  # buy: fees add to outlay


def test_sell_nets_fees_out_of_proceeds(seeded):
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("240"),
             price=Decimal("1102.40"))
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
        trade_date=date(2026, 9, 19), quantity=Decimal("100"),
        price=Decimal("1542.80"), fees=Decimal("30.00"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("154280.00")
    assert t.net_amount == Decimal("154250.00")


def test_duplicate_external_ref_is_rejected(seeded):
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("10"),
             price=Decimal("100"), external_ref="zer:abc")
    seeded.commit()

    with pytest.raises(DuplicateExternalRef, match="zer:abc"):
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                 trade_date=date(2021, 3, 12), quantity=Decimal("10"),
                 price=Decimal("100"), external_ref="zer:abc")


def test_reverse_creates_a_mirror_row_and_leaves_the_original(seeded):
    svc = LedgerService(seeded)
    original = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                        txn_type=TxnType.BUY, trade_date=date(2021, 3, 12),
                        quantity=Decimal("240"), price=Decimal("1102.40"))
    seeded.commit()

    rev = svc.reverse(original.id, reason="wrong quantity")
    seeded.commit()

    assert rev.reverses_txn_id == original.id
    assert rev.quantity == original.quantity
    assert rev.txn_type == original.txn_type
    assert "wrong quantity" in rev.notes
    # the original is still there, untouched
    assert svc.repo.get(original.id).quantity == Decimal("240.0000")


def test_a_transaction_cannot_be_reversed_twice(seeded):
    svc = LedgerService(seeded)
    original = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                        txn_type=TxnType.BUY, trade_date=date(2021, 3, 12),
                        quantity=Decimal("10"), price=Decimal("100"))
    seeded.commit()
    svc.reverse(original.id, reason="first")
    seeded.commit()

    with pytest.raises(AlreadyReversed):
        svc.reverse(original.id, reason="second")


def test_reversing_an_unknown_transaction_raises(seeded):
    svc = LedgerService(seeded)
    with pytest.raises(TransactionNotFound):
        svc.reverse("nope", reason="x")


def test_float_inputs_are_rejected_at_the_service_boundary(seeded):
    svc = LedgerService(seeded)
    with pytest.raises(TypeError, match="float"):
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                 trade_date=date(2021, 3, 12), quantity=Decimal("10"), price=100.5)


def test_applying_a_split_books_one_transaction_per_holding_account(seeded):
    from ledger.models import Account, CorporateAction

    seeded.add(Account(id="ACC2", name="Upstox", institution="Upstox",
                       account_type="DEMAT", currency="INR"))
    seeded.commit()

    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("100"),
             price=Decimal("1000"))
    svc.book(account_id="ACC2", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("50"),
             price=Decimal("1000"))
    seeded.commit()

    action = CorporateAction(id="CA1", instrument_id="HDFCBANK", action_type="SPLIT",
                             ex_date=date(2024, 1, 1), ratio_from=1, ratio_to=5)
    seeded.add(action)
    seeded.commit()

    booked = svc.apply_corporate_action(action)
    seeded.commit()

    assert len(booked) == 2
    assert {t.account_id for t in booked} == {"ACC1", "ACC2"}
    assert all(t.txn_type == "SPLIT" for t in booked)
    assert all(t.ratio_from == 1 and t.ratio_to == 5 for t in booked)


def test_applying_the_same_action_twice_books_nothing_the_second_time(seeded):
    from ledger.models import CorporateAction

    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("100"),
             price=Decimal("1000"))
    seeded.commit()

    action = CorporateAction(id="CA1", instrument_id="HDFCBANK", action_type="BONUS",
                             ex_date=date(2024, 1, 1), ratio_from=1, ratio_to=1)
    seeded.add(action)
    seeded.commit()

    assert len(svc.apply_corporate_action(action)) == 1
    seeded.commit()
    assert svc.apply_corporate_action(action) == []


def test_a_dividend_nets_tds_out_of_the_amount_received(seeded):
    """The gap this closes: gross came from quantity * price, which a cash
    event does not have, so a dividend recorded as its own TDS."""
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.DIVIDEND,
        trade_date=date(2026, 6, 1), quantity=Decimal("0"), price=Decimal("0"),
        amount=Decimal("5000"), taxes=Decimal("500"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("5000.00")
    assert t.net_amount == Decimal("4500.00")


def test_a_contribution_adds_its_fee_to_the_outlay(seeded):
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id=None, txn_type=TxnType.CONTRIBUTION,
        trade_date=date(2026, 6, 1), quantity=Decimal("0"), price=Decimal("0"),
        amount=Decimal("10000"), fees=Decimal("50"),
    )
    seeded.commit()

    assert t.net_amount == Decimal("10050.00")


def test_an_explicit_amount_overrides_quantity_times_price(seeded):
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.INTEREST,
        trade_date=date(2026, 6, 1), quantity=Decimal("99"), price=Decimal("99"),
        amount=Decimal("123.45"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("123.45")


def test_a_reversing_entry_cannot_itself_be_reversed(seeded):
    """Reversing a reversal writes an audit row with no effect: replay drops
    any row carrying reverses_txn_id, so it never restores the original.
    The primitive for undoing a correction is booking a fresh entry."""
    svc = LedgerService(seeded)
    original = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                        txn_type=TxnType.BUY, trade_date=date(2021, 3, 12),
                        quantity=Decimal("10"), price=Decimal("100"))
    seeded.commit()
    mirror = svc.reverse(original.id, reason="wrong quantity")
    seeded.commit()

    with pytest.raises(ValueError, match="itself a reversing entry"):
        svc.reverse(mirror.id, reason="changed my mind")


def test_an_unsupported_corporate_action_type_is_rejected(seeded):
    from ledger.models import CorporateAction

    svc = LedgerService(seeded)
    action = CorporateAction(id="CA9", instrument_id="HDFCBANK",
                             action_type="MERGER_IN", ex_date=date(2024, 1, 1),
                             ratio_from=1, ratio_to=1)
    seeded.add(action)
    seeded.commit()

    with pytest.raises(ValueError, match="not applicable in Phase 1"):
        svc.apply_corporate_action(action)


def test_an_action_on_an_unheld_instrument_books_nothing(seeded):
    from ledger.models import CorporateAction

    svc = LedgerService(seeded)
    action = CorporateAction(id="CA1", instrument_id="HDFCBANK", action_type="SPLIT",
                             ex_date=date(2024, 1, 1), ratio_from=1, ratio_to=5)
    seeded.add(action)
    seeded.commit()

    assert svc.apply_corporate_action(action) == []


def test_book_stores_the_import_batch_id(seeded):
    svc = LedgerService(seeded)
    t = svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                 trade_date=date(2021, 3, 12), quantity=Decimal("10"),
                 price=Decimal("100"), import_batch_id="B1")
    seeded.commit()

    assert t.import_batch_id == "B1"
