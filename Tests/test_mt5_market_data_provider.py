from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from Config.settings import (
    MT5_DEMO_SERVER,
    MT5_SERVER_TIMEZONE,
    SUPPORTED_MT5_SYMBOLS,
)
from Data import mt5_provider
from Data.market_provider import MarketProvider
from Data.candle_manager import CandleManager


def _server_epoch(utc_time):
    server_wall_time = utc_time.astimezone(
        ZoneInfo(MT5_SERVER_TIMEZONE)
    ).replace(tzinfo=None)
    return int(server_wall_time.replace(tzinfo=timezone.utc).timestamp())


def _fake_mt5(server=MT5_DEMO_SERVER, demo=True):
    demo_mode = 4
    return SimpleNamespace(
        ACCOUNT_TRADE_MODE_DEMO=demo_mode,
        TIMEFRAME_M1=1,
        TIMEFRAME_M5=5,
        TIMEFRAME_M15=15,
        TIMEFRAME_M30=30,
        TIMEFRAME_H1=60,
        TIMEFRAME_H4=16388,
        TIMEFRAME_D1=1440,
        initialize=lambda **kwargs: True,
        terminal_info=lambda: SimpleNamespace(connected=True),
        account_info=lambda: SimpleNamespace(
            server=server,
            trade_mode=demo_mode if demo else 0,
        ),
        symbol_info_tick=lambda symbol: SimpleNamespace(
            time=_server_epoch(datetime.now(timezone.utc)),
            bid=100.0,
            ask=100.1,
        ),
        shutdown=lambda: True,
    )


def test_mt5_data_provider_verifies_demo_server_before_use(monkeypatch):
    fake = _fake_mt5()
    initialize_calls = []
    fake.initialize = lambda **kwargs: initialize_calls.append(kwargs) or True
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()

    assert provider.connect() is True
    assert provider.initialized is True
    assert initialize_calls == [
        {"timeout": mt5_provider.MT5_INITIALIZE_TIMEOUT_MS}
    ]


def test_mt5_data_provider_fails_closed_when_initialize_times_out(monkeypatch):
    fake = _fake_mt5()
    fake.initialize = lambda **kwargs: False
    fake.last_error = lambda: (10005, "IPC timeout")
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()

    assert provider.connect() is False
    assert provider.initialized is False


def test_mt5_data_provider_fails_closed_when_initialize_raises(monkeypatch):
    fake = _fake_mt5()

    def raise_timeout(**kwargs):
        raise TimeoutError("terminal unavailable")

    fake.initialize = raise_timeout
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()

    assert provider.connect() is False
    assert provider.initialized is False


def test_mt5_data_provider_rejects_non_demo_server(monkeypatch):
    shutdowns = []
    fake = _fake_mt5(server="Unknown-Demo")
    fake.shutdown = lambda: shutdowns.append(True) or True
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()

    assert provider.connect() is False
    assert provider.initialized is False
    assert shutdowns == [True]


def test_mt5_data_provider_rejects_noncanonical_symbol_before_connect(monkeypatch):
    monkeypatch.setattr(mt5_provider, "mt5", _fake_mt5())
    provider = mt5_provider.MT5Provider()
    calls = []
    provider.connect = lambda: calls.append("connect") or True

    assert provider._map_symbol(list(SUPPORTED_MT5_SYMBOLS)[0]) == list(
        SUPPORTED_MT5_SYMBOLS
    )[0]
    assert provider.get_price("BTC-USD") is None
    assert provider.get_historical_data("EURUSD=X") is None
    assert calls == []


def test_mt5_data_provider_accepts_recent_valid_history(monkeypatch):
    now = datetime.now(timezone.utc)
    rates = [
        {
            "time": int((now - timedelta(hours=4)).timestamp()),
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 101.0,
            "tick_volume": 10,
        },
        {
            "time": int(now.timestamp()),
            "open": 101.0,
            "high": 103.0,
            "low": 100.0,
            "close": 102.0,
            "tick_volume": 12,
        },
    ]
    fake = _fake_mt5()
    fake.copy_rates_from_pos = lambda *args: rates
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    data = provider.get_historical_data("EURUSD", period="3mo", interval="4h")

    assert data is not None
    assert len(data) == 2


def test_mt5_data_provider_uses_utc_for_bars_independent_of_shifted_tick(monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rates = [
        {
            "time": int((now - timedelta(hours=4)).timestamp()),
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 101.0,
            "tick_volume": 10,
        },
        {
            "time": int(now.timestamp()),
            "open": 101.0,
            "high": 103.0,
            "low": 100.0,
            "close": 102.0,
            "tick_volume": 12,
        },
    ]
    fake = _fake_mt5()
    fake.symbol_info_tick = lambda symbol: SimpleNamespace(
        time=_server_epoch(datetime.now(timezone.utc)),
        bid=100.0,
        ask=100.1,
    )
    fake.copy_rates_from_pos = lambda *args: rates
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    data = provider.get_historical_data("EURUSD", period="3mo", interval="4h")

    assert data is not None
    assert data.index[-1] == now


def test_mt5_data_provider_preserves_valid_historical_spread_points(monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rates = [{
        "time": int(now.timestamp()),
        "open": 1.10,
        "high": 1.11,
        "low": 1.09,
        "close": 1.105,
        "tick_volume": 100,
        "spread": 12,
    }]
    fake = _fake_mt5()
    fake.symbol_info_tick = lambda symbol: (_ for _ in ()).throw(
        AssertionError("historical UTC bars must not depend on a current tick")
    )
    fake.copy_rates_from_pos = lambda *args: rates
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    data = provider.get_historical_data("EURUSD", period="3mo", interval="4h")

    assert data is not None
    assert data["SpreadPoints"].tolist() == [12.0]


def test_mt5_data_provider_attaches_current_instrument_metadata_as_snapshot(monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rates = [{
        "time": int(now.timestamp()),
        "open": 1.10,
        "high": 1.11,
        "low": 1.09,
        "close": 1.105,
        "tick_volume": 100,
        "spread": 12,
    }]
    fake = _fake_mt5()
    fake.copy_rates_from_pos = lambda *args: rates
    fake.symbol_info = lambda symbol: SimpleNamespace(
        chart_mode=0,
        point=0.00001,
        trade_contract_size=100000,
        currency_base="EUR",
        currency_profit="USD",
        trade_tick_size=0.00001,
        trade_tick_value=1.0,
    )
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    data = provider.get_historical_data("EURUSD", interval="4h")

    assert data is not None
    metadata = data.attrs["mt5_instrument_metadata"]
    assert metadata["symbol"] == "EURUSD"
    assert metadata["chart_mode"] == 0
    assert metadata["point_size"] == 0.00001
    assert metadata["contract_size"] == 100000
    assert metadata["currency_base"] == "EUR"
    assert metadata["currency_profit"] == "USD"
    assert metadata["tick_size"] == 0.00001
    assert metadata["tick_value"] == 1.0
    assert metadata["historical_terms_verified"] is False
    assert datetime.fromisoformat(metadata["captured_at_utc"]).tzinfo is not None


def test_mt5_data_provider_keeps_history_when_instrument_metadata_unavailable(monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rates = [{
        "time": int(now.timestamp()),
        "open": 1.10,
        "high": 1.11,
        "low": 1.09,
        "close": 1.105,
        "tick_volume": 100,
        "spread": 12,
    }]
    fake = _fake_mt5()
    fake.copy_rates_from_pos = lambda *args: rates
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    data = provider.get_historical_data("EURUSD", interval="4h")

    assert data is not None
    assert "mt5_instrument_metadata" not in data.attrs
    assert data["SpreadPoints"].tolist() == [12.0]


def test_mt5_data_provider_rejects_invalid_historical_spread_points(monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rates = [{
        "time": int(now.timestamp()),
        "open": 1.10,
        "high": 1.11,
        "low": 1.09,
        "close": 1.105,
        "tick_volume": 100,
        "spread": float("inf"),
    }]
    fake = _fake_mt5()
    fake.symbol_info_tick = lambda symbol: (_ for _ in ()).throw(
        AssertionError("range history must not require a current tick")
    )
    fake.copy_rates_from_pos = lambda *args: rates
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    assert provider.get_historical_data(
        "EURUSD", period="3mo", interval="4h"
    ) is None


def test_mt5_data_provider_loads_stale_bars_for_explicit_utc_range(monkeypatch):
    start = datetime(2025, 1, 2, tzinfo=timezone.utc)
    end = datetime(2025, 1, 3, tzinfo=timezone.utc)
    bar_time = datetime(2025, 1, 2, 12, tzinfo=timezone.utc)
    rates = [
        {
            "time": int(bar_time.timestamp()),
            "open": 1.10,
            "high": 1.11,
            "low": 1.09,
            "close": 1.105,
            "tick_volume": 100,
            "spread": 12,
        },
        {
            "time": int(end.timestamp()),
            "open": 1.105,
            "high": 1.12,
            "low": 1.10,
            "close": 1.115,
            "tick_volume": 101,
            "spread": 13,
        },
    ]
    fake = _fake_mt5()
    fake.symbol_info_tick = lambda symbol: (_ for _ in ()).throw(
        AssertionError("UTC range history must not require a current tick")
    )
    calls = []

    def copy_rates_range(symbol, timeframe, actual_start, actual_end):
        calls.append((symbol, timeframe, actual_start, actual_end))
        return rates

    fake.copy_rates_range = copy_rates_range
    fake.copy_rates_from_pos = lambda *args: (_ for _ in ()).throw(
        AssertionError("lookback API must not be used for a date range")
    )
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    data = provider.get_historical_data(
        "EURUSD", interval="4h", start_utc=start, end_utc=end
    )

    assert data is not None
    assert data.index[0] == bar_time
    assert data["SpreadPoints"].tolist() == [12.0]
    assert calls == [("EURUSD", fake.TIMEFRAME_H4, start, end)]


def test_mt5_data_provider_rejects_invalid_utc_ranges():
    provider = mt5_provider.MT5Provider()
    aware = datetime(2025, 1, 2, tzinfo=timezone.utc)

    try:
        provider.get_historical_data("EURUSD", start_utc=aware)
    except ValueError as error:
        assert "supplied together" in str(error)
    else:
        raise AssertionError("one-sided range must be rejected")

    try:
        provider.get_historical_data(
            "EURUSD",
            start_utc=datetime(2025, 1, 2),
            end_utc=aware,
        )
    except ValueError as error:
        assert "timezone-aware" in str(error)
    else:
        raise AssertionError("naive range must be rejected")


def test_mt5_data_provider_price_requires_fresh_tick_and_valid_quote(monkeypatch):
    fake = _fake_mt5()
    provider = mt5_provider.MT5Provider()
    provider.initialized = True
    monkeypatch.setattr(mt5_provider, "mt5", fake)

    assert provider.get_price("EURUSD") == 100.05

    fake.symbol_info_tick = lambda symbol: SimpleNamespace(
        time=_server_epoch(datetime.now(timezone.utc) - timedelta(minutes=10)),
        bid=100.0,
        ask=100.1,
    )
    assert provider.get_price("EURUSD") is None

    fake.symbol_info_tick = lambda symbol: SimpleNamespace(
        time=_server_epoch(datetime.now(timezone.utc)),
        bid=101.0,
        ask=100.0,
    )
    assert provider.get_price("EURUSD") is None


def test_mt5_data_provider_rejects_stale_history(monkeypatch):
    stale_time = datetime.now(timezone.utc) - timedelta(days=3)
    rates = [
        {
            "time": int((stale_time - timedelta(hours=4)).timestamp()),
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 101.0,
            "tick_volume": 10,
        },
        {
            "time": int(stale_time.timestamp()),
            "open": 101.0,
            "high": 103.0,
            "low": 100.0,
            "close": 102.0,
            "tick_volume": 12,
        },
    ]
    fake = _fake_mt5()
    fake.copy_rates_from_pos = lambda *args: rates
    monkeypatch.setattr(mt5_provider, "mt5", fake)
    provider = mt5_provider.MT5Provider()
    provider.initialized = True

    assert provider.get_historical_data(
        "EURUSD", period="3mo", interval="4h"
    ) is None


def test_mt5_server_epoch_conversion_tracks_winter_and_summer_offsets():
    winter_server = datetime(2026, 11, 5, 21, tzinfo=timezone.utc).timestamp()
    summer_server = datetime(2026, 8, 5, 21, tzinfo=timezone.utc).timestamp()

    assert mt5_provider.MT5Provider._server_epoch_to_utc(winter_server) == datetime(
        2026, 11, 5, 19, tzinfo=timezone.utc
    )
    assert mt5_provider.MT5Provider._server_epoch_to_utc(summer_server) == datetime(
        2026, 8, 5, 18, tzinfo=timezone.utc
    )


def test_market_provider_forwards_explicit_utc_range_to_mt5():
    start = datetime(2025, 1, 2, tzinfo=timezone.utc)
    end = datetime(2025, 1, 3, tzinfo=timezone.utc)
    calls = []
    market_provider = MarketProvider.__new__(MarketProvider)
    market_provider.use_mt5 = True
    market_provider.provider = SimpleNamespace(
        get_historical_data=lambda symbol, **kwargs: calls.append(
            (symbol, kwargs)
        ) or "bars"
    )

    result = market_provider.get_historical_data(
        "EURUSD", interval="4h", start_utc=start, end_utc=end
    )

    assert result == "bars"
    assert calls == [(
        "EURUSD",
        {
            "period": "5d",
            "interval": "4h",
            "start_utc": start,
            "end_utc": end,
        },
    )]


def test_candle_manager_forwards_range_and_selected_provider():
    start = datetime(2025, 1, 2, tzinfo=timezone.utc)
    end = datetime(2025, 1, 3, tzinfo=timezone.utc)
    calls = []
    manager = CandleManager.__new__(CandleManager)
    manager.provider = SimpleNamespace(
        get_historical_data=lambda *args, **kwargs: calls.append(
            (args, kwargs)
        ) or "bars"
    )
    selected_provider = SimpleNamespace(
        get_historical_data=lambda *args, **kwargs: calls.append(
            (args, kwargs)
        ) or pd.DataFrame({"Close": [1.0]})
    )

    result = manager.get_backtest_data(
        "EURUSD",
        period="5d",
        interval="4h",
        provider=selected_provider,
        start_utc=start,
        end_utc=end,
    )

    assert result is not None
    assert result["Close"].tolist() == [1.0]
    assert calls == [(
        ("EURUSD",),
        {
            "period": "5d",
            "interval": "4h",
            "start_utc": start,
            "end_utc": end,
        },
    )]
