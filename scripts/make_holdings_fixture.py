"""Write the e2e holdings report: frontend/e2e/fixtures/holdings-sample.xlsx.

    .venv/bin/python scripts/make_holdings_fixture.py

Two made-up equities (INFY exists in the e2e seed, the other does not) and an
empty fund sheet. The statement date is fixed, so the file is stable.
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "tests"))

from importing.holdings_fixture import build_holdings_xlsx  # noqa: E402

OUT = ROOT / "frontend" / "e2e" / "fixtures" / "holdings-sample.xlsx"


def main() -> None:
    equity = [
        {"Symbol": "INFY", "ISIN": "INE009A01021", "Quantity Available": 5, "Average Price": 1500.0},
        {"Symbol": "ZENITHCO", "ISIN": "INE999Z01011", "Quantity Available": 20, "Average Price": 250.5},
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(build_holdings_xlsx(equity, [], as_of="2026-11-30"))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
