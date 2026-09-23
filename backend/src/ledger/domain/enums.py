from enum import StrEnum


class AccountType(StrEnum):
    DEMAT = "DEMAT"
    SAVINGS = "SAVINGS"
    FD = "FD"
    PPF = "PPF"
    EPF = "EPF"
    NPS = "NPS"
    PROPERTY = "PROPERTY"
    PHYSICAL = "PHYSICAL"
    RSU = "RSU"
    OTHER = "OTHER"


class AssetClass(StrEnum):
    EQUITY = "EQUITY"
    DEBT = "DEBT"
    HYBRID = "HYBRID"
    GOLD = "GOLD"
    REAL_ESTATE = "REAL_ESTATE"
    CASH = "CASH"
    ALTERNATIVE = "ALTERNATIVE"


class ValuationMethod(StrEnum):
    MARKET_PRICE = "MARKET_PRICE"
    ACCRUAL = "ACCRUAL"
    NAV_STATEMENT = "NAV_STATEMENT"
    MANUAL_MARK = "MANUAL_MARK"


class TxnType(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    DIVIDEND = "DIVIDEND"
    INTEREST = "INTEREST"
    CONTRIBUTION = "CONTRIBUTION"
    WITHDRAWAL = "WITHDRAWAL"
    FEE = "FEE"
    TAX = "TAX"
    SPLIT = "SPLIT"
    BONUS = "BONUS"
    MERGER_IN = "MERGER_IN"
    MERGER_OUT = "MERGER_OUT"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    REVALUATION = "REVALUATION"


class TxnSource(StrEnum):
    MANUAL = "MANUAL"
    IMPORT = "IMPORT"
    SYSTEM = "SYSTEM"


# SPLIT is deliberately in neither set: it rescales existing lots rather than
# opening or consuming one.
QUANTITY_INCREASING = frozenset(
    {TxnType.BUY, TxnType.BONUS, TxnType.MERGER_IN, TxnType.TRANSFER_IN}
)

QUANTITY_DECREASING = frozenset(
    {TxnType.SELL, TxnType.MERGER_OUT, TxnType.TRANSFER_OUT}
)

# Types where money moves TOWARD the investor. Fees and taxes reduce what
# actually arrives -- brokerage on a sale, TDS on a dividend -- so they are
# netted OUT of the gross rather than added to it. Everything else is money
# leaving, where a fee increases the outlay.
RECEIPTS = QUANTITY_DECREASING | frozenset(
    {TxnType.DIVIDEND, TxnType.INTEREST, TxnType.WITHDRAWAL}
)


class FetchOutcome(StrEnum):
    """What a price source said about one date. See the Phase 2a spec §3.

    Only a 404 for a date strictly in the past is NO_TRADING. A 404 for today
    means "not yet published" and is not recorded at all, and anything else
    that goes wrong is FAILED and retried.
    """

    OK = "ok"
    NO_TRADING = "no_trading"
    FAILED = "failed"
