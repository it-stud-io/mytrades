"""SQLite persistence."""

import sqlite3
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import TracebackType
from typing import Self

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem, Transaction

SCHEMA_VERSION = 1

# Amounts are stored as text because SQLite has no exact decimal type.
_SCHEMA = """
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
"""


class Storage:
    """A depot database. Every write method is a single database transaction."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                self._db.executescript(_SCHEMA)
            elif version != SCHEMA_VERSION:
                raise MyTradesError(f"{path} was created by a newer version of MyTrades.")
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
        """Remove an item together with its transactions."""
        with self._db:
            self._db.execute("DELETE FROM trade WHERE symbol = ?", (symbol,))
            self._db.execute("DELETE FROM item WHERE symbol = ?", (symbol,))
