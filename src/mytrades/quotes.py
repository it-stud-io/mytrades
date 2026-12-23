"""Looking up symbols online."""

import logging
from typing import Protocol

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem


class QuoteProvider(Protocol):
    def lookup(self, symbol: str) -> DepotItem | None:
        """Return the item for a symbol, or None if the symbol is unknown."""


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
