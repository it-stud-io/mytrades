"""Exchange of transactions as CSV files."""

import csv
from collections.abc import Iterable
from pathlib import Path

from mytrades.errors import MyTradesError
from mytrades.models import Transaction, normalize_symbol, parse_decimal, parse_timestamp

COLUMNS = ["symbol", "date", "units", "unit_price", "fees"]


def write_csv(path: Path, transactions: Iterable[Transaction]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for t in transactions:
            writer.writerow(
                [
                    t.symbol,
                    t.timestamp.isoformat(sep=" "),
                    f"{t.units:f}",
                    f"{t.unit_price:f}",
                    f"{t.fees:f}",
                ]
            )


def read_csv(path: Path) -> list[tuple[int, Transaction]]:
    """Return line numbers and transactions; the separator is a comma or a semicolon."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            header = file.readline()
            delimiter = ";" if ";" in header else ","
            file.seek(0)
            reader = csv.DictReader(file, delimiter=delimiter)
            missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise MyTradesError(f"{path} lacks the columns: {', '.join(missing)}.")
            rows = [(reader.line_num, row) for row in reader]
    except UnicodeDecodeError:
        raise MyTradesError(f"{path} is not UTF-8 encoded.") from None
    except csv.Error as error:
        raise MyTradesError(f"{path} is not a valid CSV file: {error}") from None

    errors = []
    result = []
    for line, row in rows:
        try:
            result.append(
                (
                    line,
                    Transaction(
                        normalize_symbol(row["symbol"] or ""),
                        parse_timestamp(row["date"] or ""),
                        parse_decimal(row["units"] or ""),
                        parse_decimal(row["unit_price"] or ""),
                        parse_decimal(row["fees"] or "0"),
                    ),
                )
            )
        except MyTradesError as error:
            errors.append(f"line {line}: {error}")
    if errors:
        raise MyTradesError("Nothing was imported. Please fix:\n" + "\n".join(errors))
    return result
