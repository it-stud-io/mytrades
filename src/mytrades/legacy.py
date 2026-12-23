"""One-time import of the pipe-separated .dat files used before version 0.2."""

from dataclasses import dataclass
from pathlib import Path

from mytrades.errors import MyTradesError
from mytrades.models import (
    DepotItem,
    Transaction,
    normalize_symbol,
    parse_decimal,
    parse_timestamp,
)
from mytrades.storage import Storage

LEGACY_CURRENCY = "EUR"  # the old version asked for all amounts in EUR


@dataclass(frozen=True)
class ImportResult:
    items: int
    transactions: int
    restored: list[str]  # symbols that only occurred in transactions


def import_dat(directory: Path, storage: Storage) -> ImportResult:
    """Import depot.dat and transactions.dat into an empty database.

    Nothing is imported if any line is invalid; the .dat files are never changed.
    """
    if storage.items():
        raise MyTradesError("The import needs an empty database, but yours has items already.")
    depot_file = directory / "depot.dat"
    if not depot_file.is_file():
        raise MyTradesError(f"{depot_file} not found.")

    errors: list[str] = []
    items: dict[str, DepotItem] = {}
    for where, fields in _read(depot_file):
        try:
            if len(fields) < 3:
                raise MyTradesError("expected 3 fields.")
            symbol = normalize_symbol(fields[0])
            if symbol in items:
                raise MyTradesError(f"duplicate symbol {symbol}.")
            isin = fields[1].strip()
            # The old format did not escape "|" in names.
            name = "|".join(fields[2:]).strip() or symbol
            items[symbol] = DepotItem(
                symbol, name, LEGACY_CURRENCY, isin if isin not in ("", "-") else None
            )
        except MyTradesError as error:
            errors.append(f"{where}: {error}")

    transactions: list[Transaction] = []
    restored: list[str] = []
    for where, fields in _read(directory / "transactions.dat"):
        try:
            if len(fields) != 5:
                raise MyTradesError("expected 5 fields.")
            symbol = normalize_symbol(fields[0])
            transactions.append(
                Transaction(
                    symbol,
                    parse_timestamp(fields[1]),
                    parse_decimal(fields[2]),
                    parse_decimal(fields[3]),
                    parse_decimal(fields[4]),
                )
            )
        except MyTradesError as error:
            errors.append(f"{where}: {error}")
            continue
        # The old version could remove items that still had transactions.
        if symbol not in items:
            items[symbol] = DepotItem(symbol, symbol, LEGACY_CURRENCY)
            restored.append(symbol)

    if errors:
        raise MyTradesError("Nothing was imported. Please fix:\n" + "\n".join(errors))
    storage.add(items.values(), transactions)
    return ImportResult(len(items), len(transactions), restored)


def _read(path: Path) -> list[tuple[str, list[str]]]:
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except UnicodeDecodeError:
        raise MyTradesError(f"{path} is not UTF-8 encoded.") from None
    return [
        (f"{path.name}, line {number}", line.split("|"))
        for number, line in enumerate(lines, start=1)
        if line.strip()
    ]
