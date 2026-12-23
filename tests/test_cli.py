from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from mytrades import cli
from mytrades.models import DepotItem


class FakeQuotes:
    def lookup(self, symbol: str) -> DepotItem | None:
        return DepotItem(symbol, "SAP [SE]", "EUR") if symbol == "SAP.DE" else None


class NoQuotes:
    def lookup(self, symbol: str) -> DepotItem | None:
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
    assert "delete its 2 transactions" in result.output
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
