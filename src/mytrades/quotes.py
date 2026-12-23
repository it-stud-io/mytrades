"""Looking up symbols online."""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Protocol

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem, Split


@dataclass(frozen=True)
class History:
    currency: str
    closes: dict[date, Decimal]  # as traded, not adjusted for splits
    splits: list[Split]


class QuoteProvider(Protocol):
    def lookup(self, symbol: str) -> DepotItem | None:
        """Return the item for a symbol, or None if the symbol is unknown."""

    def history(self, symbol: str, start: date) -> History | None:
        """Return daily closing prices from start until now, or None if there are none."""


class YahooQuotes:
    def lookup(self, symbol: str) -> DepotItem | None:
        import yfinance as yf  # slow to import, and only needed here

        # yfinance logs unknown symbols as errors; we report them ourselves.
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        try:
            info = yf.Ticker(symbol).info
        except ValueError:  # looks like an ISIN, but isn't a valid one
            return None
        except Exception as error:  # yfinance passes on errors of its HTTP client
            raise MyTradesError(f"Yahoo Finance lookup failed: {error}") from error

        name = info.get("longName") or info.get("shortName")
        currency = info.get("currency")
        if not name or not currency:
            return None
        # Yahoo's ISIN lookup is unreliable, so the ISIN is left to the user.
        return DepotItem(symbol=symbol, name=" ".join(name.split()), currency=currency)

    def history(self, symbol: str, start: date) -> History | None:
        import yfinance as yf

        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        try:
            ticker = yf.Ticker(symbol)
            frame = ticker.history(start=start.isoformat(), auto_adjust=False, actions=True)
            currency = (ticker.history_metadata or {}).get("currency")
        except ValueError:
            return None
        except Exception as error:
            raise MyTradesError(f"Yahoo Finance prices for {symbol} failed: {error}") from error
        if frame.empty or not currency:
            return None

        splits = []
        for moment, ratio in frame["Stock Splits"].items():
            if ratio > 0:
                fraction = Fraction(ratio).limit_denominator(1000)
                splits.append(
                    Split(symbol, moment.date(), fraction.numerator, fraction.denominator)
                )
        closes = {
            moment.date(): Decimal(f"{close:.8g}")
            for moment, close in frame["Close"].dropna().items()
        }
        return History(currency, _as_traded(closes, splits), splits)


def _as_traded(closes: dict[date, Decimal], splits: list[Split]) -> dict[date, Decimal]:
    """Undo Yahoo's adjustment of all prices before a split."""
    result = {}
    for day, close in closes.items():
        for split in splits:
            if day < split.date:
                close = close * split.new / split.old
        result[day] = close
    return result
