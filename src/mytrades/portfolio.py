"""Business rules for the depot."""

from datetime import datetime, time

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem, Dividend, Split, Transaction, normalize_symbol
from mytrades.positions import EPSILON, units_held
from mytrades.storage import Storage

RETENTION_YEARS = 3


class Portfolio:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def items(self) -> list[DepotItem]:
        return self._storage.items()

    def item(self, symbol: str) -> DepotItem:
        symbol = normalize_symbol(symbol)
        item = self._storage.item(symbol)
        if item is None:
            raise MyTradesError(f"{symbol} is not in your depot.")
        return item

    def ensure_new(self, symbol: str) -> None:
        if self._storage.item(symbol) is not None:
            raise MyTradesError(f"{symbol} is already in your depot.")

    def add_item(self, item: DepotItem) -> None:
        self.ensure_new(item.symbol)
        self._storage.add(items=[item])

    def transactions(self, symbol: str) -> list[Transaction]:
        return self._storage.transactions(symbol)

    def splits(self, symbol: str) -> list[Split]:
        return self._storage.splits(symbol)

    def add_split(self, split: Split) -> None:
        self.item(split.symbol)
        self._storage.put_split(split)

    def dividends(self, symbol: str) -> list[Dividend]:
        return self._storage.dividends(symbol)

    def add_dividend(self, dividend: Dividend) -> None:
        self.item(dividend.symbol)
        if dividend.amount == 0:
            raise MyTradesError("The amount must not be zero.")
        # Units may have been sold between the record date and the payment, so it is enough
        # that there was a transaction before.
        transactions = self._storage.transactions(dividend.symbol)
        if not transactions or transactions[0].timestamp.date() > dividend.date:
            raise MyTradesError(
                f"{dividend.symbol} has no transactions up to {dividend.date}."
                " Add the purchase first, or check the date."
            )
        self._storage.add_dividend(dividend)

    def add_transaction(self, transaction: Transaction) -> None:
        self.check_transaction(transaction)
        self._storage.add(transactions=[transaction])

    def check_transaction(self, transaction: Transaction) -> None:
        self.item(transaction.symbol)
        if transaction.units == 0:
            raise MyTradesError("Units must not be zero.")
        if transaction.unit_price < 0:
            raise MyTradesError("The unit price must not be negative; use negative units to sell.")
        # Negative fees are allowed: they are needed to revert a transaction.

    def check_removable(self, symbol: str, now: datetime) -> None:
        """Raise unless the item has no transactions, or is sold off and past retention."""
        transactions = self._storage.transactions(symbol)
        if not transactions:
            return
        units = units_held(transactions, self._storage.splits(symbol))
        if abs(units) > EPSILON:
            raise MyTradesError(f"{symbol} can't be removed: you still hold {units:f} units.")
        last = max(
            [transactions[-1].timestamp]
            + [
                datetime.combine(dividend.date, time.min)
                for dividend in self._storage.dividends(symbol)
            ]
        )
        if last >= _years_before(now, RETENTION_YEARS):
            raise MyTradesError(
                f"{symbol} can't be removed: its last transaction or dividend is less than"
                f" {RETENTION_YEARS} years old."
            )

    def remove_item(self, symbol: str, now: datetime) -> None:
        self.check_removable(symbol, now)
        self._storage.remove(symbol)


def _years_before(moment: datetime, years: int) -> datetime:
    try:
        return moment.replace(year=moment.year - years)
    except ValueError:  # 29 February
        return moment.replace(year=moment.year - years, day=28)
