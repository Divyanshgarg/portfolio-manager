from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, field_serializer

from ledger.domain.enums import AccountType, AssetClass, TxnType, ValuationMethod


class TransactionCreate(BaseModel):
    account_id: str
    instrument_id: str | None = None
    txn_type: TxnType
    trade_date: date
    quantity: Decimal
    price: Decimal
    fees: Decimal = Decimal("0")
    taxes: Decimal = Decimal("0")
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
