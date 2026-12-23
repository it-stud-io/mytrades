from typing import Any

import pytest
import yfinance

from mytrades.errors import MyTradesError
from mytrades.models import DepotItem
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
