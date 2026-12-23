from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from mytrades import cli
from mytrades.models import DepotItem
from mytrades.quotes import History


class FakeQuotes:
    def lookup(self, symbol: str) -> DepotItem | None:
        return DepotItem(symbol, "SAP [SE]", "EUR") if symbol == "SAP.DE" else None

    def history(self, symbol: str, start: date) -> History | None:
        closes = {date(2021, 4, 19): Decimal(100), date(2021, 4, 20): Decimal(130)}
        return History("EUR", closes, [])


class NoQuotes:
    def lookup(self, symbol: str) -> DepotItem | None:
        raise AssertionError("must not go online")

    def history(self, symbol: str, start: date) -> History | None:
        raise AssertionError("must not go online")


@pytest.fixture(autouse=True)
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MYTRADES_DB", str(tmp_path / "test.db"))
    monkeypatch.setattr(cli, "quote_provider", FakeQuotes)


def run(*args: str, answers: str = "") -> Result:
    return CliRunner().invoke(cli.app, args, input=answers)


def test_whole_workflow(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run("depot", "add", "sap.de", answers="y\n").exit_code == 0
    assert "SAP [SE]" in run("depot", "list").output

    # Only adding an item may contact Yahoo.
    monkeypatch.setattr(cli, "quote_provider", NoQuotes)
    result = run("tx", "add", "sap.de", answers="1,5\n100,10\n5\n2021-04-19 09:30\n")
    assert result.exit_code == 0, result.output
    options = ["--units", "-1.5", "--price", "120", "--fees", "0", "--date", "2021-05-01"]
    result = run("tx", "add", "SAP.DE", *options)
    assert result.exit_code == 0, result.output
    listing = run("tx", "list").output
    assert "100.10" in listing
    assert "-1.5" in listing

    result = run("depot", "remove", "SAP.DE", answers="y\n")
    assert "delete its 2 transactions and 0 dividends" in result.output
    assert "empty" in run("depot", "list").output


def test_declining_adds_nothing() -> None:
    assert run("depot", "add", "SAP.DE", answers="n\n").exit_code == 1
    assert "empty" in run("depot", "list").output


def test_add_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "quote_provider", NoQuotes)
    result = run("depot", "add", "X", "--name", "Fund", "--currency", "usd", "--yes")
    assert result.exit_code == 0, result.output
    assert "USD" in run("depot", "list").output


@pytest.mark.parametrize(
    "args",
    [
        ("depot", "add", "NOPE"),
        ("depot", "remove", "NOPE"),
        ("tx", "list", "NOPE"),
        ("tx", "add", "NOPE", "--units", "1", "--price", "1", "--fees", "0"),
        ("import-dat", "does-not-exist"),
    ],
)
def test_expected_errors_are_messages(args: tuple[str, ...]) -> None:
    result = run(*args)
    assert result.exit_code == 1
    assert "Error: " in result.output


def test_holdings_and_chart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    run("depot", "add", "SAP.DE", "--yes", "--name", "</script>")
    run(
        "tx",
        "add",
        "SAP.DE",
        "--units",
        "10",
        "--price",
        "100",
        "--date",
        "2021-04-19",
        answers="0\n",
    )
    output = run("holdings").output
    assert "1,300.00" in output
    assert "+300.00" in output

    monkeypatch.setattr(cli, "quote_provider", NoQuotes)
    path = tmp_path / "out.html"
    for args in (["SAP.DE"], []):
        result = run("chart", *args, "--offline", "--no-open", "-o", str(path))
        assert result.exit_code == 0, result.output
        html = path.read_text(encoding="utf-8")
        assert "1300.0" in html
        assert html.count("</script>") == 1
        assert "/*DATA*/" not in html


def test_chart_without_data() -> None:
    result = run("chart", "--no-open")
    assert result.exit_code == 1
    assert "nothing to chart" in result.output


def test_csv_round_trip(tmp_path: Path) -> None:
    run("depot", "add", "SAP.DE", "--yes")
    source = tmp_path / "in.csv"
    source.write_text(
        "symbol;date;units;unit_price;fees\n"
        "sap.de;2021-04-19;1,5;100,10;\n"
        "SAP.DE;2021-04-19;1,5;100,10;0\n",
        encoding="utf-8-sig",
    )
    assert "Imported 2 transactions, skipped 0" in run("tx", "import", str(source)).output
    target = tmp_path / "out.csv"
    assert "Exported 2" in run("tx", "export", str(target)).output
    assert run("tx", "export", str(target)).exit_code == 1  # never overwrites
    assert "Imported 0 transactions, skipped 2" in run("tx", "import", str(target)).output


def test_csv_import_is_all_or_nothing(tmp_path: Path) -> None:
    run("depot", "add", "SAP.DE", "--yes")
    source = tmp_path / "in.csv"
    source.write_text(
        "symbol,date,units,unit_price,fees\nSAP.DE,2021-04-19,1,1,0\nNOPE,2021-04-19,1,1,0\n"
    )
    result = run("tx", "import", str(source))
    assert result.exit_code == 1
    assert "line 3: NOPE" in result.output
    assert "No transactions" in run("tx", "list").output


def test_dividends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    run("depot", "add", "SAP.DE", "--yes")
    options = ["--units", "10", "--price", "100", "--fees", "0", "--date", "2021-04-19"]
    run("tx", "add", "SAP.DE", *options)
    result = run("dividend", "add", "sap.de", answers="1.018,50\n2021-05-14\n")
    assert result.exit_code == 0, result.output
    for amount in ("20", "-20"):  # added by mistake, then reverted
        run("dividend", "add", "SAP.DE", "--amount", amount, "--date", "2021-05-15")
    assert "1,018.50" in run("dividend", "list").output
    output = run("holdings").output
    assert output.count("1,018.50") == 2  # item and total
    assert "+1,018.50" not in output


def test_five_digit_amounts_fit_a_standard_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    run("depot", "add", "SAP.DE", "--yes")
    for units, price in (("1000", "50.5"), ("-500", "99.99")):
        options = ["--units", units, "--price", price, "--fees", "0", "--date", "2021-04-19"]
        run("tx", "add", "SAP.DE", *options)
    run("dividend", "add", "SAP.DE", "--amount", "12345.67", "--date", "2021-05-01")
    output = run("holdings").output
    for amount in ("65,000.00", "+39,750.00", "+24,745.00", "12,345.67"):
        assert output.count(amount) == 2, output
