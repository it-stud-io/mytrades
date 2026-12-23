from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest

from mytrades.errors import MyTradesError
from mytrades.legacy import import_dat
from mytrades.models import DepotItem
from mytrades.storage import Storage


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[Storage]:
    with Storage(tmp_path / "test.db") as storage:
        yield storage


def write(directory: Path, depot: str, transactions: str) -> None:
    (directory / "depot.dat").write_text(depot, encoding="utf-8")
    (directory / "transactions.dat").write_text(transactions, encoding="utf-8")


def test_import(tmp_path: Path, storage: Storage) -> None:
    write(
        tmp_path,
        "SAP.DE|-|SAP SE\nX|DE0007164600|Ünicode|Name\n",
        "SAP.DE|2021-04-19 09:30:00|1,5|100.10|5\nGONE|2021-04-20 00:00:00|-2|3|0\n",
    )
    result = import_dat(tmp_path, storage)
    assert (result.items, result.transactions, result.restored) == (3, 2, ["GONE"])
    assert storage.item("SAP.DE") == DepotItem("SAP.DE", "SAP SE", "EUR")
    assert storage.item("X") == DepotItem("X", "Ünicode|Name", "EUR", "DE0007164600")
    assert storage.transactions("SAP.DE")[0].units == Decimal("1.5")
    with pytest.raises(MyTradesError, match="empty database"):
        import_dat(tmp_path, storage)


def test_invalid_lines_abort_the_import(tmp_path: Path, storage: Storage) -> None:
    write(tmp_path, "SAP.DE|-|SAP SE\n", "SAP.DE|2021-04-19 09:30:00|ten|1|0\nSAP.DE|x\n")
    with pytest.raises(MyTradesError) as error:
        import_dat(tmp_path, storage)
    assert "line 1: 'ten'" in str(error.value)
    assert "line 2: expected 5" in str(error.value)
    assert storage.items() == []


def test_missing_files(tmp_path: Path, storage: Storage) -> None:
    with pytest.raises(MyTradesError, match="not found"):
        import_dat(tmp_path, storage)
