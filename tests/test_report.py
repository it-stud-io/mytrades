from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from mytrades.errors import MyTradesError
from mytrades.market import Market
from mytrades.models import DepotItem, Split, Transaction
from mytrades.quotes import History
from mytrades.report import Report, combine
from mytrades.storage import Storage

NOW = datetime(2021, 1, 8, 12)
D = [date(2021, 1, day) for day in range(1, 9)]


class FakeQuotes:
    def __init__(self, histories: dict[str, History]) -> None:
        self.histories = histories
        self.calls: list[tuple[str, date]] = []
        self.broken = False

    def lookup(self, symbol: str) -> DepotItem | None:
        raise NotImplementedError

    def history(self, symbol: str, start: date) -> History | None:
        self.calls.append((symbol, start))
        if self.broken:
            raise MyTradesError("offline")
        history = self.histories.get(symbol)
        if history is None:
            return None
        closes = {day: close for day, close in history.closes.items() if day >= start}
        return History(history.currency, closes, history.splits)


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[Storage]:
    with Storage(tmp_path / "test.db") as storage:
        yield storage


def tx(symbol: str, day: date, units: str, price: str) -> Transaction:
    moment = datetime(day.year, day.month, day.day, 9)
    return Transaction(symbol, moment, Decimal(units), Decimal(price), Decimal(0))


def closes(**prices: str) -> dict[date, Decimal]:
    return {D[int(day[1:]) - 1]: Decimal(price) for day, price in prices.items()}


def test_foreign_currency_is_converted(storage: Storage) -> None:
    storage.add([DepotItem("V", "Vodafone", "EUR")], [tx("V", D[3], "100", "1")])
    quotes = FakeQuotes(
        {
            "V": History("GBp", closes(d4="120", d5="125"), []),
            "GBPEUR=X": History("EUR", closes(d3="1.1", d5="1.2"), []),
        }
    )
    market = Market(storage, quotes, NOW)
    [holding] = Report(storage, market).holdings()
    assert holding.price == Decimal("1.5")
    assert holding.value == 150
    assert holding.unrealized == 50
    assert market.warnings == []


def test_cache(storage: Storage) -> None:
    item = DepotItem("A", "A", "EUR")
    quotes = FakeQuotes({"A": History("EUR", closes(d4="1", d5="2"), [])})
    Market(storage, quotes, NOW).prices(item, D[3])
    Market(storage, quotes, NOW + timedelta(minutes=30)).prices(item, D[3])
    assert len(quotes.calls) == 1  # still fresh

    later = NOW + timedelta(hours=2)
    quotes.histories["A"].closes.update(closes(d5="3", d6="4"))
    prices = Market(storage, quotes, later).prices(item, D[3])
    assert quotes.calls[-1] == ("A", D[4])  # only what's new
    assert prices is not None
    assert prices.closes == [1, 3, 4]

    Market(storage, quotes, later).prices(item, D[2])
    assert quotes.calls[-1] == ("A", D[2] - timedelta(days=10))  # an older one was added

    quotes.broken = True
    market = Market(storage, quotes, later + timedelta(hours=2))
    assert market.prices(item, D[2]) == prices
    assert market.warnings == ["offline"]
    assert Market(storage, None, later).prices(item, D[2]) == prices


def test_one_bad_item_does_not_hide_the_others(storage: Storage) -> None:
    storage.add(
        [DepotItem(symbol, symbol, "EUR") for symbol in ("GOOD", "OVERSOLD", "UNLISTED")],
        [
            tx("GOOD", D[3], "1", "1"),
            tx("OVERSOLD", D[3], "-1", "1"),
            tx("UNLISTED", D[3], "1", "1"),
        ],
    )
    market = Market(storage, FakeQuotes({"GOOD": History("EUR", closes(d4="2"), [])}), NOW)
    good, unlisted = Report(storage, market).holdings()
    assert good.value == 2
    assert unlisted.value is None
    assert unlisted.unrealized is None
    assert any("OVERSOLD" in warning for warning in market.warnings)
    assert any("UNLISTED" in warning for warning in market.warnings)


def test_split(storage: Storage) -> None:
    item = DepotItem("A", "A", "USD")
    storage.add([item], [tx("A", D[3], "10", "400")])
    split = Split("A", D[5], 4, 1)
    history = History("USD", closes(d4="400", d5="440", d6="120"), [split])
    market = Market(storage, FakeQuotes({"A": history}), NOW)
    report = Report(storage, market)
    report.holdings()
    assert "mytrades tx split A 4:1 --date 2021-01-06" in market.warnings[0]

    market.warnings.clear()
    storage.put_split(split)
    development = report.development(item)
    assert market.warnings == []
    assert development is not None
    assert development.values == [4000, 4400, 4800]
    assert development.costs == [4000, 4000, 4000]
    assert development.prices == [100, 110, 120]


def test_combine_carries_the_last_price_forward(storage: Storage) -> None:
    items = [DepotItem("A", "A", "EUR"), DepotItem("B", "B", "EUR")]
    storage.add(items, [tx("A", D[2], "1", "1"), tx("B", D[3], "2", "5")])
    quotes = FakeQuotes(
        {
            "A": History("EUR", closes(d3="1", d5="3"), []),
            "B": History("EUR", closes(d4="6"), []),
        }
    )
    report = Report(storage, Market(storage, quotes, NOW))
    developments = [d for item in items if (d := report.development(item))]
    days, values, costs = combine(developments)
    assert days == [D[2], D[3], D[4]]
    assert values == [1, 13, 15]
    assert costs == [1, 11, 11]
