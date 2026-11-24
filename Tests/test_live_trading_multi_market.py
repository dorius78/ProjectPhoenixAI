from types import SimpleNamespace

from Core.live_trading_engine import LiveTradingEngine


def _engine(symbol_selector):
    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.symbol_selector = symbol_selector
    engine._last_entry_candle = object()
    engine._last_entry_candles = {"EURUSD": "existing candle"}
    return engine


def test_next_symbol_accepts_only_canonical_allowlisted_symbol():
    engine = _engine(lambda: " usdjpy ")

    assert engine._select_next_symbol() == "USDJPY"


def test_next_symbol_rejects_unmapped_and_non_string_candidates():
    assert _engine(lambda: "BTC-USD")._select_next_symbol() is None
    assert _engine(lambda: 42)._select_next_symbol() is None
    assert _engine(lambda: None)._select_next_symbol() is None


def test_selector_exception_fails_closed():
    def fail_selection():
        raise RuntimeError("scanner failed")

    assert _engine(fail_selection)._select_next_symbol() is None


def test_market_rotates_only_after_confirmed_close():
    engine = _engine(lambda: "GBPUSD")
    markers = dict(engine._last_entry_candles)

    assert engine._rotate_market_after_close("EURUSD", False) == "EURUSD"
    assert engine._last_entry_candles == markers

    assert engine._rotate_market_after_close("EURUSD", True) == "GBPUSD"
    assert engine._last_entry_candles == markers


def test_closed_candle_marker_is_independent_per_symbol():
    import pandas as pd

    engine = _engine(lambda: "USDJPY")
    candles = pd.DataFrame(
        {"Close": [1.0, 1.1]},
        index=pd.date_range("2026-01-01", periods=2, freq="4h"),
    )

    assert engine._is_new_closed_candle(candles, "EURUSD") is True
    assert engine._is_new_closed_candle(candles, "USDJPY") is True
    assert engine._is_new_closed_candle(candles, "EURUSD") is False


def test_unexpected_multiple_mt5_positions_suspend_single_position_engine():
    positions = [
        SimpleNamespace(ticket=1, symbol="EURUSD"),
        SimpleNamespace(ticket=2, symbol="GBPUSD"),
    ]

    class PositionController:
        def has_position(self):
            return False

    class Bridge:
        def get_phoenix_positions(self):
            return positions

    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.position_controller = PositionController()
    engine.execution = SimpleNamespace(mt5=Bridge())
    engine.database = None

    assert engine._sync_mt5_position() is None
