from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_serializer

from ledger.domain.enums import AccountType, AssetClass, TxnType, ValuationMethod


def _reject_bare_float(v: object) -> object:
    """Ingress guard: money must arrive quoted (or as a bare integer).

    Responses already send money quoted, as a JSON string, so requests must
    too. An unquoted JSON number is parsed by Starlette as a Python float. A
    value a human typed by hand tends to survive round-tripping through a
    float, but a client that computes `qty * price` first can produce
    something like 19.999999999999996, which would then be stored as an
    exact Decimal -- silently defeating the precision guarantee this schema
    exists to provide. Plain integers are exempt: they carry no fractional
    part and so no binary-float imprecision to smuggle through.
    """
    if isinstance(v, float):
        raise ValueError(
            "money must be sent as a quoted JSON string (or a bare integer), "
            "not a bare JSON number"
        )
    return v


Money = Annotated[Decimal, BeforeValidator(_reject_bare_float)]


class TransactionCreate(BaseModel):
    account_id: str
    instrument_id: str | None = None
    txn_type: TxnType
    trade_date: date
    quantity: Money
    price: Money
    fees: Money = Decimal("0")
    taxes: Money = Decimal("0")
    amount: Money | None = None
    notes: str | None = None
    external_ref: str | None = None
    ratio_from: int | None = None
    ratio_to: int | None = None


class ReverseRequest(BaseModel):
    reason: str


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    account_id: str
    instrument_id: str | None
    txn_type: str
    trade_date: date
    quantity: Decimal
    price: Decimal
    gross_amount: Decimal
    fees: Decimal
    taxes: Decimal
    net_amount: Decimal
    notes: str | None
    reverses_txn_id: str | None
    ratio_from: int | None
    ratio_to: int | None
    # Set on an original that has been reversed: the id of its reversing entry.
    reversed_by: str | None = None

    # Decimals serialize as JSON strings. A JSON number would be parsed as a
    # float by most clients, reintroducing exactly the imprecision the schema
    # exists to prevent.
    @field_serializer("quantity", "price", "gross_amount", "fees", "taxes", "net_amount")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class AccountCreate(BaseModel):
    id: str
    name: str
    institution: str
    account_type: AccountType
    currency: str = "INR"
    opened_on: date | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    institution: str
    account_type: str
    currency: str
    is_active: bool


class InstrumentCreate(BaseModel):
    id: str
    name: str
    asset_class: AssetClass
    valuation_method: ValuationMethod
    isin: str | None = None
    symbol: str | None = None
    exchange: str | None = None
    amfi_scheme_code: str | None = None
    sub_class: str | None = None
    currency: str = "INR"


class InstrumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    isin: str | None
    symbol: str | None
    exchange: str | None
    amfi_scheme_code: str | None
    name: str
    asset_class: str
    valuation_method: str


class PositionValueOut(BaseModel):
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_gain: Decimal | None
    stale: bool
    price_adjusted: bool

    @field_serializer("quantity", "cost_basis")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    # A missing price stays JSON null. It must never become "0", which
    # would read as a holding worth nothing, nor the string "None".
    @field_serializer("price", "market_value", "unrealized_gain")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class ValuationPointOut(BaseModel):
    valuation_date: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    positions: int
    unpriced: int
    stale: int
    adjusted: int

    @field_serializer("market_value", "cost_basis", "unrealized_gain")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class PriceOut(BaseModel):
    price_date: date
    close: Decimal
    source: str

    @field_serializer("close")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class FetchReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prices_written: int
    days_ok: int
    days_no_trading: int
    days_failed: int
    days_pending: int
    days_skipped: int
    failures: list[str]
    warnings: list[str]
    unroutable: list[str]
    unmatched: list[str]
    earliest_price_date: date | None


class RefreshStatusOut(BaseModel):
    """Whether a price refresh (the button's or the desktop app's launch fetch) is
    running in this server, and the report of the last one to finish."""

    running: bool
    last_report: FetchReportOut | None


class ClassWeightOut(BaseModel):
    asset_class: str
    market_value: Decimal
    weight_pct: Decimal | None

    @field_serializer("market_value")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    @field_serializer("weight_pct")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class PortfolioSummaryOut(BaseModel):
    as_of: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    unrealized_gain_pct: Decimal | None
    latest_price_date: date | None
    positions: int
    unpriced: int
    stale: int
    adjusted: int
    by_asset_class: list[ClassWeightOut]
    day_change: Decimal | None
    day_change_pct: Decimal | None

    @field_serializer("market_value", "cost_basis", "unrealized_gain")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    @field_serializer("unrealized_gain_pct", "day_change", "day_change_pct")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class HoldingOut(PositionValueOut):
    instrument_name: str
    asset_class: str
    account_name: str
    unrealized_gain_pct: Decimal | None
    weight_pct: Decimal | None
    prev_close: Decimal | None
    day_change: Decimal | None
    day_change_pct: Decimal | None
    avg_cost: Decimal | None

    @field_serializer(
        "unrealized_gain_pct", "weight_pct", "prev_close", "day_change", "day_change_pct", "avg_cost"
    )
    def _optional_pct_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class AccountSummaryOut(BaseModel):
    account_id: str
    name: str
    institution: str
    account_type: str
    is_active: bool
    holdings: int
    unpriced: int
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    unrealized_gain_pct: Decimal | None
    day_change: Decimal | None
    day_change_pct: Decimal | None

    @field_serializer("market_value", "cost_basis", "unrealized_gain")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    @field_serializer("unrealized_gain_pct", "day_change", "day_change_pct")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class LotOut(BaseModel):
    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    remaining_quantity: Decimal
    remaining_cost: Decimal
    cost_per_unit: Decimal
    is_bonus: bool

    @field_serializer("remaining_quantity", "remaining_cost", "cost_per_unit")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class HoldingsUpload(BaseModel):
    account_id: str
    file_name: str = Field(max_length=255)
    content_base64: str = Field(max_length=7_000_000)  # ~5 MB of file
    # ISIN -> class for new instruments the user chose a class for.
    asset_classes: dict[str, AssetClass] = {}


class PlannedHoldingOut(BaseModel):
    sheet: str
    row_number: int
    symbol: str
    isin: str
    category: str
    quantity: Decimal
    average_price: Decimal
    cost: Decimal
    # None when the instrument is created by the import.
    instrument_id: str | None
    flags: list[str]

    @field_serializer("quantity", "average_price", "cost")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class NewInstrumentOut(BaseModel):
    isin: str
    name: str
    symbol: str | None
    exchange: str | None
    amfi_scheme_code: str | None
    asset_class: AssetClass
    flags: list[str]


class SkippedRowOut(BaseModel):
    sheet: str
    row_number: int
    symbol: str
    reason: str


class HoldingsPreviewOut(BaseModel):
    client_id: str
    as_of: date
    holdings: list[PlannedHoldingOut]
    new_instruments: list[NewInstrumentOut]
    skipped: list[SkippedRowOut]
    blocking: list[str]
    warnings: list[str]
    totals: dict[str, Decimal]

    @field_serializer("totals")
    def _decimals_as_strings(self, v: dict[str, Decimal]) -> dict[str, str]:
        return {k: str(d) for k, d in v.items()}


class ImportBatchOut(BaseModel):
    id: str
    source: str
    account_id: str
    client_id: str
    as_of: date
    file_name: str
    committed_at: datetime
    undone_at: datetime | None
    # BUYs the import booked; reversals of them are not counted.
    transaction_count: int


class TickerOut(BaseModel):
    instrument_id: str
    name: str
    close: Decimal | None
    prev_close: Decimal | None
    price_date: date | None
    change: Decimal | None
    change_pct: Decimal | None

    @field_serializer("close", "prev_close", "change", "change_pct")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)
