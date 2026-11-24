import pandas as pd
import pytest
from datetime import datetime, timezone

from Data import yfinance_provider as provider_module


def make_history(rows=None, index=None):
    if rows is None:
        rows = [
            {"Open": 100.0, "High": 103.0, "Low": 98.0, "Close": 102.0, "Volume": 10},
            {"Open": 102.0, "High": 104.0, "Low": 101.0, "Close": 103.0, "Volume": 12},
        ]
    if index is None:
        index = pd.date_range("2026-01-01", periods=len(rows), freq="h")
    return pd.DataFrame(rows, index=index)


class FakeTicker:
    def __init__(self, history, fast_info=None):
        self._history = history
        self.fast_info = fast_info

    def history(self, **kwargs):
        return self._history.copy()


def install_history(monkeypatch, history):
    monkeypatch.setattr(
        provider_module.yf,
        "Ticker",
        lambda symbol: FakeTicker(history),
    )


def install_ticker(monkeypatch, ticker):
    monkeypatch.setattr(provider_module.yf, "Ticker", lambda symbol: ticker)


def test_historical_data_returns_valid_sorted_ohlcv(monkeypatch):
    install_history(monkeypatch, make_history())

    result = provider_module.YFinanceProvider().get_historical_data("EURUSD=X")

    assert list(result.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert len(result) == 2
    assert result.index.is_monotonic_increasing
    assert result.dtypes.astype(str).tolist() == ["float64"] * 5


def test_historical_data_accepts_exact_aware_utc_range_and_filters_exclusive_end(monkeypatch):
    requested = []
    index = pd.date_range(
        "2026-01-01T00:00:00Z", periods=4, freq="h"
    )
    ticker = FakeTicker(make_history(rows=[
        {"Open": 100, "High": 103, "Low": 98, "Close": 102, "Volume": 10},
        {"Open": 102, "High": 104, "Low": 101, "Close": 103, "Volume": 12},
        {"Open": 103, "High": 105, "Low": 102, "Close": 104, "Volume": 14},
        {"Open": 104, "High": 106, "Low": 103, "Close": 105, "Volume": 16},
    ], index=index))

    def history(**kwargs):
        requested.append(kwargs)
        return ticker._history.copy()

    ticker.history = history
    install_ticker(monkeypatch, ticker)
    start = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 1, 1, 3, tzinfo=timezone.utc)

    result = provider_module.YFinanceProvider().get_historical_data(
        "EURUSD", start_utc=start, end_utc=end
    )

    assert requested == [{
        "interval": "1h",
        "auto_adjust": False,
        "actions": False,
        "start": start,
        "end": end,
    }]
    assert result.index.tolist() == list(pd.date_range(
        "2026-01-01T01:00:00Z", periods=2, freq="h"
    ))


def test_historical_data_rejects_naive_index_for_explicit_date_range(monkeypatch):
    install_history(monkeypatch, make_history())

    result = provider_module.YFinanceProvider().get_historical_data(
        "EURUSD",
        start_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end_utc=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )

    assert result is None


@pytest.mark.parametrize(
    ("canonical_symbol", "yahoo_symbol"),
    [
        ("EURUSD", "EURUSD=X"),
        ("GBPUSD", "GBPUSD=X"),
        ("USDJPY", "JPY=X"),
        ("BTCUSD", "BTC-USD"),
    ],
)
def test_canonical_symbol_maps_to_yahoo_ticker_for_history(
    monkeypatch, canonical_symbol, yahoo_symbol
):
    requested = []
    monkeypatch.setattr(
        provider_module.yf,
        "Ticker",
        lambda ticker: requested.append(ticker) or FakeTicker(make_history()),
    )

    result = provider_module.YFinanceProvider().get_historical_data(canonical_symbol)

    assert result is not None
    assert requested == [yahoo_symbol]


@pytest.mark.parametrize(
    ("canonical_symbol", "yahoo_symbol"),
    [
        ("EURUSD", "EURUSD=X"),
        ("GBPUSD", "GBPUSD=X"),
        ("USDJPY", "JPY=X"),
        ("BTCUSD", "BTC-USD"),
    ],
)
def test_canonical_symbol_maps_to_yahoo_ticker_for_price(
    monkeypatch, canonical_symbol, yahoo_symbol
):
    requested = []
    monkeypatch.setattr(
        provider_module.yf,
        "Ticker",
        lambda ticker: requested.append(ticker) or FakeTicker(make_history()),
    )

    price = provider_module.YFinanceProvider().get_price(canonical_symbol)

    assert price == 103.0
    assert requested == [yahoo_symbol]


@pytest.mark.parametrize("method", ["get_price", "get_historical_data"])
def test_unverified_xauusd_mapping_fails_before_yahoo_call(monkeypatch, method):
    requested = []
    monkeypatch.setattr(
        provider_module.yf,
        "Ticker",
        lambda ticker: requested.append(ticker) or FakeTicker(make_history()),
    )

    result = getattr(provider_module.YFinanceProvider(), method)("XAUUSD")

    assert result is None
    assert requested == []


@pytest.mark.parametrize(
    "bad_row",
    [
        {"Open": 100, "High": 99, "Low": 98, "Close": 99, "Volume": 1},
        {"Open": 100, "High": 103, "Low": 101, "Close": 102, "Volume": 1},
        {"Open": 0, "High": 103, "Low": 98, "Close": 102, "Volume": 1},
        {"Open": 100, "High": float("inf"), "Low": 98, "Close": 102, "Volume": 1},
        {"Open": 100, "High": 103, "Low": 98, "Close": 102, "Volume": -1},
    ],
)
def test_historical_data_rejects_invalid_ohlcv(monkeypatch, bad_row):
    install_history(monkeypatch, make_history([bad_row]))

    assert provider_module.YFinanceProvider().get_historical_data("EURUSD=X") is None


@pytest.mark.parametrize(
    "index",
    [
        pd.DatetimeIndex(["2026-01-01", "2026-01-01"]),
        pd.DatetimeIndex(["2026-01-02", "2026-01-01"]),
        pd.DatetimeIndex(["2026-01-01", "NaT"]),
    ],
)
def test_historical_data_rejects_duplicate_or_invalid_timestamps(monkeypatch, index):
    install_history(monkeypatch, make_history(index=index))

    assert provider_module.YFinanceProvider().get_historical_data("EURUSD=X") is None


@pytest.mark.parametrize("price", [0, -1, float("nan"), float("inf")])
def test_get_price_rejects_invalid_historical_quote(monkeypatch, price):
    row = {"Open": 100, "High": 103, "Low": 98, "Close": price, "Volume": 1}
    install_ticker(monkeypatch, FakeTicker(make_history([row])))

    assert provider_module.YFinanceProvider().get_price("EURUSD=X") is None


@pytest.mark.parametrize("price", [0, -1, float("nan"), float("inf")])
def test_get_price_rejects_invalid_fast_info_quote(monkeypatch, price):
    install_ticker(
        monkeypatch,
        FakeTicker(pd.DataFrame(), fast_info={"lastPrice": price}),
    )

    assert provider_module.YFinanceProvider().get_price("EURUSD=X") is None
