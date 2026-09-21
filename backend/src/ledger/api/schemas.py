from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, field_serializer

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
    name: str
    asset_class: str
    valuation_method: str
