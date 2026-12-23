"""Command line interface."""

import sqlite3
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import typer
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from mytrades.chart import depot_charts, item_charts, render
from mytrades.csvfile import read_csv, write_csv
from mytrades.errors import MyTradesError
from mytrades.legacy import import_dat
from mytrades.market import Market
from mytrades.models import (
    DepotItem,
    Dividend,
    Split,
    Transaction,
    normalize_currency,
    normalize_symbol,
    parse_decimal,
    parse_ratio,
    parse_timestamp,
)
from mytrades.portfolio import Portfolio
from mytrades.positions import new_transactions
from mytrades.quotes import QuoteProvider, YahooQuotes
from mytrades.report import Holding, Report
from mytrades.storage import Storage

app = typer.Typer(no_args_is_help=True, help="Manage your personal stock depot.")
depot_app = typer.Typer(no_args_is_help=True, help="List, add and remove depot items.")
tx_app = typer.Typer(no_args_is_help=True, help="List and add transactions.")
dividend_app = typer.Typer(no_args_is_help=True, help="List and add dividends.")
app.add_typer(depot_app, name="depot")
app.add_typer(tx_app, name="tx")
app.add_typer(dividend_app, name="dividend")

Symbol = Annotated[str, typer.Argument(help="Yahoo Finance symbol, e.g. SAP.DE")]
Offline = Annotated[bool, typer.Option("--offline", help="Only use prices fetched before.")]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Don't ask for confirmation.")]


def quote_provider() -> QuoteProvider:
    return YahooQuotes()


@app.callback()
def main(
    ctx: typer.Context,
    db: Annotated[
        Path | None,
        typer.Option(envvar="MYTRADES_DB", help="Database file (default: user app directory)."),
    ] = None,
) -> None:
    ctx.obj = db or Path(typer.get_app_dir("mytrades")) / "mytrades.db"


@contextmanager
def open_storage(ctx: typer.Context) -> Iterator[Storage]:
    """Open the database and turn expected errors into a message and exit code 1."""
    try:
        with Storage(ctx.obj) as storage:
            yield storage
    except (MyTradesError, sqlite3.Error, OSError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None


@app.command()
def holdings(ctx: typer.Context, offline: Offline = False) -> None:
    """Show what you hold, what it is worth, and your gains."""
    with open_storage(ctx) as storage:
        market = Market(storage, None if offline else quote_provider(), datetime.now())
        rows = Report(storage, market).holdings()
    if rows:
        # Kept narrow, and folding instead of cutting off, so that no digits get lost.
        table = Table(
            "Symbol", box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, collapse_padding=True
        )
        headings = ("Units", "Avg.\ncost", "Price", "Value", "Unrealized", "Realized", "Dividends")
        for heading in headings:
            table.add_column(heading, justify="right", overflow="fold")
        for currency in sorted({row.item.currency for row in rows}):
            group = [row for row in rows if row.item.currency == currency]
            for row in group:
                table.add_row(*_holding_cells(row))
            table.add_section()
            table.add_row(f"Total {currency}", "", "", "", *_total_cells(group), style="bold")
            table.add_section()
        Console().print(table)
        if any(row.value is None for row in rows):
            typer.echo("Totals of value and unrealized gain leave out items without a price.")
    elif not market.warnings:
        typer.echo("No transactions.")
    _print_warnings(market)


def _holding_cells(row: Holding) -> list[str]:
    return [
        row.item.symbol,
        f"{round(row.position.units, 6).normalize():,f}",
        _amount(row.position.average_cost),
        _amount(row.price),
        _amount(row.value),
        _gain(row.unrealized),
        _gain(row.position.realized),
        _amount(row.dividends),
    ]


def _total_cells(rows: list[Holding]) -> list[str]:
    zero = Decimal(0)
    return [
        _amount(sum((row.value for row in rows if row.value is not None), zero)),
        _gain(sum((row.unrealized for row in rows if row.unrealized is not None), zero)),
        _gain(sum((row.position.realized for row in rows), zero)),
        _amount(sum((row.dividends for row in rows), zero)),
    ]


def _amount(value: Decimal | None) -> str:
    return "-" if value is None else f"{value:,.2f}"


def _gain(value: Decimal | None) -> str:
    if value is None:
        return "-"
    text = f"{value:+,.2f}"
    if round(value, 2) == 0:
        return "0.00"
    return f"[{'green' if value > 0 else 'red'}]{text}[/]"


def _print_warnings(market: Market) -> None:
    for warning in dict.fromkeys(market.warnings):
        typer.echo(f"Warning: {warning}", err=True)


@app.command()
def chart(
    ctx: typer.Context,
    symbol: Annotated[
        str | None, typer.Argument(help="Chart this item instead of the whole depot.")
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="HTML file (default: chart.html next to the database)"),
    ] = None,
    show: Annotated[bool, typer.Option("--open/--no-open", help="Open it in the browser.")] = True,
    offline: Offline = False,
) -> None:
    """Create an HTML chart of the depot's or an item's development."""
    path = output or ctx.obj.parent / "chart.html"
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        items = [portfolio.item(symbol)] if symbol else portfolio.items()
        market = Market(storage, None if offline else quote_provider(), datetime.now())
        report = Report(storage, market)
        developments = [d for item in items if (d := report.development(item)) is not None]
        _print_warnings(market)
        if not developments:
            raise MyTradesError("There is nothing to chart: no transactions with known prices.")
        if symbol:
            title = f"{items[0].symbol} - {items[0].name}"
            html = render(title, item_charts(developments[0]))
        else:
            html = render("My depot", depot_charts(developments))
        path.write_text(html, encoding="utf-8")
    typer.echo(f"Wrote {path}.")
    if show:
        webbrowser.open(path.resolve().as_uri())


@depot_app.command("list")
def depot_list(ctx: typer.Context) -> None:
    """List all depot items."""
    with open_storage(ctx) as storage:
        items = Portfolio(storage).items()
    if not items:
        typer.echo("Your depot is empty.")
        return
    table = Table("Symbol", "ISIN", "Name", "Currency")
    for item in items:
        table.add_row(item.symbol, item.isin or "", escape(item.name), item.currency)
    Console().print(table)


@depot_app.command("add")
def depot_add(
    ctx: typer.Context,
    symbol: Symbol,
    name: Annotated[str | None, typer.Option(help="Use this name instead of Yahoo's.")] = None,
    currency: Annotated[
        str | None, typer.Option(help="Currency you book in (default: the quote currency).")
    ] = None,
    isin: Annotated[str | None, typer.Option(help="ISIN, for your reference.")] = None,
    yes: Yes = False,
) -> None:
    """Add an item. Yahoo is not contacted if both --name and --currency are given."""
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        symbol = normalize_symbol(symbol)
        portfolio.ensure_new(symbol)
        if currency is not None:
            currency = normalize_currency(currency)
        if not name or not currency:
            found = quote_provider().lookup(symbol)
            if found is None:
                raise MyTradesError(f"Yahoo Finance doesn't know the symbol {symbol}.")
            name = name or found.name
            currency = currency or found.currency
        item = DepotItem(symbol, name, currency, isin.strip().upper() if isin else None)
        if not yes:
            typer.confirm(f"Add {symbol} - {name} ({currency}) to your depot?", abort=True)
        portfolio.add_item(item)
    typer.echo(f"Added {symbol}.")


@depot_app.command("remove")
def depot_remove(ctx: typer.Context, symbol: Symbol, yes: Yes = False) -> None:
    """Remove an item that has no holdings and no recent transactions."""
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        item = portfolio.item(symbol)
        portfolio.check_removable(item.symbol, datetime.now())
        count = len(portfolio.transactions(item.symbol))
        dividends = len(portfolio.dividends(item.symbol))
        if not yes:
            extra = (
                f" and delete its {count} transactions and {dividends} dividends" if count else ""
            )
            typer.confirm(f"Remove {item.symbol} - {item.name}{extra}?", abort=True)
        portfolio.remove_item(item.symbol, datetime.now())
    typer.echo(f"Removed {item.symbol}.")


@tx_app.command("list")
def tx_list(
    ctx: typer.Context,
    symbol: Annotated[str | None, typer.Argument(help="Only show this symbol.")] = None,
) -> None:
    """List transactions, grouped by depot item."""
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        items = [portfolio.item(symbol)] if symbol else portfolio.items()
        groups = [
            (item, transactions, portfolio.splits(item.symbol))
            for item in items
            if (transactions := portfolio.transactions(item.symbol))
        ]
    if not groups:
        typer.echo("No transactions.")
        return
    console = Console()
    for item, transactions, splits in groups:
        table = Table(title=escape(f"{item.symbol} - {item.name}"), title_justify="left")
        table.add_column("Timestamp")
        for heading in ("Units", f"Unit price ({item.currency})", f"Fees ({item.currency})"):
            table.add_column(heading, justify="right")
        for t in transactions:
            table.add_row(
                f"{t.timestamp:%Y-%m-%d %H:%M}", f"{t.units:f}", f"{t.unit_price:f}", f"{t.fees:f}"
            )
        console.print(table)
        for split in splits:
            console.print(f"Split {split} on {split.date}")


@tx_app.command("add")
def tx_add(
    ctx: typer.Context,
    symbol: Symbol,
    units: Annotated[str, typer.Option(prompt=True, help="Positive = buy, negative = sell.")],
    price: Annotated[str, typer.Option(prompt="Unit price", help="Price per unit.")],
    fees: Annotated[str, typer.Option(prompt=True, help="Total fees.")] = "0",
    date: Annotated[
        str | None, typer.Option(help="YYYY-MM-DD [HH:MM], local time (asked for if missing).")
    ] = None,
) -> None:
    """Add a transaction. Values that aren't given as options are asked for.

    To revert a transaction, add it again with the same date and price, but negated units and
    fees.
    """
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        item = portfolio.item(symbol)
        if date is None:
            date = typer.prompt("Date", default=f"{datetime.now():%Y-%m-%d %H:%M}")
        transaction = Transaction(
            item.symbol,
            parse_timestamp(date),
            parse_decimal(units),
            parse_decimal(price),
            parse_decimal(fees),
        )
        portfolio.add_transaction(transaction)
    price = f"{transaction.unit_price:f} {item.currency}"
    typer.echo(f"Added: {transaction.units:f} x {item.symbol} at {price}.")


@tx_app.command("split")
def tx_split(
    ctx: typer.Context,
    symbol: Symbol,
    ratio: Annotated[str, typer.Argument(help="new:old, e.g. 4:1 if 1 unit became 4.")],
    date: Annotated[str, typer.Option(help="First day with the new units, YYYY-MM-DD.")],
) -> None:
    """Record a split. A split on the same day is replaced; 1:1 means nothing changed."""
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        split = Split(
            portfolio.item(symbol).symbol, parse_timestamp(date).date(), *parse_ratio(ratio)
        )
        portfolio.add_split(split)
    typer.echo(f"Recorded: split {split} of {split.symbol} on {split.date}.")


@tx_app.command("export")
def tx_export(ctx: typer.Context, file: Annotated[Path, typer.Argument()]) -> None:
    """Export all transactions to a CSV file."""
    with open_storage(ctx) as storage:
        if file.exists():
            raise MyTradesError(f"{file} already exists.")
        portfolio = Portfolio(storage)
        transactions = [t for i in portfolio.items() for t in portfolio.transactions(i.symbol)]
        write_csv(file, transactions)
    typer.echo(f"Exported {len(transactions)} transactions.")


@tx_app.command("import")
def tx_import(ctx: typer.Context, file: Annotated[Path, typer.Argument()]) -> None:
    """Import transactions from a CSV file, skipping those already recorded.

    The file needs the columns symbol, date, units, unit_price and fees. All symbols must be in
    your depot. If any line is invalid, nothing is imported.
    """
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        candidates = []
        errors = []
        for line, transaction in read_csv(file):
            try:
                portfolio.check_transaction(transaction)
            except MyTradesError as error:
                errors.append(f"line {line}: {error}")
            candidates.append(transaction)
        if errors:
            raise MyTradesError("Nothing was imported. Please fix:\n" + "\n".join(errors))
        existing = [t for i in portfolio.items() for t in portfolio.transactions(i.symbol)]
        added = new_transactions(candidates, existing)
        storage.add(transactions=added)
    skipped = len(candidates) - len(added)
    typer.echo(f"Imported {len(added)} transactions, skipped {skipped} already recorded.")


@dividend_app.command("list")
def dividend_list(
    ctx: typer.Context,
    symbol: Annotated[str | None, typer.Argument(help="Only show this symbol.")] = None,
) -> None:
    """List dividends, grouped by depot item."""
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        items = [portfolio.item(symbol)] if symbol else portfolio.items()
        groups = [
            (item, dividends) for item in items if (dividends := portfolio.dividends(item.symbol))
        ]
    if not groups:
        typer.echo("No dividends.")
        return
    console = Console()
    for item, dividends in groups:
        table = Table(
            title=escape(f"{item.symbol} - {item.name}"), title_justify="left", show_footer=True
        )
        table.add_column("Date", footer="Total")
        total = sum((d.amount for d in dividends), Decimal(0))
        table.add_column(f"Amount ({item.currency})", justify="right", footer=_amount(total))
        for d in dividends:
            table.add_row(d.date.isoformat(), _amount(d.amount))
        console.print(table)


@dividend_app.command("add")
def dividend_add(
    ctx: typer.Context,
    symbol: Symbol,
    amount: Annotated[str, typer.Option(prompt=True, help="Total for all units, before taxes.")],
    date: Annotated[
        str | None, typer.Option(help="Payment date, YYYY-MM-DD (asked for if missing).")
    ] = None,
) -> None:
    """Add a dividend payment, in the item's currency.

    To revert one, add it again with the same date and a negated amount.
    """
    with open_storage(ctx) as storage:
        portfolio = Portfolio(storage)
        item = portfolio.item(symbol)
        if date is None:
            date = typer.prompt("Payment date", default=f"{datetime.now():%Y-%m-%d}")
        dividend = Dividend(item.symbol, parse_timestamp(date).date(), parse_decimal(amount))
        portfolio.add_dividend(dividend)
    typer.echo(f"Added: {dividend.amount:f} {item.currency} from {item.symbol} on {dividend.date}.")


@app.command("import-dat")
def import_dat_command(
    ctx: typer.Context,
    directory: Annotated[Path, typer.Argument(help="Directory containing depot.dat.")],
) -> None:
    """Import the .dat files of the old version into an empty database."""
    with open_storage(ctx) as storage:
        result = import_dat(directory, storage)
    typer.echo(f"Imported {result.items} items and {result.transactions} transactions.")
    if result.restored:
        typer.echo(
            "Restored items that had been removed but still have transactions: "
            + ", ".join(result.restored)
        )
