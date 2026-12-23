"""Holdings, cost and realized gains, calculated from the recorded transactions.

Sales use up the oldest units first (FIFO). Fees raise the cost of a buy and lower the
proceeds of a sale.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from mytrades.errors import MyTradesError
from mytrades.models import Split, Transaction

# Splits can lead to repeating decimals, so tiny differences are ignored.
EPSILON = Decimal("0.000001")
ZERO = Decimal(0)


@dataclass(frozen=True)
class Position:
    units: Decimal = ZERO
    cost: Decimal = ZERO  # of the units still held
    realized: Decimal = ZERO

    @property
    def average_cost(self) -> Decimal | None:
        return self.cost / self.units if self.units else None


@dataclass
class _Lot:
    units: Decimal
    cost: Decimal


def positions(
    transactions: Iterable[Transaction], splits: Iterable[Split]
) -> list[tuple[date, Position]]:
    """Return the position after every transaction and split, oldest first."""
    lots: list[_Lot] = []
    realized = ZERO
    result = []
    for day, event in _events(transactions, splits):
        if isinstance(event, Split):
            for lot in lots:
                lot.units = lot.units * event.new / event.old
        elif event.units > 0:
            lots.append(_Lot(event.units, event.units * event.unit_price + event.fees))
        else:
            realized += -event.units * event.unit_price - event.fees
            realized -= _take(lots, -event.units, event)
        units = sum((lot.units for lot in lots), ZERO)
        cost = sum((lot.cost for lot in lots), ZERO)
        result.append((day, Position(units, cost, realized)))
    return result


def units_held(transactions: Iterable[Transaction], splits: Iterable[Split]) -> Decimal:
    """Return the current units; negative if more were sold than bought."""
    units = ZERO
    for _, event in _events(transactions, splits):
        if isinstance(event, Split):
            units = units * event.new / event.old
        else:
            units += event.units
    return units


def _take(lots: list[_Lot], units: Decimal, sale: Transaction) -> Decimal:
    """Remove units from the oldest lots and return their cost."""
    cost = ZERO
    while units > 0 and lots:
        lot = lots[0]
        if lot.units <= units + EPSILON:
            units -= lot.units
            cost += lot.cost
            lots.pop(0)
        else:
            part = lot.cost * units / lot.units
            lot.units -= units
            lot.cost -= part
            cost += part
            units = ZERO
    if units > EPSILON:
        raise MyTradesError(
            f"{sale.symbol}: more units sold than held on {sale.timestamp:%Y-%m-%d}."
            " Check its transactions, or record a missing split."
        )
    return cost


def _events(
    transactions: Iterable[Transaction], splits: Iterable[Split]
) -> list[tuple[date, Transaction | Split]]:
    timed: list[tuple[datetime, int, Transaction | Split]] = [
        (datetime.combine(split.date, time.min), 0, split) for split in splits
    ]
    timed += [(t.timestamp, 1, t) for t in _without_reverted(transactions)]
    timed.sort(key=lambda entry: entry[:2])
    return [(moment.date(), event) for moment, _, event in timed]


def _without_reverted(transactions: Iterable[Transaction]) -> list[Transaction]:
    """Drop pairs that cancel out: same time and price, opposite units and fees."""
    kept: list[Transaction] = []
    for t in transactions:
        opposite = Transaction(t.symbol, t.timestamp, -t.units, t.unit_price, -t.fees)
        if opposite in kept:
            kept.remove(opposite)
        else:
            kept.append(t)
    return kept


def new_transactions(
    candidates: Iterable[Transaction], existing: Iterable[Transaction]
) -> list[Transaction]:
    """Return the candidates that aren't recorded yet, respecting genuine repetitions."""
    known = Counter(existing)
    result = []
    for t in candidates:
        if known[t] > 0:
            known[t] -= 1
        else:
            result.append(t)
    return result
