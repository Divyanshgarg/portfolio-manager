"""Adapters with their real supports(), and their fetching answered from a table.

Subclassing the real adapters keeps routing under test: a fake that
reimplemented supports() could drift from the rule it stands in for.
"""

from datetime import date

from ledger.domain.enums import FetchOutcome
from ledger.pricing.amfi import AmfiNavAdapter
from ledger.pricing.base import PriceSourceError, Quote
from ledger.pricing.bse import BseBhavcopyAdapter
from ledger.pricing.mfapi import MfapiHistoryAdapter
from ledger.pricing.nse import DayResult, NseBhavcopyAdapter
from ledger.pricing.nse_indices import NseIndexAdapter

TODAY = date(2026, 9, 23)


class Interrupted(BaseException):
    """Stands in for Ctrl-C killing the process mid-backfill.

    A real interrupt is a BaseException (KeyboardInterrupt), not an
    Exception, and the service must let it through unchanged so resumability
    still depends on a real interruption stopping the run.
    """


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


class FakeBse(BseBhavcopyAdapter):
    def __init__(self, days=None):
        super().__init__(None, today=TODAY)
        self.days = days or {}
        self.asked = []

    def fetch_day(self, day):
        self.asked.append(day)
        # BSE publishes a file for every day it is asked about (trading days only).
        return self.days.get(day, DayResult(FetchOutcome.OK, {}))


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


class FakeNseIndex(NseIndexAdapter):
    def __init__(self, days=None):
        super().__init__(None, today=TODAY)
        self.days = days or {}
        self.asked = []

    def fetch_day(self, day):
        self.asked.append(day)
        return self.days.get(day, DayResult(FetchOutcome.NO_TRADING, {}))


def nse_quote(isin, day, close):
    return Quote(isin, day, close, "nse-udiff")


def bse_quote(isin, day, close):
    return Quote(isin, day, close, "bse-udiff")


def ok_day(*quotes):
    return DayResult(FetchOutcome.OK, {q.key: q for q in quotes})


def index_quote(name, day, close):
    return Quote(name.casefold(), day, close, "nse-index")
