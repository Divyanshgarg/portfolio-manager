from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from ledger.domain.enums import AssetClass
from ledger.importing.holdings_plan import SchemeIndexUnavailable, plan_holdings_import
from ledger.importing.zerodha_holdings import HoldingRow, HoldingsSnapshot
from ledger.models import Account, ImportBatch, Transaction
from ledger.pricing.amfi import SchemeInfo

TODAY = date(2026, 12, 1)
FUND_ISIN = "INF879O01027"


def eq(symbol="INFY", isin="INE009A01021", qty="10", price="1450.50"):
    return HoldingRow("equity", 24, symbol, isin, "IT", Decimal(qty), Decimal(price), None, ())


def mf(isin=FUND_ISIN, category="Equity - Flexi Cap", symbol="Parag Parikh Flexi Cap"):
    return HoldingRow("mf", 12, symbol, isin, category, Decimal("10"), Decimal("80"), None, ())


def snap(*rows, as_of=TODAY, client="AB1234", invested=None):
    if invested is None:
        invested = {"equity": sum((r.quantity * r.average_price for r in rows
                                   if r.sheet == "equity"), Decimal("0")),
                    "mf": sum((r.quantity * r.average_price for r in rows
                               if r.sheet == "mf"), Decimal("0"))}  # fmt: skip
    return HoldingsSnapshot(client, as_of, tuple(rows), (), invested)


def lookup(schemes=None):
    return lambda: schemes if schemes is not None else {}


def no_lookup():
    raise AssertionError("scheme_lookup must not be called")


def plan(session, snapshot, scheme_lookup=lookup(), account="ACC1", **kw):
    return plan_holdings_import(session, snapshot, account, today=TODAY,
                                scheme_lookup=scheme_lookup, **kw)  # fmt: skip


def test_existing_isin_is_reused(seeded):
    p = plan(seeded, snap(eq("HDFCBANK", "INE040A01034")), no_lookup)
    assert p.holdings[0].instrument_id == "HDFCBANK"
    assert p.new_instruments == {}
    assert p.blocking == () and p.warnings == ()


def test_new_equity_instrument(seeded):
    p = plan(seeded, snap(eq()), no_lookup)
    new = p.new_instruments["INE009A01021"]
    assert (new.symbol, new.exchange, new.name, new.asset_class) == (
        "INFY", "NSE", "INFY", AssetClass.EQUITY)
    assert new.amfi_scheme_code is None and new.flags == ()
    assert p.holdings[0].instrument_id is None


def test_fund_found_in_lookup(seeded):
    schemes = {FUND_ISIN: SchemeInfo("122639", "Parag Parikh Flexi Cap Fund - Direct")}
    new = plan(seeded, snap(mf()), lookup(schemes)).new_instruments[FUND_ISIN]
    assert (new.name, new.amfi_scheme_code, new.symbol, new.exchange) == (
        "Parag Parikh Flexi Cap Fund - Direct", "122639", None, None)
    assert new.asset_class == AssetClass.EQUITY and new.flags == ()


def test_fund_missing_from_lookup_has_no_price_source(seeded):
    new = plan(seeded, snap(mf()), lookup({})).new_instruments[FUND_ISIN]
    assert (new.name, new.amfi_scheme_code, new.flags) == (
        "Parag Parikh Flexi Cap", None, ("no price source",))


@pytest.mark.parametrize("category,expected", [
    ("Debt - Liquid", AssetClass.DEBT), ("Hybrid - Arbitrage", AssetClass.HYBRID),
    ("Equity - ELSS", AssetClass.EQUITY)])  # fmt: skip
def test_fund_class_from_category(seeded, category, expected):
    schemes = {FUND_ISIN: SchemeInfo("1", "F")}
    new = plan(seeded, snap(mf(category=category)), lookup(schemes)).new_instruments[FUND_ISIN]
    assert new.asset_class == expected and new.flags == ()


def test_unknown_category_flags_and_override_clears(seeded):
    schemes = {FUND_ISIN: SchemeInfo("1", "F")}
    s = snap(mf(category="Others - Index Funds/ETFs"))
    new = plan(seeded, s, lookup(schemes)).new_instruments[FUND_ISIN]
    assert new.asset_class == AssetClass.EQUITY and new.flags == ("check asset class",)
    over = plan(seeded, s, lookup(schemes), asset_classes={FUND_ISIN: AssetClass.GOLD})
    new = over.new_instruments[FUND_ISIN]
    assert new.asset_class == AssetClass.GOLD and new.flags == ()


def test_override_ignored_for_existing_instrument(seeded):
    p = plan(seeded, snap(eq("HDFCBANK", "INE040A01034")), no_lookup,
             asset_classes={"INE040A01034": AssetClass.GOLD})  # fmt: skip
    assert p.new_instruments == {}


def test_equity_only_snapshot_never_calls_lookup(seeded):
    plan(seeded, snap(eq()), no_lookup)


def test_lookup_not_called_when_fund_exists(seeded):
    from ledger.models import Instrument
    seeded.add(Instrument(id="PPFC", isin=FUND_ISIN, name="PPFC", asset_class="EQUITY",
                          valuation_method="NAV_STATEMENT", currency="INR"))
    seeded.commit()
    p = plan(seeded, snap(mf()), no_lookup)
    assert p.holdings[0].instrument_id == "PPFC"


def test_lookup_called_once_for_many_funds(seeded):
    calls = []

    def counting():
        calls.append(1)
        return {}

    plan(seeded, snap(mf(), mf(isin="INF000000001", symbol="B")), counting)
    assert len(calls) == 1


def test_lookup_failure_is_scheme_index_unavailable(seeded):
    def boom():
        raise OSError("offline")

    with pytest.raises(SchemeIndexUnavailable) as exc:
        plan(seeded, snap(mf()), boom)
    assert str(exc.value) == "Could not reach AMFI to identify your funds. Try again when online."


def test_totals_equal_sum_of_costs(seeded):
    p = plan(seeded, snap(eq(), eq("TCS", "INE467B01029", "3", "3000.333")), no_lookup)
    assert [h.cost for h in p.holdings] == [Decimal("14505.00"), Decimal("9000.999").quantize(Decimal("0.01"))]
    assert p.totals["equity"] == sum(h.cost for h in p.holdings)
    assert p.totals["mf"] == Decimal("0")


def test_missing_or_non_demat_account_blocks_but_still_lists(seeded):
    seeded.add(Account(id="SAV", name="Savings", institution="B", account_type="SAVINGS",
                       currency="INR"))
    seeded.commit()
    for account in ("NOPE", "SAV"):
        p = plan(seeded, snap(eq()), no_lookup, account=account)
        assert p.blocking == ("Choose a demat account.",)
        assert len(p.holdings) == 1 and "INE009A01021" in p.new_instruments


def test_non_empty_account_blocks(seeded):
    seeded.add(Transaction(id="T1", account_id="ACC1", instrument_id="HDFCBANK",
                           txn_type="BUY", trade_date=date(2026, 1, 1)))
    seeded.commit()
    assert plan(seeded, snap(eq()), no_lookup).blocking == (
        "This account already has transactions. "
        "Holdings can only be imported into an empty account.",)


def _batch(account_id, client="AB1234", undone=None):
    return ImportBatch(id="B-" + account_id, source="zerodha_holdings", account_id=account_id,
                       client_id=client, as_of=TODAY, file_name="h.xlsx", rows=[],
                       undone_at=undone)  # fmt: skip


def test_client_already_imported_elsewhere_blocks(seeded):
    seeded.add(Account(id="ACC2", name="Old demat", institution="Z", account_type="DEMAT",
                       currency="INR"))
    seeded.add(_batch("ACC2"))
    seeded.commit()
    assert plan(seeded, snap(eq()), no_lookup).blocking == (
        "Holdings for Zerodha client AB1234 are already imported into Old demat.",)


def test_client_check_ignores_undone_other_client_and_same_account(seeded):
    seeded.add(Account(id="ACC2", name="Old demat", institution="Z", account_type="DEMAT",
                       currency="INR"))
    seeded.add(_batch("ACC2", undone=datetime(2026, 11, 1, tzinfo=timezone.utc)))
    seeded.commit()
    assert plan(seeded, snap(eq()), no_lookup).blocking == ()
    seeded.add(_batch("ACC1"))
    seeded.commit()
    assert plan(seeded, snap(eq()), no_lookup).blocking == ()
    assert plan(seeded, snap(eq(), client="ZZ9999"), no_lookup, account="ACC2").blocking == ()


def test_client_check_still_names_other_account_when_account_invalid(seeded):
    seeded.add(_batch("ACC1"))
    seeded.commit()
    assert plan(seeded, snap(eq()), no_lookup, account="NOPE").blocking == (
        "Choose a demat account.",
        "Holdings for Zerodha client AB1234 are already imported into Zerodha.")


def test_future_statement_date_blocks(seeded):
    p = plan(seeded, snap(eq(), as_of=date(2026, 12, 2)), no_lookup)
    assert p.blocking == ("The statement date 2026-12-02 is in the future.",)


def test_stale_report_warns_only_past_seven_days(seeded):
    assert plan(seeded, snap(eq(), as_of=date(2026, 11, 24)), no_lookup).warnings == ()
    p = plan(seeded, snap(eq(), as_of=date(2026, 11, 23)), no_lookup)
    assert p.warnings == (
        "This report is from 2026-11-23. Export a fresh one for an accurate starting point.",)


def test_totals_mismatch_warns_per_sheet(seeded):
    schemes = {FUND_ISIN: SchemeInfo("1", "F")}
    s = snap(eq(), mf(), invested={"equity": Decimal("14505.00"), "mf": Decimal("1000.00")})
    assert plan(seeded, s, lookup(schemes)).warnings == (
        "Mutual fund cost adds up to ₹800.00, but the report says ₹1,000.00.",)
    s = snap(eq(), invested={"equity": Decimal("20000.00"), "mf": Decimal("0")})
    assert plan(seeded, s, no_lookup).warnings == (
        "Equity cost adds up to ₹14,505.00, but the report says ₹20,000.00.",)


def test_totals_within_a_rupee_do_not_warn(seeded):
    s = snap(eq(), invested={"equity": Decimal("14506.00"), "mf": Decimal("0")})
    assert plan(seeded, s, no_lookup).warnings == ()


def test_a_plan_with_no_holdings_is_blocked(seeded):
    p = plan(seeded, snap(), no_lookup)
    assert p.holdings == ()
    assert "Nothing to import: every row was skipped." in p.blocking
