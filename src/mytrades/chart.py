"""Charts as a single, self-contained HTML file."""

import json
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from importlib.resources import files
from typing import Any

from mytrades.report import Development, combine


def render(title: str, charts: list[dict[str, Any]]) -> str:
    # "<" is escaped so that no name can end the script element.
    data = json.dumps({"title": title, "charts": charts}).replace("<", "\\u003c")
    template = files("mytrades").joinpath("chart.html").read_text(encoding="utf-8")
    return template.replace("/*DATA*/null", data)


def item_charts(development: Development) -> list[dict[str, Any]]:
    d = development
    trades = []
    for t in d.transactions:
        # Trades on a day without a price are shown on the next one.
        index = next((i for i, day in enumerate(d.days) if day >= t.timestamp.date()), None)
        if index is not None and t.units:
            trades.append({"index": index, "units": f"{t.units:+f}"})
    price = _chart("Price", d.item.currency, d.days, [("Price", d.prices)])
    return [price | {"trades": trades}, _value_chart("Value", d.item.currency, [d])]


def depot_charts(developments: list[Development]) -> list[dict[str, Any]]:
    """Return one chart per currency, as amounts in different ones can't be added up."""
    currencies = sorted({d.item.currency for d in developments})
    return [
        _value_chart("Depot value", c, [d for d in developments if d.item.currency == c])
        for c in currencies
    ]


def _value_chart(title: str, currency: str, developments: list[Development]) -> dict[str, Any]:
    days, values, costs = combine(developments)
    return _chart(title, currency, days, [("Market value", values), ("Cost", costs)])


def _chart(
    title: str, currency: str, days: list[date], series: Iterable[tuple[str, list[Decimal]]]
) -> dict[str, Any]:
    return {
        "title": f"{title} ({currency})",
        "days": [day.isoformat() for day in days],
        "series": [
            {"name": name, "values": [round(float(v), 4) for v in values]}
            for name, values in series
        ],
        "trades": [],
    }
