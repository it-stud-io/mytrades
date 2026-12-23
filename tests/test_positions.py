from datetime import date, datetime
from decimal import Decimal

import pytest

from mytrades.errors import MyTradesError
from mytrades.models import Split, Transaction
from mytrades.positions import Position, positions


def tx(day: int, units: str, price: str, fees: str = "0") -> Transaction:
    return Transaction("X", datetime(2021, 1, day), Decimal(units), Decimal(price), Decimal(fees))


def last(transactions: list[Transaction], splits: list[Split] | None = None) -> Position:
    return positions(transactions, splits or [])[-1][1]


def test_fifo_with_fees() -> None:
    position = last([tx(1, "10", "100", "10"), tx(2, "10", "200"), tx(3, "-15", "300", "5")])
    # Proceeds 4500 - 5; cost 1010 for the first lot and half of 2000 for the second.
    assert position == Position(Decimal(5), Decimal(1000), Decimal(2485))
    assert position.average_cost == 200


def test_split_keeps_cost() -> None:
    split = Split("X", date(2021, 1, 2), 4, 1)
    position = last([tx(1, "10", "400"), tx(2, "-20", "110")], [split])
    assert position == Position(Decimal(20), Decimal(2000), Decimal(200))


def test_uneven_split_can_be_sold_completely() -> None:
    split = Split("X", date(2021, 1, 2), 1, 3)
    position = last([tx(1, "10", "3"), tx(3, "-3.33333333", "9")], [split])
    assert position.units == 0
    assert position.cost == 0


def test_reverted_transaction_has_no_effect() -> None:
    kept = [tx(1, "10", "100")]
    reverted = [tx(2, "5", "300", "9"), tx(2, "-5", "300", "-9")]
    assert last(kept + reverted) == last(kept)


def test_overselling_is_reported() -> None:
    with pytest.raises(MyTradesError, match="more units sold than held on 2021-01-02"):
        positions([tx(1, "1", "1"), tx(2, "-2", "1")], [])
