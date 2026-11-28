from datetime import date

import pytest

from ledger.services.price_refresh import last_weekday, needs_refresh


@pytest.mark.parametrize(
    "today,expected",
    [
        (date(2026, 12, 2), date(2026, 12, 2)),  # Wednesday
        (date(2026, 12, 5), date(2026, 12, 4)),  # Saturday -> Friday
        (date(2026, 12, 6), date(2026, 12, 4)),  # Sunday -> Friday
    ],
)
def test_last_weekday(today, expected):
    assert last_weekday(today) == expected


def test_needs_refresh():
    assert needs_refresh(None, date(2026, 12, 2))
    assert needs_refresh(date(2026, 12, 1), date(2026, 12, 2))
    assert not needs_refresh(date(2026, 12, 2), date(2026, 12, 2))
    assert not needs_refresh(date(2026, 12, 4), date(2026, 12, 6))  # Friday's price on Sunday
