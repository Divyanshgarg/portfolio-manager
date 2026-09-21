from ledger.domain.enums import (
    QUANTITY_DECREASING,
    QUANTITY_INCREASING,
    RECEIPTS,
    AccountType,
    AssetClass,
    TxnType,
    ValuationMethod,
)


def test_enums_are_string_valued_for_clean_db_storage():
    assert AssetClass.EQUITY.value == "EQUITY"
    assert AccountType.DEMAT.value == "DEMAT"
    assert ValuationMethod.MARKET_PRICE.value == "MARKET_PRICE"


def test_str_and_fstring_yield_the_bare_value_not_the_member_repr():
    # With `class X(str, Enum)` these yield "AssetClass.EQUITY", which is
    # how a member ends up written into a log line or a query. StrEnum
    # gives the bare value, which is what the database should store.
    assert str(AssetClass.EQUITY) == "EQUITY"
    assert f"{AccountType.DEMAT}" == "DEMAT"
    assert "%s" % TxnType.BUY == "BUY"
    assert AssetClass.EQUITY == "EQUITY"
    assert isinstance(AssetClass.EQUITY, str)


def test_quantity_increasing_and_decreasing_are_disjoint():
    assert QUANTITY_INCREASING.isdisjoint(QUANTITY_DECREASING)


def test_buy_increases_and_sell_decreases():
    assert TxnType.BUY in QUANTITY_INCREASING
    assert TxnType.BONUS in QUANTITY_INCREASING
    assert TxnType.SELL in QUANTITY_DECREASING


def test_cash_flow_types_move_no_quantity():
    for t in (TxnType.DIVIDEND, TxnType.INTEREST, TxnType.FEE, TxnType.TAX):
        assert t not in QUANTITY_INCREASING
        assert t not in QUANTITY_DECREASING


def test_split_is_neither_since_it_rescales_existing_lots():
    assert TxnType.SPLIT not in QUANTITY_INCREASING
    assert TxnType.SPLIT not in QUANTITY_DECREASING


def test_receipts_covers_sales_and_cash_inflows():
    """Fees reduce what arrives on a receipt, rather than adding to an outlay.

    A dividend with TDS withheld pays out LESS than the gross, exactly as a
    sale nets brokerage out of its proceeds.
    """
    for t in (TxnType.SELL, TxnType.DIVIDEND, TxnType.INTEREST, TxnType.WITHDRAWAL):
        assert t in RECEIPTS, t
    for t in (TxnType.BUY, TxnType.CONTRIBUTION, TxnType.BONUS):
        assert t not in RECEIPTS, t
