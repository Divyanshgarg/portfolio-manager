from enum import Enum


class AccountType(str, Enum):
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


class AssetClass(str, Enum):
    EQUITY = "EQUITY"
    DEBT = "DEBT"
    HYBRID = "HYBRID"
    GOLD = "GOLD"
    REAL_ESTATE = "REAL_ESTATE"
    CASH = "CASH"
    ALTERNATIVE = "ALTERNATIVE"


class ValuationMethod(str, Enum):
    MARKET_PRICE = "MARKET_PRICE"
    ACCRUAL = "ACCRUAL"
    NAV_STATEMENT = "NAV_STATEMENT"
    MANUAL_MARK = "MANUAL_MARK"


class TxnType(str, Enum):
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


class TxnSource(str, Enum):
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
