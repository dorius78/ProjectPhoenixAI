import os
import sys

from types import SimpleNamespace

ROOT = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        ".."
    )
)

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Core.market_scanner import MarketScanner
from Config.settings import SUPPORTED_MT5_SYMBOLS


def test_market_scanner_watchlist():

    scanner = MarketScanner()

    scanner.load_default()

    assert scanner.get_symbols() == list(SUPPORTED_MT5_SYMBOLS)


def test_market_scanner_sort():

    scanner = MarketScanner()

    scanner.add_result("BTC-USD", "BUY", 40, 70)
    scanner.add_result("EURUSD=X", "SELL", 80, 75)
    scanner.add_result("ETH-USD", "HOLD", 20, 60)

    scanner.sort()

    assert scanner.results[0]["symbol"] == "EURUSD=X"
    assert scanner.results[1]["symbol"] == "BTC-USD"
    assert scanner.results[2]["symbol"] == "ETH-USD"


def test_market_scanner_best_opportunity():

    scanner = MarketScanner()

    scanner.add_result("BTC-USD", "BUY", 40, 70)
    scanner.add_result("EURUSD=X", "SELL", 80, 75)
    scanner.add_result("ETH-USD", "HOLD", 100, 90)

    scanner._is_mt5_market_active = lambda symbol: True

    best = scanner.get_best_opportunity()

    assert best is not None
    assert best["symbol"] == "EURUSD=X"
    assert best["decision"] == "SELL"
    assert best["score"] == 80


def test_market_scanner_reset():

    scanner = MarketScanner()

    scanner.add_result("BTC-USD", "BUY", 50, 70)

    assert len(scanner.results) == 1

    scanner.reset()

    assert scanner.results == []


def test_market_scanner_does_not_initialize_disconnected_mt5(monkeypatch):
    from Core import market_scanner

    calls = []
    fake_mt5 = SimpleNamespace(
        terminal_info=lambda: SimpleNamespace(connected=False),
        initialize=lambda: calls.append("initialize") or True,
    )
    monkeypatch.setattr(market_scanner, "mt5", fake_mt5)

    assert MarketScanner()._is_mt5_market_active("EURUSD") is False
    assert calls == []


def test_market_scanner_rejects_noncanonical_symbol_before_mt5_calls(monkeypatch):
    from Core import market_scanner

    calls = []
    fake_mt5 = SimpleNamespace(
        terminal_info=lambda: calls.append("terminal_info"),
    )
    monkeypatch.setattr(market_scanner, "mt5", fake_mt5)

    assert MarketScanner()._is_mt5_market_active("EURUSD=X") is False
    assert calls == []


def test_market_scanner_checks_active_canonical_market_read_only(monkeypatch):
    from Core import market_scanner

    calls = []
    fake_mt5 = SimpleNamespace(
        SYMBOL_TRADE_MODE_DISABLED=0,
        terminal_info=lambda: SimpleNamespace(connected=True),
        symbol_info=lambda symbol: SimpleNamespace(trade_mode=1),
        symbol_info_tick=lambda symbol: SimpleNamespace(bid=1.1, ask=1.2),
        initialize=lambda: calls.append("initialize") or True,
    )
    monkeypatch.setattr(market_scanner, "mt5", fake_mt5)

    assert MarketScanner()._is_mt5_market_active("EURUSD") is True
    assert calls == []


if __name__ == "__main__":

    test_market_scanner_watchlist()
    test_market_scanner_sort()
    test_market_scanner_best_opportunity()
    test_market_scanner_reset()

    print("TEST MARKET SCANNER: OK")
