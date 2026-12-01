from datetime import date
from decimal import Decimal

from ledger.models import Transaction
from ledger.repositories.transactions import TransactionRepository


def txn(txn_id, day, qty, px, **kw):
    return Transaction(
        id=txn_id, account_id="ACC1", instrument_id="HDFCBANK",
        txn_type=kw.pop("txn_type", "BUY"), trade_date=day,
        quantity=Decimal(qty), price=Decimal(px),
        gross_amount=Decimal(qty) * Decimal(px),
        fees=Decimal("0"), taxes=Decimal("0"),
        net_amount=Decimal(qty) * Decimal(px),
        currency="INR", source="MANUAL", **kw,
    )


def test_add_and_get(seeded):
    repo = TransactionRepository(seeded)
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40"))
    seeded.commit()

    got = repo.get("T1")
    assert got.quantity == Decimal("240.0000")
    assert got.price == Decimal("1102.4000")


def test_list_for_replay_is_ordered_by_trade_date(seeded):
    repo = TransactionRepository(seeded)
    repo.add(txn("T2", date(2023, 8, 8), "180", "1318.60"))
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40"))
    seeded.commit()

    assert [t.id for t in repo.list_for_replay()] == ["T1", "T2"]


def test_list_for_replay_filters_by_instrument(seeded):
    from ledger.models import Instrument

    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY",
                          name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    repo = TransactionRepository(seeded)
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40"))
    t2 = txn("T2", date(2021, 3, 12), "100", "900")
    t2.instrument_id = "INFY"
    repo.add(t2)
    seeded.commit()

    assert [t.id for t in repo.list_for_replay(instrument_id="INFY")] == ["T2"]


def test_list_active_excludes_inactive_accounts_and_orders_by_name(seeded):
    from ledger.models import Account
    from ledger.repositories.accounts import AccountRepository

    repo = AccountRepository(seeded)
    repo.add(Account(id="ACC3", name="Zerodha", institution="Zerodha",
                     account_type="DEMAT", currency="INR", is_active=True))
    repo.add(Account(id="ACC2", name="Axis savings", institution="Axis Bank",
                     account_type="SAVINGS", currency="INR", is_active=True))
    repo.add(Account(id="ACC9", name="Closed demat", institution="Old broker",
                     account_type="DEMAT", currency="INR", is_active=False))
    seeded.commit()

    names = [a.name for a in repo.list_active()]
    assert "Closed demat" not in names
    assert names == sorted(names), "list_active must order by name"
    assert {"Axis savings", "Zerodha"} <= set(names)


def test_by_isin_finds_an_instrument_and_returns_none_when_absent(seeded):
    from ledger.repositories.instruments import InstrumentRepository

    repo = InstrumentRepository(seeded)

    found = repo.by_isin("INE040A01034")
    assert found is not None and found.id == "HDFCBANK"
    assert repo.by_isin("INE999999999") is None


def test_external_ref_dedupe_check(seeded):
    repo = TransactionRepository(seeded)
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40", external_ref="zer:abc123"))
    seeded.commit()

    assert repo.exists_external_ref("zer:abc123") is True
    assert repo.exists_external_ref("zer:nope") is False


def test_find_reversal_of_returns_the_reversing_entry_id_or_none(seeded):
    repo = TransactionRepository(seeded)
    original = txn("T1", date(2021, 3, 12), "240", "1102.40")
    repo.add(original)
    seeded.commit()
    assert repo.find_reversal_of("T1") is None

    mirror = txn("T2", date(2021, 3, 12), "240", "1102.40")
    mirror.reverses_txn_id = "T1"
    repo.add(mirror)
    seeded.commit()

    assert repo.find_reversal_of("T1") == "T2"
    assert repo.find_reversal_of("T2") is None


def test_list_transacted_account_ids_is_distinct_sorted_and_date_bounded(seeded):
    from ledger.models import Account

    seeded.add(Account(id="ACC2", name="Upstox", institution="Upstox",
                       account_type="DEMAT", currency="INR"))
    seeded.commit()

    repo = TransactionRepository(seeded)
    for i, (acct, day) in enumerate([
        ("ACC1", date(2021, 3, 12)),
        ("ACC1", date(2022, 1, 1)),   # same account twice -> must dedupe
        ("ACC2", date(2022, 6, 1)),
        ("ACC1", date(2027, 1, 1)),   # after the cutoff -> must be excluded
    ]):
        row = txn(f"X{i}", day, "10", "100")
        row.account_id = acct
        repo.add(row)
    seeded.commit()

    got = repo.list_transacted_account_ids("HDFCBANK", date(2026, 1, 1))
    assert got == ["ACC1", "ACC2"]
    assert repo.list_transacted_account_ids("HDFCBANK", date(2020, 1, 1)) == []


def _live_fixture(seeded):
    from ledger.domain.enums import TxnType
    from ledger.services.ledger_service import LedgerService

    svc = LedgerService(seeded)
    kept = svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                    trade_date=date(2021, 3, 12), quantity=Decimal("10"),
                    price=Decimal("100"), import_batch_id="B1")
    undone = svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                      trade_date=date(2021, 3, 13), quantity=Decimal("5"),
                      price=Decimal("100"), import_batch_id="B2")
    svc.reverse(undone.id, "test")
    seeded.commit()
    return kept


def test_live_in_account_excludes_reversed_and_their_mirrors(seeded):
    kept = _live_fixture(seeded)
    live = TransactionRepository(seeded).live_in_account("ACC1")
    assert [t.id for t in live] == [kept.id]


def test_live_in_batch_applies_the_same_filter(seeded):
    kept = _live_fixture(seeded)
    repo = TransactionRepository(seeded)
    assert [t.id for t in repo.live_in_batch("B1")] == [kept.id]
    assert repo.live_in_batch("B2") == []


def test_free_external_ref_appends_a_counter_until_unused(seeded):
    repo = TransactionRepository(seeded)
    assert repo.free_external_ref("x") == "x"
    repo.add(txn("T1", date(2021, 3, 12), "1", "1", external_ref="x"))
    seeded.commit()
    assert repo.free_external_ref("x") == "x~2"
    repo.add(txn("T2", date(2021, 3, 12), "1", "1", external_ref="x~2"))
    seeded.commit()
    assert repo.free_external_ref("x") == "x~3"
