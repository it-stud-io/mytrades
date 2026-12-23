from datetime import date
from decimal import Decimal
from typing import Any

import pandas as pd
import pytest
import yfinance

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem, Split
from mytrades.quotes import YahooQuotes


def fake_yahoo(monkeypatch: pytest.MonkeyPatch, result: dict[str, Any] | Exception) -> None:
    class Ticker:
        def __init__(self, symbol: str) -> None:
            pass

        @property
        def info(self) -> dict[str, Any]:
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(yfinance, "Ticker", Ticker)


def test_found(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_yahoo(monkeypatch, {"shortName": "SAP SE        I", "currency": "EUR"})
    assert YahooQuotes().lookup("SAP.DE") == DepotItem("SAP.DE", "SAP SE I", "EUR")


@pytest.mark.parametrize("result", [{"trailingPegRatio": None}, ValueError("Invalid ISIN")])
def test_unknown(monkeypatch: pytest.MonkeyPatch, result: dict[str, Any] | Exception) -> None:
    fake_yahoo(monkeypatch, result)
    assert YahooQuotes().lookup("NOPE") is None


def test_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_yahoo(monkeypatch, ConnectionError("offline"))
    with pytest.raises(MyTradesError, match="offline"):
        YahooQuotes().lookup("SAP.DE")


def test_history_is_returned_as_traded(monkeypatch: pytest.MonkeyPatch) -> None:
    class Ticker:
        history_metadata = {"currency": "USD"}

        def __init__(self, symbol: str) -> None:
            pass

        def history(self, **kwargs: Any) -> pd.DataFrame:
            days = pd.to_datetime(["2020-08-28", "2020-08-31", "2020-09-01"])
            columns = {"Close": [124.8075, 129.04, float("nan")], "Stock Splits": [0.0, 4.0, 0.0]}
            return pd.DataFrame(columns, index=days.tz_localize("America/New_York"))

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    history = YahooQuotes().history("AAPL", date(2020, 8, 28))
    assert history is not None
    assert history.closes == {
        date(2020, 8, 28): Decimal("499.23"),
        date(2020, 8, 31): Decimal("129.04"),
    }
    assert history.splits == [Split("AAPL", date(2020, 8, 31), 4, 1)]
