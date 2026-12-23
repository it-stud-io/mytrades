from datetime import datetime
from decimal import Decimal

import pytest

from mytrades.errors import MyTradesError
from mytrades.models import normalize_currency, parse_decimal, parse_timestamp


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1", "1"),
        (" 1,5 ", "1.5"),
        ("-1.5", "-1.5"),
        ("1.234", "1.234"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("-1.234.567,8", "-1234567.8"),
    ],
)
def test_parse_decimal(text: str, expected: str) -> None:
    assert parse_decimal(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "NaN", "Infinity", "1,2,3", "12.34,5", "1.234.567"])
def test_parse_decimal_rejects(text: str) -> None:
    with pytest.raises(MyTradesError):
        parse_decimal(text)


def test_parse_timestamp() -> None:
    assert parse_timestamp("2021-04-19 09:30") == datetime(2021, 4, 19, 9, 30)
    assert parse_timestamp("2021-04-19") == datetime(2021, 4, 19)


@pytest.mark.parametrize("text", ["", "19.04.2021", "2021-02-30", "2021-04-19T09:30Z"])
def test_parse_timestamp_rejects(text: str) -> None:
    with pytest.raises(MyTradesError):
        parse_timestamp(text)


def test_normalize_currency_keeps_pence() -> None:
    assert normalize_currency("eur") == "EUR"
    assert normalize_currency("GBp") == "GBp"
    with pytest.raises(MyTradesError):
        normalize_currency("euro")
