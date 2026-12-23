"""Current holdings and their development over time."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from mytrades.errors import MyTradesError
from mytrades.market import Market, Prices
from mytrades.models import DepotItem, Split, Transaction
from mytrades.positions import Position, positions
from mytrades.storage import Storage


@dataclass(frozen=True)
class Holding:
    item: DepotItem
    position: Position
    price: Decimal | None
    dividends: Decimal

    @property
    def value(self) -> Decimal | None:
        if not self.position.units:
            return Decimal(0)
        return None if self.price is None else self.position.units * self.price

    @property
    def unrealized(self) -> Decimal | None:
        return None if self.value is None else self.value - self.position.cost


@dataclass(frozen=True)
class Development:
    """The history of one item, on every day with a price since the first transaction."""

    item: DepotItem
    transactions: list[Transaction]
    days: list[date]
    prices: list[Decimal]  # adjusted for recorded splits, so that the line has no jumps
    values: list[Decimal]
    costs: list[Decimal]


class Report:
    """Problems with single items end up in the market's warnings, not as exceptions."""

    def __init__(self, storage: Storage, market: Market) -> None:
        self._storage = storage
        self._market = market

    def holdings(self) -> list[Holding]:
        result = []
        for item in self._storage.items():
            history = self._positions(item)
            if not history:
                continue
            position = history[-1][1]
            prices = self._prices(item, history) if position.units else None
            price = prices.closes[-1] if prices else None
            dividends = sum((d.amount for d in self._storage.dividends(item.symbol)), Decimal(0))
            result.append(Holding(item, position, price, dividends))
        return result

    def development(self, item: DepotItem) -> Development | None:
        history = self._positions(item)
        prices = self._prices(item, history) if history else None
        if prices is None:
            return None
        splits = self._storage.splits(item.symbol)
        changes = [day for day, _ in history]
        result = Development(item, self._storage.transactions(item.symbol), [], [], [], [])
        for day, price in zip(prices.days, prices.closes, strict=True):
            index = bisect_right(changes, day)
            if index == 0:
                continue
            position = history[index - 1][1]
            result.days.append(day)
            result.prices.append(_adjusted(price, day, splits))
            result.values.append(position.units * price)
            result.costs.append(position.cost)
        return result if result.days else None

    def _positions(self, item: DepotItem) -> list[tuple[date, Position]]:
        transactions = self._storage.transactions(item.symbol)
        if not transactions:
            return []
        try:
            return positions(transactions, self._storage.splits(item.symbol))
        except MyTradesError as error:
            self._market.warnings.append(f"Left out {error}")
            return []

    def _prices(self, item: DepotItem, history: list[tuple[date, Position]]) -> Prices | None:
        prices = self._market.prices(item, history[0][0])
        recorded = {split.date for split in self._storage.splits(item.symbol)}
        for split in self._storage.quote_splits(item.symbol):
            before = [position for day, position in history if day < split.date]
            if before and before[-1].units and split.date not in recorded:
                command = f"mytrades tx split {item.symbol} {{}} --date {split.date}"
                self._market.warnings.append(
                    f"Yahoo reports a split of {item.symbol} on {split.date} that you haven't"
                    " recorded, so its figures may be wrong. If your units changed, run"
                    f" '{command.format(split)}'. If not (e.g. a spin-off), run"
                    f" '{command.format('1:1')}'."
                )
        return prices


def _adjusted(price: Decimal, day: date, splits: list[Split]) -> Decimal:
    for split in splits:
        if day < split.date:
            price = price * split.old / split.new
    return price


def combine(developments: list[Development]) -> tuple[list[date], list[Decimal], list[Decimal]]:
    """Add up values and costs of several items, on every day any of them has a price."""
    days = sorted({day for d in developments for day in d.days})
    values = [Decimal(0)] * len(days)
    costs = [Decimal(0)] * len(days)
    for d in developments:
        for i, day in enumerate(days):
            index = bisect_right(d.days, day)
            if index:
                values[i] += d.values[index - 1]
                costs[i] += d.costs[index - 1]
    return days, values, costs
