# mytrades

MyTrades is a small command line application to manage a personal stock depot. You can add, list
and remove depot items, identified by their [Yahoo Finance](https://de.finance.yahoo.com) symbol,
and record the transactions you make with them.

## Installation

You need [uv](https://docs.astral.sh/uv/); it works on Linux, macOS and Windows.

```
git clone https://github.com/it-stud-io/mytrades.git
cd mytrades
uv tool install .
```

## Usage

```
mytrades depot add SAP.DE       # looks up name and currency on Yahoo Finance
mytrades depot list
mytrades depot remove SAP.DE

mytrades tx add SAP.DE          # asks for units, price, fees and date
mytrades tx add SAP.DE --units -5 --price 191,50 --fees 0 --date "2026-01-15 09:30"
mytrades tx list [SYMBOL]
```

- **Units** are positive for a buy and negative for a sell.
- **Numbers** can use a decimal point or a decimal comma. A single separator is always the decimal
  separator: `1.234` means 1.234, not 1234.
- **Currency:** each item has one currency, used for all its transactions. The default is the
  currency Yahoo quotes the item in; use `--currency EUR` if your broker books in another one.
- **Transactions can't be deleted.** To revert one, add it again with negated units and fees.
- **Items can only be removed** if they have no transactions, or if you hold no more units and the
  last transaction is more than 3 years old. Their transactions are then deleted too.
- **Offline:** only `depot add` goes online, and not if you give both `--name` and `--currency`.

## Your data

Everything is stored in one SQLite file, `mytrades.db`, in your user's application directory
(`~/.config/mytrades` on Linux, `~/Library/Application Support/mytrades` on macOS,
`%APPDATA%\mytrades` on Windows). To use another file, pass `--db FILE` before the command or set
`MYTRADES_DB`.

### Coming from the old version

Import your old `data` directory once, before adding anything else:

```
mytrades import-dat path/to/old/data
```

The `.dat` files are not changed. All items are imported with the currency EUR, because the old
version asked for all amounts in EUR.

## Development

```
uv sync
uv run pytest
uv run ruff check
uv run ruff format
uv run mypy
```

The code is in `src/mytrades`: `models` (types and input parsing), `storage` (SQLite), `portfolio`
(rules), `quotes` (Yahoo Finance), `legacy` (import of old files) and `cli`.
