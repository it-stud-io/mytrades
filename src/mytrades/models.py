"""Domain types and parsing of user input."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from mytrades.errors import MyTradesError

_PLAIN = re.compile(r"[+-]?\d+([.,]\d+)?")
_GROUPED_COMMA = re.compile(r"[+-]?\d{1,3}(\.\d{3})+,\d+")  # 1.234,56
_GROUPED_POINT = re.compile(r"[+-]?\d{1,3}(,\d{3})+\.\d+")  # 1,234.56


@dataclass(frozen=True)
class DepotItem:
    symbol: str
    name: str
    currency: str
    isin: str | None = None


@dataclass(frozen=True)
class Transaction:
    symbol: str
    timestamp: datetime
    units: Decimal  # positive = buy, negative = sell
    unit_price: Decimal
    fees: Decimal


@dataclass(frozen=True)
class Dividend:
    symbol: str
    date: date  # of the payment
    amount: Decimal  # for all units, before taxes; negative to revert a payment


@dataclass(frozen=True)
class Split:
    """`old` units became `new` units at the start of `date`."""

    symbol: str
    date: date
    new: int
    old: int

    def __str__(self) -> str:
        return f"{self.new}:{self.old}"


def parse_ratio(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*([1-9]\d*)\s*:\s*([1-9]\d*)\s*", text)
    if match is None:
        raise MyTradesError(f"'{text}' is not a split ratio (use new:old, e.g. 4:1).")
    return int(match[1]), int(match[2])


def parse_decimal(text: str) -> Decimal:
    """Parse a number written with a decimal point or a decimal comma.

    A single separator is always the decimal separator, so "1.234" is 1.234.
    Thousands separators are only accepted together with a decimal part.
    """
    text = text.strip()
    if _PLAIN.fullmatch(text):
        return Decimal(text.replace(",", "."))
    if _GROUPED_COMMA.fullmatch(text):
        return Decimal(text.replace(".", "").replace(",", "."))
    if _GROUPED_POINT.fullmatch(text):
        return Decimal(text.replace(",", ""))
    raise MyTradesError(f"'{text}' is not a valid number.")


def parse_timestamp(text: str) -> datetime:
    """Parse "YYYY-MM-DD", optionally followed by a time."""
    try:
        timestamp = datetime.fromisoformat(text.strip())
    except ValueError:
        raise MyTradesError(f"'{text}' is not a valid date (use YYYY-MM-DD HH:MM).") from None
    if timestamp.tzinfo is not None:
        raise MyTradesError("Enter the local time without a time zone.")
    return timestamp


def normalize_symbol(text: str) -> str:
    symbol = text.strip().upper()
    if not symbol:
        raise MyTradesError("The symbol must not be empty.")
    return symbol


def normalize_currency(text: str) -> str:
    # Yahoo quotes some London stocks in "GBp" (pence), so mixed case is kept.
    currency = text.strip()
    if not re.fullmatch(r"[A-Za-z]{3}", currency):
        raise MyTradesError(f"'{text}' is not a three-letter currency code.")
    return currency.upper() if currency.islower() else currency
