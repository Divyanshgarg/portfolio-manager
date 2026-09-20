from decimal import Decimal

from ledger.config import settings


def test_settings_load():
    assert settings.database_url.startswith("postgresql+psycopg://")


def test_decimal_is_exact_but_float_is_not():
    assert Decimal("0.1") + Decimal("0.2") == Decimal("0.3")
    assert 0.1 + 0.2 != 0.3
