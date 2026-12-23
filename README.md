# mytrades

MyTrades is a small command line application to manage a personal stock depot. You can add, list
and remove depot items, identified by their [Yahoo Finance](https://de.finance.yahoo.com) symbol,
record your transactions and dividends, and see your gains and charts of the development.

## Installation

You need [uv](https://docs.astral.sh/uv/); it works on Linux, macOS and Windows.

```
git clone https://github.com/it-stud-io/mytrades.git
cd mytrades
uv tool install .
```

To update, run this in the same directory:

```
git pull
uv tool install --reinstall .
```

A new version may upgrade your database the first time you use it. Older versions can't open it
afterwards, so copy `mytrades.db` first (see [Your data](#your-data)).

## Usage

```
mytrades depot add SAP.DE       # looks up name and currency on Yahoo Finance
mytrades depot list
mytrades depot remove SAP.DE

mytrades tx add SAP.DE          # asks for units, price, fees and date
mytrades tx add SAP.DE --units -5 --price 191,50 --fees 0 --date "2026-01-15 09:30"
mytrades tx list [SYMBOL]
mytrades tx split AAPL 4:1 --date 2020-08-31
mytrades tx export FILE.csv
mytrades tx import FILE.csv

mytrades dividend add SAP.DE --amount 35,25 --date 2026-05-08
mytrades dividend list [SYMBOL]

mytrades holdings               # units, cost, market value, gains and dividends
mytrades chart [SYMBOL]         # HTML chart of the whole depot or one item
```

- **Units** are positive for a buy and negative for a sell.
- **Numbers** can use a decimal point or a decimal comma. A single separator is always the decimal
  separator: `1.234` means 1.234, not 1234.
- **Currency:** each item has one currency, used for all its transactions. The default is the
  currency Yahoo quotes the item in; use `--currency EUR` if your broker books in another one.
- **Transactions can't be deleted.** To revert one, add it again with the same date and
  price, but negated units and fees.
- **Items can only be removed** if they have no transactions, or if you hold no more units and the
  last transaction or dividend is more than 3 years old. Everything recorded for them is then
  deleted too.
- **Offline:** `depot add` doesn't go online if you give both `--name` and `--currency`; `holdings`
  and `chart` don't with `--offline`. Prices are cached and refreshed at most once an hour.
- **Charts** are saved as `chart.html` next to the database, or in the file given with `--output`.
  The file contains the values of your depot, so be careful when sharing it. Dividends are not
  included in charts.

### How gains are calculated

- Sales use up the **oldest units first (FIFO)**. Fees raise the cost of a buy and lower the
  proceeds of a sale. Taxes are not taken into account.
- **Dividends** are shown separately and are not part of the realized gain. Enter the total amount
  before taxes, in the item's currency. To revert one, add it again with the same
  date and a negated amount.
- Prices are **converted** to the item's currency with the daily exchange rate. Totals are shown
  per currency.
- **Splits** must be recorded with `tx split`; you get a warning if Yahoo reports one that you
  haven't recorded. Yahoo also reports some spin-offs as splits. If your units didn't change, or
  you already booked the new units as a transaction, record the split as `1:1`.

### CSV files

The columns are `symbol`, `date`, `units`, `unit_price` and `fees`, separated by commas or
semicolons. Transactions that are already recorded are skipped, so a file can be imported again.
The symbols must be in your depot. Splits and dividends are not part of the file.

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
(rules), `positions` (FIFO calculation), `quotes` (Yahoo Finance), `market` (price cache and
currency conversion), `report` (holdings and development), `chart`, `csvfile`, `legacy` (import of
old files) and `cli`.
