from types import SimpleNamespace

import pandas as pd

from Core.core_system import CoreSystem
from Core import core_system as core_system_module
from Core.backtest_engine import BacktestEngine
from Core.portfolio_manager import PortfolioManager
from Core.position_controller import PositionController
from Database.database_manager import DatabaseManager
from Execution.execution_engine import ExecutionEngine
from datetime import datetime, timezone


def test_core_backtest_closes_and_persists_trade_with_regime():
    # Dataset sintetico: la candela 101 raggiunge il Take Profit.
    data = pd.DataFrame(
        {
            "Open": [100.0] * 102,
            "High": [101.0] * 102,
            "Low": [99.0] * 102,
            "Close": [100.0] * 102,
            "Volume": [1000] * 102,
        },
        index=pd.date_range("2026-01-01", periods=102, freq="h"),
    )

    data.iloc[101, data.columns.get_loc("High")] = 111.0
    data.iloc[101, data.columns.get_loc("Low")] = 104.0
    data.iloc[101, data.columns.get_loc("Close")] = 105.0

    trade = {
        "symbol": "BTC-USD",
        "signal": "BUY",
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 90.0,
        "take_profit": 110.0,
        "risk_reward": 1.0,
        "size": 1.0,
        "atr": 1.0,
    }

    class ControlledAnalysis:
        def __init__(self):
            self.calls = 0

        def analyze(self, window, price, symbol, account_balance):
            self.calls += 1

            if self.calls == 1:
                return {
                    "signal": {"valid": True, "signal": "BUY"},
                    "trade": dict(trade),
                    "regime": {
                        "regime": "TRENDING",
                        "confidence": 0.8,
                    },
                    "analysis": {},
                    "indicators": {},
                    "risk": {},
                    "decision": {},
                    "supervision": {},
                }

            return {
                "signal": {"valid": False, "signal": "HOLD"},
                "trade": None,
                "regime": {"regime": "TRENDING"},
            }

    # Costruisce il sistema senza inizializzare i database reali.
    core = CoreSystem.__new__(CoreSystem)
    database = DatabaseManager(":memory:")

    core.candles = SimpleNamespace(
        get_backtest_data=lambda symbol, period, interval: data
    )
    core.analysis = ControlledAnalysis()
    core.position_controller = PositionController()
    core.portfolio = PortfolioManager()
    core.backtest = BacktestEngine()
    core.execution = ExecutionEngine()
    core.backtest_database = database
    core.print_backtest = lambda: core.backtest.run()

    try:
        stats = core.run_backtest(
            symbol="BTC-USD",
            period="test",
            interval="1h",
        )

        # Una sola operazione deve essere stata chiusa e registrata.
        assert database.count() == 1
        assert core.backtest.closed_trades == 1
        assert len(core.backtest.history) == 1

        saved_trade = core.backtest.history[0]
        assert saved_trade["status"] == "CLOSED"
        assert saved_trade["reason"] == "TAKE PROFIT"
        assert saved_trade["pnl"] > 0
        assert saved_trade["regime"]["regime"] == "TRENDING"

        # Controlla anche il regime realmente persistito in SQLite.
        cursor = database.connection.cursor()
        columns = [
            item[1]
            for item in cursor.execute("PRAGMA table_info(trades)").fetchall()
        ]
        assert "regime" in columns

        row = cursor.execute(
            "SELECT pnl, status, reason, regime FROM trades"
        ).fetchone()

        assert row is not None
        assert row[0] > 0
        assert row[1] == "CLOSED"
        assert row[2] == "TAKE PROFIT"
        assert row[3] == "TRENDING"

        assert stats is not None
        assert stats["economic_validation"]["status"] == "NOT_VALIDATED"
        assert stats["economic_validation"]["cost_ledger"][0]["net_pnl"] is None
        assert stats["net_pnl"] is None
        assert core.position_controller.has_position() is False

    finally:
        database.connection.close()


def test_core_mt5_date_range_backtest_disconnects_provider(monkeypatch):
    captured = {}

    class FakeProvider:
        def disconnect(self):
            captured["disconnected"] = True

    provider = FakeProvider()
    monkeypatch.setattr(
        core_system_module,
        "MarketProvider",
        lambda use_mt5: captured.setdefault("use_mt5", use_mt5) and provider,
    )

    def load_data(symbol, **kwargs):
        captured["symbol"] = symbol
        captured["kwargs"] = kwargs
        return None

    core = CoreSystem.__new__(CoreSystem)
    core.candles = SimpleNamespace(get_backtest_data=load_data)
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    end = datetime(2025, 2, 1, tzinfo=timezone.utc)

    result = core.run_backtest(
        symbol="EURUSD",
        start_utc=start,
        end_utc=end,
        use_mt5=True,
    )

    assert result is None
    assert captured["use_mt5"] is True
    assert captured["symbol"] == "EURUSD"
    assert captured["kwargs"]["provider"] is provider
    assert captured["kwargs"]["start_utc"] == start
    assert captured["kwargs"]["end_utc"] == end
    assert captured["disconnected"] is True
