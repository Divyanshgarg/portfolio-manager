"""mfapi.in: a scheme's whole NAV history in one request."""

import json
from datetime import datetime
from decimal import Decimal

import httpx

from ledger.pricing.base import PriceSourceError, Quote, positive_price

SOURCE = "mfapi"


def history_url(scheme_code: str) -> str:
    return f"https://api.mfapi.in/mf/{scheme_code}"


def parse_mfapi(text: str) -> list[Quote]:
    """Oldest first. mfapi writes dates as `18-09-2026`, unlike AMFI.

    parse_float=Decimal: mfapi sends NAVs as strings today, and if one ever
    arrives as a JSON number it still never passes through a float.
    """
    payload = json.loads(text, parse_float=Decimal)
    if payload.get("status") != "SUCCESS":
        raise PriceSourceError(f"mfapi status {payload.get('status')!r}")
    code = str(payload["meta"]["scheme_code"])
    quotes = []
    for point in payload.get("data") or []:
        nav = positive_price(str(point.get("nav") or ""))
        try:
            nav_date = datetime.strptime(str(point.get("date") or ""), "%d-%m-%Y").date()
        except ValueError:
            continue
        if nav is not None:
            quotes.append(Quote(code, nav_date, nav, SOURCE))
    return sorted(quotes, key=lambda q: q.price_date)


class MfapiHistoryAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        return bool(instrument.amfi_scheme_code)

    def fetch_history(self, scheme_code: str) -> list[Quote]:
        try:
            response = self.client.get(history_url(scheme_code))
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"mfapi unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(
                f"mfapi returned HTTP {response.status_code} for scheme {scheme_code}"
            )
        try:
            quotes = parse_mfapi(response.text)
        except PriceSourceError:
            raise
        except Exception as exc:
            raise PriceSourceError(
                f"mfapi sent an unreadable response for scheme {scheme_code}: {exc}"
            ) from exc
        if any(q.key != scheme_code for q in quotes):
            raise PriceSourceError(f"mfapi answered for another scheme than {scheme_code}")
        return quotes
