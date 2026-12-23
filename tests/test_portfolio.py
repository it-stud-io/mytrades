import sqlite3
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem, Dividend, Split, Transaction
from mytrades.portfolio import Portfolio
from mytrades.storage import _MIGRATIONS, Storage

SAP = DepotItem("SAP.DE", "SAP SE", "EUR")
NOW = datetime(2024, 2, 29, 12)


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[Storage]:
    with Storage(tmp_path / "test.db") as storage:
        storage.add(items=[SAP])
        yield storage


def tx(units: str, when: datetime = NOW, price: str = "0.1") -> Transaction:
    return Transaction("SAP.DE", when, Decimal(units), Decimal(price), Decimal("0"))


def test_data_survives_reopening_exactly(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "test.db"
    with Storage(path) as storage:
        storage.add([SAP], [tx("0.1")])
    with Storage(path) as storage:
        assert storage.items() == [SAP]
        assert storage.transactions("SAP.DE") == [tx("0.1")]


def test_failed_write_changes_nothing(storage: Storage) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        storage.add(items=[DepotItem("NEW", "New", "EUR"), SAP])
    assert storage.items() == [SAP]


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "new.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(MyTradesError, match="newer version"):
        Storage(path)


def test_duplicate_item_is_refused(storage: Storage) -> None:
    with pytest.raises(MyTradesError, match="already"):
        Portfolio(storage).add_item(SAP)


@pytest.mark.parametrize(("units", "price"), [("0", "1"), ("1", "-1")])
def test_invalid_transaction_is_refused(storage: Storage, units: str, price: str) -> None:
    with pytest.raises(MyTradesError):
        Portfolio(storage).add_transaction(tx(units, price=price))
    assert storage.transactions("SAP.DE") == []


def test_remove_without_transactions(storage: Storage) -> None:
    Portfolio(storage).remove_item("SAP.DE", NOW)
    assert storage.items() == []


@pytest.mark.parametrize(
    ("sell_units", "sold_on", "reason"),
    [
        ("-1", datetime(2020, 1, 1), "still hold"),
        ("-3", datetime(2021, 2, 28, 12), "less than 3 years"),
    ],
)
def test_remove_is_refused(
    storage: Storage, sell_units: str, sold_on: datetime, reason: str
) -> None:
    storage.add(transactions=[tx("3", datetime(2019, 1, 1)), tx(sell_units, sold_on)])
    with pytest.raises(MyTradesError, match=reason):
        Portfolio(storage).remove_item("SAP.DE", NOW)
    assert len(storage.transactions("SAP.DE")) == 2


def test_remove_after_retention_deletes_transactions(storage: Storage) -> None:
    # 0.1 + 0.2 - 0.3 is only zero with exact decimals.
    old = datetime(2021, 2, 28, 11)
    storage.add(transactions=[tx("0.1", old), tx("0.2", old), tx("-0.3", old)])
    Portfolio(storage).remove_item("SAP.DE", NOW)
    assert storage.items() == []
    assert storage.transactions("SAP.DE") == []


def test_remove_after_split(storage: Storage) -> None:
    storage.add(transactions=[tx("10", datetime(2019, 1, 1)), tx("-40", datetime(2020, 1, 1))])
    storage.put_split(Split("SAP.DE", date(2019, 6, 1), 4, 1))
    Portfolio(storage).remove_item("SAP.DE", NOW)
    assert storage.items() == []


@pytest.mark.parametrize("version", range(1, len(_MIGRATIONS)))
def test_older_database_is_upgraded(tmp_path: Path, version: int) -> None:
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    for script in _MIGRATIONS[:version]:
        db.executescript(script)
    db.execute("INSERT INTO item VALUES ('SAP.DE', 'SAP SE', 'EUR', NULL)")
    db.commit()
    db.close()
    with Storage(path) as storage:
        assert storage.items() == [SAP]
        assert storage.splits("SAP.DE") == []
        assert storage.dividends("SAP.DE") == []


def test_dividend_needs_an_earlier_transaction(storage: Storage) -> None:
    portfolio = Portfolio(storage)
    dividend = Dividend("SAP.DE", date(2020, 5, 1), Decimal("35.25"))
    with pytest.raises(MyTradesError, match="no transactions up to 2020-05-01"):
        portfolio.add_dividend(dividend)
    storage.add(transactions=[tx("1", datetime(2020, 5, 1, 9))])
    portfolio.add_dividend(dividend)
    with pytest.raises(MyTradesError, match="zero"):
        portfolio.add_dividend(Dividend("SAP.DE", date(2020, 5, 1), Decimal(0)))
    assert storage.dividends("SAP.DE") == [dividend]


def test_recent_dividend_prevents_removal(storage: Storage) -> None:
    storage.add(transactions=[tx("1", datetime(2020, 1, 1)), tx("-1", datetime(2020, 1, 2))])
    storage.add_dividend(Dividend("SAP.DE", date(2021, 3, 1), Decimal(1)))
    with pytest.raises(MyTradesError, match="less than 3 years"):
        Portfolio(storage).remove_item("SAP.DE", NOW)
    Portfolio(storage).remove_item("SAP.DE", datetime(2024, 3, 2))
    assert storage.dividends("SAP.DE") == []
