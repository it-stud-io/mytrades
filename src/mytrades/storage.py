"""SQLite persistence."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import TracebackType
from typing import Self

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem, Dividend, Split, Transaction

# Amounts are stored as text because SQLite has no exact decimal type.
# Each script upgrades the schema by one version; never change a released one.
_MIGRATIONS = [
    """
BEGIN;
CREATE TABLE item (
    symbol TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    currency TEXT NOT NULL,
    isin TEXT
);
CREATE TABLE trade (
    id INTEGER PRIMARY KEY,
    symbol TEXT NOT NULL REFERENCES item (symbol),
    timestamp TEXT NOT NULL,
    units TEXT NOT NULL,
    unit_price TEXT NOT NULL,
    fees TEXT NOT NULL
);
CREATE INDEX trade_symbol ON trade (symbol, timestamp);
PRAGMA user_version = 1;
COMMIT;
""",
    """
BEGIN;
CREATE TABLE split (
    symbol TEXT NOT NULL REFERENCES item (symbol),
    date TEXT NOT NULL,
    new INTEGER NOT NULL,
    old INTEGER NOT NULL,
    PRIMARY KEY (symbol, date)
);
-- The tables below only cache online data, for items as well as exchange rates.
CREATE TABLE quote_source (
    symbol TEXT PRIMARY KEY,
    currency TEXT NOT NULL,
    start TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE TABLE quote (
    symbol TEXT NOT NULL,
    date TEXT NOT NULL,
    close TEXT NOT NULL,
    PRIMARY KEY (symbol, date)
) WITHOUT ROWID;
CREATE TABLE quote_split (
    symbol TEXT NOT NULL,
    date TEXT NOT NULL,
    new INTEGER NOT NULL,
    old INTEGER NOT NULL,
    PRIMARY KEY (symbol, date)
);
PRAGMA user_version = 2;
COMMIT;
""",
    """
BEGIN;
CREATE TABLE dividend (
    id INTEGER PRIMARY KEY,
    symbol TEXT NOT NULL REFERENCES item (symbol),
    date TEXT NOT NULL,
    amount TEXT NOT NULL
);
CREATE INDEX dividend_symbol ON dividend (symbol, date);
PRAGMA user_version = 3;
COMMIT;
""",
]


# All tables with data of an item; the item itself is last because the others refer to it.
_ITEM_TABLES = ("trade", "dividend", "split", "quote", "quote_split", "quote_source", "item")


@dataclass(frozen=True)
class QuoteSource:
    currency: str
    start: date  # quotes were requested from this day on
    fetched_at: datetime


class Storage:
    """A depot database. Every write method is a single database transaction."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(_MIGRATIONS):
                raise MyTradesError(f"{path} was created by a newer version of MyTrades.")
            for script in _MIGRATIONS[version:]:
                self._db.executescript(script)
        except BaseException:
            self._db.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._db.close()

    def items(self) -> list[DepotItem]:
        rows = self._db.execute("SELECT symbol, name, currency, isin FROM item ORDER BY symbol")
        return [DepotItem(*row) for row in rows]

    def item(self, symbol: str) -> DepotItem | None:
        row = self._db.execute(
            "SELECT symbol, name, currency, isin FROM item WHERE symbol = ?", (symbol,)
        ).fetchone()
        return DepotItem(*row) if row else None

    def transactions(self, symbol: str) -> list[Transaction]:
        rows = self._db.execute(
            "SELECT symbol, timestamp, units, unit_price, fees FROM trade"
            " WHERE symbol = ? ORDER BY timestamp, id",
            (symbol,),
        )
        return [
            Transaction(
                symbol, datetime.fromisoformat(ts), Decimal(units), Decimal(price), Decimal(fees)
            )
            for symbol, ts, units, price, fees in rows
        ]

    def add(
        self, items: Iterable[DepotItem] = (), transactions: Iterable[Transaction] = ()
    ) -> None:
        """Add all given records, or none of them if one fails."""
        with self._db:
            self._db.executemany(
                "INSERT INTO item (symbol, name, currency, isin) VALUES (?, ?, ?, ?)",
                [(i.symbol, i.name, i.currency, i.isin) for i in items],
            )
            self._db.executemany(
                "INSERT INTO trade (symbol, timestamp, units, unit_price, fees)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (
                        t.symbol,
                        t.timestamp.isoformat(sep=" ", timespec="seconds"),
                        str(t.units),
                        str(t.unit_price),
                        str(t.fees),
                    )
                    for t in transactions
                ],
            )

    def remove(self, symbol: str) -> None:
        """Remove an item together with everything recorded for it."""
        with self._db:
            for table in _ITEM_TABLES:
                self._db.execute(f"DELETE FROM {table} WHERE symbol = ?", (symbol,))

    def dividends(self, symbol: str) -> list[Dividend]:
        rows = self._db.execute(
            "SELECT symbol, date, amount FROM dividend WHERE symbol = ? ORDER BY date, id",
            (symbol,),
        )
        return [
            Dividend(symbol, date.fromisoformat(day), Decimal(amount))
            for symbol, day, amount in rows
        ]

    def add_dividend(self, dividend: Dividend) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO dividend (symbol, date, amount) VALUES (?, ?, ?)",
                (dividend.symbol, dividend.date.isoformat(), str(dividend.amount)),
            )

    def splits(self, symbol: str) -> list[Split]:
        return self._splits("split", symbol)

    def put_split(self, split: Split) -> None:
        """Record a split, replacing one on the same day."""
        with self._db:
            self._put_splits("split", [split])

    def quote_source(self, symbol: str) -> QuoteSource | None:
        row = self._db.execute(
            "SELECT currency, start, fetched_at FROM quote_source WHERE symbol = ?", (symbol,)
        ).fetchone()
        if row is None:
            return None
        return QuoteSource(row[0], date.fromisoformat(row[1]), datetime.fromisoformat(row[2]))

    def quotes(self, symbol: str) -> dict[date, Decimal]:
        """Return closing prices as traded, i.e. not adjusted for splits, by date."""
        rows = self._db.execute(
            "SELECT date, close FROM quote WHERE symbol = ? ORDER BY date", (symbol,)
        )
        return {date.fromisoformat(day): Decimal(close) for day, close in rows}

    def quote_splits(self, symbol: str) -> list[Split]:
        """Return the splits reported by the quote provider."""
        return self._splits("quote_split", symbol)

    def put_quotes(
        self,
        symbol: str,
        source: QuoteSource,
        quotes: dict[date, Decimal],
        splits: Iterable[Split],
    ) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO quote_source (symbol, currency, start, fetched_at)"
                " VALUES (?, ?, ?, ?)",
                (symbol, source.currency, source.start.isoformat(), source.fetched_at.isoformat()),
            )
            self._db.executemany(
                "INSERT OR REPLACE INTO quote (symbol, date, close) VALUES (?, ?, ?)",
                [(symbol, day.isoformat(), str(close)) for day, close in quotes.items()],
            )
            self._put_splits("quote_split", splits)

    def _splits(self, table: str, symbol: str) -> list[Split]:
        rows = self._db.execute(
            f"SELECT symbol, date, new, old FROM {table} WHERE symbol = ? ORDER BY date", (symbol,)
        )
        return [Split(symbol, date.fromisoformat(day), new, old) for symbol, day, new, old in rows]

    def _put_splits(self, table: str, splits: Iterable[Split]) -> None:
        self._db.executemany(
            f"INSERT OR REPLACE INTO {table} (symbol, date, new, old) VALUES (?, ?, ?, ?)",
            [(s.symbol, s.date.isoformat(), s.new, s.old) for s in splits],
        )
