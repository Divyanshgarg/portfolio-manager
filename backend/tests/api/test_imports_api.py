import base64
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ledger.api.app import create_app
from ledger.api.deps import get_scheme_lookup, get_today
from ledger.importing import import_prices
from ledger.models import ImportBatch, Instrument, Transaction
from ledger.pricing.amfi import SchemeInfo
from importing.holdings_fixture import build_holdings_xlsx

TODAY = date(2026, 12, 1)
FUND_ISIN = "INF879O01027"


def equity(symbol, isin, qty, price):
    return {"Symbol": symbol, "ISIN": isin, "Sector": "Banks",
            "Quantity Available": qty, "Average Price": price}  # fmt: skip


def fund():
    return {"Symbol": "Parag Parikh Flexi Cap", "ISIN": FUND_ISIN,
            "Instrument Type": "Equity - Flexi Cap",
            "Quantity Available": 12.345, "Average Price": 80.1234}  # fmt: skip


def upload_body(data: bytes | None = None, **extra):
    if data is None:
        data = build_holdings_xlsx(
            [equity("HDFCBANK", "INE040A01034", 10, 1551.95),
             equity("INFY", "INE009A01021", 5, 1450.5)],
            [fund()],
        )  # fmt: skip
    return {"account_id": "ACC1", "file_name": "holdings.xlsx",
            "content_base64": base64.b64encode(data).decode(), **extra}  # fmt: skip


@pytest.fixture
def backfills(monkeypatch):
    calls = []
    monkeypatch.setattr(
        import_prices, "start_import_backfill",
        lambda ids, start, today: calls.append((sorted(ids), start, today)),
    )
    return calls


@pytest.fixture
def client(seeded, backfills):
    app = create_app()
    app.dependency_overrides[get_today] = lambda: TODAY
    app.dependency_overrides[get_scheme_lookup] = lambda: (
        lambda: {FUND_ISIN: SchemeInfo(code="122639", name="Parag Parikh Flexi Cap Fund - Direct")}
    )
    return TestClient(app)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_preview_describes_the_plan_and_writes_nothing(client, session):
    r = client.post("/imports/zerodha-holdings/preview", json=upload_body())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["client_id"] == "AB1234"
    assert body["as_of"] == "2026-12-01"
    assert body["blocking"] == []
    assert [h["symbol"] for h in body["holdings"]] == ["HDFCBANK", "INFY", "Parag Parikh Flexi Cap"]
    hdfc = body["holdings"][0]
    assert hdfc["instrument_id"] == "HDFCBANK"
    assert hdfc["cost"] == "15519.50"
    assert hdfc["quantity"] == "10.0000"
    assert sorted(i["isin"] for i in body["new_instruments"]) == sorted(
        ["INE009A01021", FUND_ISIN]
    )
    assert body["totals"] == {"equity": "22772.00", "mf": "989.12"}
    assert count(session, Transaction) == 0
    assert count(session, ImportBatch) == 0
    assert count(session, Instrument) == 1


def test_commit_books_the_buys_and_starts_the_backfill(client, session, backfills):
    r = client.post("/imports/zerodha-holdings/commit", json=upload_body())
    assert r.status_code == 201, r.text
    batch = r.json()
    assert batch["transaction_count"] == 3
    assert batch["source"] == "zerodha_holdings"
    assert batch["client_id"] == "AB1234"
    assert batch["undone_at"] is None

    txns = client.get("/transactions").json()
    assert len(txns) == 3
    assert {t["txn_type"] for t in txns} == {"BUY"}

    # Only the instruments the import created, not the existing HDFCBANK.
    created = sorted(
        i.id for i in session.scalars(select(Instrument)) if i.id != "HDFCBANK"
    )
    assert len(created) == 2
    assert backfills == [(created, date(2026, 12, 1), TODAY)]


def test_committing_again_is_refused(client, session, backfills):
    assert client.post("/imports/zerodha-holdings/commit", json=upload_body()).status_code == 201
    r = client.post("/imports/zerodha-holdings/commit", json=upload_body())
    assert r.status_code == 409
    assert "already has transactions" in r.json()["detail"]
    assert count(session, ImportBatch) == 1
    assert len(backfills) == 1


def test_list_imports_counts_the_buys_newest_first(client):
    assert client.get("/imports").json() == []
    first = client.post("/imports/zerodha-holdings/commit", json=upload_body()).json()
    listed = client.get("/imports").json()
    assert [b["id"] for b in listed] == [first["id"]]
    assert listed[0]["transaction_count"] == 3


def test_undo_reverses_the_import_once(client):
    batch = client.post("/imports/zerodha-holdings/commit", json=upload_body()).json()
    r = client.post(f"/imports/{batch['id']}/undo")
    assert r.status_code == 200, r.text
    assert r.json()["undone_at"] is not None
    assert r.json()["transaction_count"] == 3
    assert client.post(f"/imports/{batch['id']}/undo").status_code == 409


def test_undo_of_an_unknown_import_is_404(client):
    assert client.post("/imports/nope/undo").status_code == 404


def test_a_file_that_is_not_a_holdings_report_is_400(client):
    r = client.post("/imports/zerodha-holdings/preview", json=upload_body(b"not a workbook"))
    assert r.status_code == 400
    assert r.json()["detail"]


def test_bad_base64_is_400(client):
    body = upload_body()
    body["content_base64"] = "***not base64***"
    r = client.post("/imports/zerodha-holdings/commit", json=body)
    assert r.status_code == 400


def test_an_unreachable_scheme_index_is_502(client):
    def broken():
        raise RuntimeError("offline")

    client.app.dependency_overrides[get_scheme_lookup] = lambda: broken
    r = client.post("/imports/zerodha-holdings/preview", json=upload_body())
    assert r.status_code == 502
    assert "AMFI" in r.json()["detail"]


def test_an_overlong_file_name_is_422(client):
    body = upload_body() | {"file_name": "x" * 256}
    assert client.post("/imports/zerodha-holdings/preview", json=body).status_code == 422


def test_an_oversized_upload_is_422(client):
    body = upload_body() | {"content_base64": "A" * 7_000_001}
    assert client.post("/imports/zerodha-holdings/preview", json=body).status_code == 422
