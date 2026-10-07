"""Load a small demo portfolio, chosen to exercise the interesting behaviour.

Not fixtures for tests — this is for looking at the running system. Every
entry here demonstrates something the ledger does that a naive holdings
table could not:

  * two buys then a partial sale, so FIFO spans lots
  * a dividend with TDS withheld, which has an amount but no quantity
  * two real 1:1 bonuses, which add units at zero cost and so must conserve
    cost exactly
  * a mistake and its reversing entry, which must leave no trace in the
    derived state while remaining visible in the ledger
  * a mutual fund held in fractional units, and a benchmark index that is
    priced but never held

Every trade below is dated on a real trading day at HDFC Bank's or Infosys's
real NSE close, and both bonuses are the real ones each stock paid, at the
real ex-date. So the demo reads true once real prices are fetched — nothing
here is fabricated the way an invented split or a Saturday trade would be.

Run it against an empty database:

    .venv/bin/python scripts/seed_demo.py
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from ledger.db import SessionLocal
from ledger.domain.enums import TxnType
from ledger.models import Account, CorporateAction, Instrument
from ledger.services.ledger_service import LedgerService
from ledger.services.recompute import RecomputeService

# price_fetch_log has no foreign key, so CASCADE would not reach it. Left
# behind, it would tell backfill every day was already fetched while the
# prices themselves had been truncated with the instruments, and backfill
# would never fetch them again.
TABLES = (
    "daily_valuations, prices, price_fetch_log, "
    "lot_consumptions, tax_lots, transactions, "
    "corporate_actions, instruments, accounts"
)


def main() -> None:
    with SessionLocal() as session:
        session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        session.commit()

        session.add(
            Account(
                id="ZERODHA",
                name="Zerodha",
                institution="Zerodha Broking",
                account_type="DEMAT",
                currency="INR",
                opened_on=date(2017, 6, 12),
            )
        )
        session.add_all(
            [
                Instrument(
                    id="HDFCBANK",
                    isin="INE040A01034",
                    symbol="HDFCBANK",
                    exchange="NSE",
                    name="HDFC Bank",
                    asset_class="EQUITY",
                    sub_class="LARGE_CAP",
                    valuation_method="MARKET_PRICE",
                    currency="INR",
                ),
                Instrument(
                    id="INFY",
                    isin="INE009A01021",
                    symbol="INFY",
                    exchange="NSE",
                    name="Infosys",
                    asset_class="EQUITY",
                    sub_class="LARGE_CAP",
                    valuation_method="MARKET_PRICE",
                    currency="INR",
                ),
                Instrument(
                    id="HDFCFLEXI",
                    isin="INF179K01UT0",
                    amfi_scheme_code="118955",
                    name="HDFC Flexi Cap Fund - Direct Growth",
                    asset_class="EQUITY",
                    sub_class="FLEXI_CAP",
                    valuation_method="MARKET_PRICE",
                    currency="INR",
                ),
                # A benchmark: priced, but never held. It exists to carry a
                # price series for Phase 3 to compare returns against.
                Instrument(
                    id="NIFTY50",
                    symbol="Nifty 50",
                    exchange="INDEX",
                    name="NIFTY 50",
                    asset_class="EQUITY",
                    valuation_method="MARKET_PRICE",
                    currency="INR",
                ),
            ]
        )
        session.commit()

        svc = LedgerService(session)

        # Infosys entry, then its real 1:1 bonus a few months later.
        svc.book(
            account_id="ZERODHA", instrument_id="INFY", txn_type=TxnType.BUY,
            trade_date=date(2018, 1, 15), quantity=Decimal("150"),
            price=Decimal("1081.15"), notes="Infosys entry",
        )
        session.commit()

        infy_bonus = CorporateAction(
            id="INFY-BONUS-2018",
            instrument_id="INFY",
            action_type="BONUS",
            ex_date=date(2018, 9, 4),
            ratio_from=1,
            ratio_to=1,
            description="1:1 bonus issue",
        )
        session.add(infy_bonus)
        session.commit()
        svc.apply_corporate_action(infy_bonus)
        session.commit()

        # Two buys at different prices, then a sale that spans both: the
        # first lot is consumed whole and the second partially.
        svc.book(
            account_id="ZERODHA", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
            trade_date=date(2021, 3, 12), quantity=Decimal("240"),
            price=Decimal("1551.95"), fees=Decimal("24.50"),
            notes="first tranche",
        )
        svc.book(
            account_id="ZERODHA", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
            trade_date=date(2023, 8, 8), quantity=Decimal("180"),
            price=Decimal("1649.90"), fees=Decimal("18.00"),
            notes="added on the dip",
        )
        session.commit()

        # A mutual fund, bought in fractional units as funds allot them.
        svc.book(
            account_id="ZERODHA", instrument_id="HDFCFLEXI", txn_type=TxnType.BUY,
            trade_date=date(2024, 1, 15), quantity=Decimal("59.8562"),
            price=Decimal("1670.6720"),
            notes="a ₹1,00,000 lump sum; units are the amount over the NAV",
        )
        session.commit()

        svc.book(
            account_id="ZERODHA", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
            trade_date=date(2025, 8, 1), quantity=Decimal("300"),
            price=Decimal("2012.20"), fees=Decimal("30.00"),
            notes="partial exit",
        )
        session.commit()

        # HDFC Bank's real 1:1 bonus, after the sale it follows.
        hdfcbank_bonus = CorporateAction(
            id="HDFCBANK-BONUS-2025",
            instrument_id="HDFCBANK",
            action_type="BONUS",
            ex_date=date(2025, 8, 26),
            ratio_from=1,
            ratio_to=1,
            description="1:1 bonus issue",
        )
        session.add(hdfcbank_bonus)
        session.commit()
        svc.apply_corporate_action(hdfcbank_bonus)
        session.commit()

        # A mistake, and its correction. The ledger keeps both rows forever;
        # derivation drops the pair, so positions are as if it never happened.
        blunder = svc.book(
            account_id="ZERODHA", instrument_id="INFY", txn_type=TxnType.BUY,
            trade_date=date(2026, 2, 2), quantity=Decimal("9999"),
            price=Decimal("1.00"), notes="fat finger",
        )
        session.commit()
        svc.reverse(blunder.id, reason="quantity was wrong by three orders of magnitude")
        session.commit()

        # A dividend carries a rupee amount and no quantity. TDS reduces
        # what actually arrives. The amount is illustrative, not the real
        # FY26 payout.
        svc.book(
            account_id="ZERODHA", instrument_id="HDFCBANK", txn_type=TxnType.DIVIDEND,
            trade_date=date(2026, 6, 1), quantity=Decimal("0"),
            price=Decimal("0"), amount=Decimal("5000"), taxes=Decimal("500"),
            notes="FY26 final dividend, TDS withheld (amount is illustrative)",
        )
        session.commit()

        report = RecomputeService(session).rebuild()
        session.commit()

        print(
            f"seeded: lots={report.lots_written} "
            f"consumptions={report.consumptions_written} "
            f"positions={report.positions}"
        )


if __name__ == "__main__":
    main()
