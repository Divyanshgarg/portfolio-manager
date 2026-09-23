"""Adapters with their real supports(), and their fetching answered from a table.

Subclassing the real adapters keeps routing under test: a fake that
reimplemented supports() could drift from the rule it stands in for.
"""

from datetime import date

from ledger.domain.enums import FetchOutcome
from ledger.pricing.amfi import AmfiNavAdapter
from ledger.pricing.base import PriceSourceError, Quote
from ledger.pricing.mfapi import MfapiHistoryAdapter
from ledger.pricing.nse import DayResult, NseBhavcopyAdapter
from ledger.pricing.yahoo import YahooIndexAdapter

TODAY = date(2026, 9, 23)


class Interrupted(Exception):
    """Stands in for the process dying mid-backfill."""


class FakeNse(NseBhavcopyAdapter):
    def __init__(self, days=None, interrupt_on=None):
        super().__init__(None, today=TODAY)
        self.days = days or {}
        self.interrupt_on = interrupt_on
        self.asked = []

    def fetch_day(self, day):
        if day == self.interrupt_on:
            raise Interrupted(day)
        self.asked.append(day)
        return self.days.get(day, DayResult(FetchOutcome.NO_TRADING, {}))


class FakeAmfi(AmfiNavAdapter):
    def __init__(self, quotes=None, error=None):
        super().__init__(None)
        self.quotes = quotes or {}
        self.error = error

    def fetch_latest(self):
        if self.error:
            raise PriceSourceError(self.error)
        return self.quotes


class FakeMfapi(MfapiHistoryAdapter):
    def __init__(self, history=None):
        super().__init__(None)
        self.history = history or {}

    def fetch_history(self, scheme_code):
        return self.history.get(scheme_code, [])


class FakeYahoo(YahooIndexAdapter):
    def __init__(self, history=None):
        super().__init__(None)
        self.history = history or {}
        self.asked = []

    def fetch_history(self, symbol, start, end):
        self.asked.append((symbol, start, end))
        return [q for q in self.history.get(symbol, []) if start <= q.price_date <= end]


def nse_quote(isin, day, close):
    return Quote(isin, day, close, "nse-udiff")


def ok_day(*quotes):
    return DayResult(FetchOutcome.OK, {q.key: q for q in quotes})
