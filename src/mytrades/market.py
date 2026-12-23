"""Cached market prices, converted to the currency an item is booked in."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem
from mytrades.quotes import QuoteProvider
from mytrades.storage import QuoteSource, Storage

MAX_AGE = timedelta(hours=1)
# Start earlier than needed, so that weekends and holidays have a preceding price.
MARGIN = timedelta(days=10)

# Currencies in which exchanges quote hundredths of the main unit.
MINOR_UNITS = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}


@dataclass(frozen=True)
class Prices:
    days: list[date]
    closes: list[Decimal]

    def at(self, day: date) -> Decimal | None:
        """Return the last price on or before the day."""
        index = bisect_right(self.days, day)
        return self.closes[index - 1] if index else None


class Market:
    def __init__(self, storage: Storage, provider: QuoteProvider | None, now: datetime) -> None:
        """Without a provider, only cached prices are used."""
        self._storage = storage
        self._provider = provider
        self._now = now
        self.warnings: list[str] = []

    def prices(self, item: DepotItem, first_day: date) -> Prices | None:
        """Return prices as traded, in the item's currency, or None if there are none."""
        start = first_day - MARGIN
        loaded = self._load(item.symbol, start)
        if loaded is None:
            return None
        currency, quotes = loaded
        source, source_factor = _main_unit(currency)
        target, target_factor = _main_unit(item.currency)
        factor = source_factor / target_factor

        rates: Prices | None = None
        if source != target:
            loaded = self._load(f"{source}{target}=X", start)
            if loaded is None:
                return None
            rates = Prices(list(loaded[1]), list(loaded[1].values()))

        days, closes = [], []
        for day, close in quotes.items():
            rate = rates.at(day) if rates else Decimal(1)
            if rate is not None:
                days.append(day)
                closes.append(close * factor * rate)
        return Prices(days, closes) if days else None

    def _load(self, symbol: str, start: date) -> tuple[str, dict[date, Decimal]] | None:
        cached = self._storage.quote_source(symbol)
        quotes = self._storage.quotes(symbol) if cached else {}
        covered = cached is not None and cached.start <= start
        fresh = cached is not None and timedelta(0) <= self._now - cached.fetched_at < MAX_AGE
        if self._provider is not None and not (covered and fresh):
            try:
                # The last cached day is fetched again: its price may not have been final.
                since = max(quotes) if covered and quotes else start
                history = self._provider.history(symbol, since)
            except MyTradesError as error:
                self.warnings.append(f"{error}")
                history = None
            if history is not None:
                source = QuoteSource(
                    history.currency,
                    cached.start if cached and covered else start,
                    self._now,
                )
                self._storage.put_quotes(symbol, source, history.closes, history.splits)
                cached = source
                quotes = self._storage.quotes(symbol)
        if cached is None or not quotes:
            self.warnings.append(f"No prices available for {symbol}.")
            return None
        last = max(quotes)
        if self._now.date() - last > MARGIN:
            self.warnings.append(f"The latest price for {symbol} is from {last}.")
        return cached.currency, quotes


def _main_unit(currency: str) -> tuple[str, Decimal]:
    if currency in MINOR_UNITS:
        return MINOR_UNITS[currency], Decimal("0.01")
    return currency.upper(), Decimal(1)
