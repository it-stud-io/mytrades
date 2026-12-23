"""Command line interface."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from mytrades.errors import MyTradesError
from mytrades.legacy import import_dat
from mytrades.models import (
    DepotItem,
    Transaction,
    normalize_currency,
    normalize_symbol,
    parse_decimal,
    parse_timestamp,
)
from mytrades.portfolio import Portfolio
from mytrades.quotes import QuoteProvider, YahooQuotes
from mytrades.storage import Storage

app = typer.Typer(no_args_is_help=True, help="Manage your personal stock depot.")
depot_app = typer.Typer(no_args_is_help=True, help="List, add and remove depot items.")
tx_app = typer.Typer(no_args_is_help=True, help="List and add transactions.")
app.add_typer(depot_app, name="depot")
app.add_typer(tx_app, name="tx")

Symbol = Annotated[str, typer.Argument(help="Yahoo Finance symbol, e.g. SAP.DE")]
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
        if not yes:
            extra = f" and delete its {count} transactions" if count else ""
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
        groups = [(item, portfolio.transactions(item.symbol)) for item in items]
    groups = [(item, transactions) for item, transactions in groups if transactions]
    if not groups:
        typer.echo("No transactions.")
        return
    console = Console()
    for item, transactions in groups:
        table = Table(title=escape(f"{item.symbol} - {item.name}"), title_justify="left")
        table.add_column("Timestamp")
        for heading in ("Units", f"Unit price ({item.currency})", f"Fees ({item.currency})"):
            table.add_column(heading, justify="right")
        for t in transactions:
            table.add_row(
                f"{t.timestamp:%Y-%m-%d %H:%M}", f"{t.units:f}", f"{t.unit_price:f}", f"{t.fees:f}"
            )
        console.print(table)


@tx_app.command("add")
def tx_add(
    ctx: typer.Context,
    symbol: Symbol,
    units: Annotated[str, typer.Option(prompt=True, help="Positive = buy, negative = sell.")],
    price: Annotated[str, typer.Option(prompt="Unit price", help="Price per unit.")],
    fees: Annotated[str, typer.Option(prompt=True, help="Total fees.")] = "0",
    date: Annotated[str | None, typer.Option(help="YYYY-MM-DD [HH:MM], local time.")] = None,
) -> None:
    """Add a transaction. Values that aren't given as options are asked for.

    To revert a transaction, add it again with negated units and fees.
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
