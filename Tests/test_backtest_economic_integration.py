from datetime import datetime, timezone
from types import SimpleNamespace
from decimal import Decimal

import pandas as pd

from Core.backtest_economic_adapter import (
    BacktestEconomicAdapter,
    BacktestEconomicInputs,
)
from Core.backtest_engine import BacktestEngine
from Core.core_system import CoreSystem
from Core.portfolio_manager import PortfolioManager
from Core.position_controller import PositionController
from Config.settings import START_BALANCE
from Database.database_manager import DatabaseManager
from Execution.execution_engine import ExecutionEngine
from Core.economic_model import (
    Evidence,
    InstrumentTerms,
    MoneyObservation,
    PriceObservation,
    TradeCosts,
)


def _evidence(at, reference):
    return Evidence(
        source="synthetic integration fixture",
        reference=reference,
        verified=True,
        valid_from=at,
        valid_until=at,
    )


def _synthetic_data():
    data = pd.DataFrame(
        {
            "Open": [100.0] * 102,
            "High": [101.0] * 102,
            "Low": [99.0] * 102,
            "Close": [100.0] * 102,
            "Volume": [1000] * 102,
        },
        index=pd.date_range(
            "2026-01-01", periods=102, freq="h", tz="UTC"
        ),
    )
    data.iloc[101, data.columns.get_loc("High")] = 111.0
    data.iloc[101, data.columns.get_loc("Low")] = 104.0
    data.iloc[101, data.columns.get_loc("Close")] = 105.0
    return data


class _OneTradeAnalysis:
    def __init__(self):
        self.calls = 0

    def analyze(self, window, price, symbol, account_balance):
        self.calls += 1
        if self.calls == 1:
            return {
                "signal": {"valid": True, "signal": "BUY"},
                "trade": {
                    "symbol": symbol,
                    "signal": "BUY",
                    "side": "BUY",
                    "entry": 100.0,
                    "stop_loss": 90.0,
                    "take_profit": 110.0,
                    "risk_reward": 1.0,
                    "size": 1.0,
                    "atr": 1.0,
                },
                "regime": {"regime": "SYNTHETIC"},
                "analysis": {},
                "indicators": {},
                "risk": {},
                "decision": {},
                "supervision": {},
            }
        return {
            "signal": {"valid": False, "signal": "HOLD"},
            "trade": None,
            "regime": {"regime": "SYNTHETIC"},
        }


def _make_core(adapter, data):
    core = CoreSystem.__new__(CoreSystem)
    database = DatabaseManager(":memory:")
    core.candles = SimpleNamespace(
        get_backtest_data=lambda symbol, period, interval: data
    )
    core.analysis = _OneTradeAnalysis()
    core.position_controller = PositionController()
    core.portfolio = PortfolioManager()
    core.backtest = BacktestEngine()
    core.backtest_economic_adapter = adapter
    core.execution = ExecutionEngine()
    core.backtest_database = database
    core.print_backtest = lambda: core.backtest.run()
    return core, database


def test_core_backtest_uses_complete_synthetic_economic_evidence():
    def inputs_for(trade):
        opened_at = trade["open_time"].to_pydatetime()
        closed_at = trade["close_time"].to_pydatetime()
        terms = InstrumentTerms(
            symbol=trade["symbol"],
            quantity_unit="synthetic_contract",
            price_value_per_quantity="2",
            profit_currency="USD",
            account_currency="USD",
            evidence=Evidence(
                source="synthetic integration fixture",
                reference="synthetic-terms",
                verified=True,
                valid_from=opened_at,
                valid_until=closed_at,
            ),
        )
        costs = TradeCosts(
            spread_entry=PriceObservation(
                "0.2", opened_at, _evidence(opened_at, "spread-open")
            ),
            spread_exit=PriceObservation(
                "0.2", closed_at, _evidence(closed_at, "spread-close")
            ),
            slippage_entry=PriceObservation(
                "0.05", opened_at, _evidence(opened_at, "slippage-open")
            ),
            slippage_exit=PriceObservation(
                "0.05", closed_at, _evidence(closed_at, "slippage-close")
            ),
            commission_entry=MoneyObservation(
                "1", "USD", opened_at, _evidence(opened_at, "commission-open")
            ),
            commission_exit=MoneyObservation(
                "1", "USD", closed_at, _evidence(closed_at, "commission-close")
            ),
            financing=(
                MoneyObservation(
                    "0", "USD", closed_at, _evidence(closed_at, "financing-zero")
                ),
            ),
        )
        return BacktestEconomicInputs(
            quantity_unit="synthetic_contract",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )

    adapter = BacktestEconomicAdapter(inputs_provider=inputs_for)
    core, database = _make_core(adapter, _synthetic_data())
    try:
        stats = core.run_backtest(
            symbol="SYNTH",
            period="fixture",
            interval="1h",
        )

        assert database.count() == 1
        assert core.backtest.closed_trades == 1
        legacy_trade = core.backtest.history[0]
        assert legacy_trade["pnl"] == 10.0
        assert "net_pnl" not in legacy_trade
        assert stats["net_profit"] is None  # legacy/OOS gate stays closed
        assert stats["net_pnl"] == Decimal("17.4")
        assert stats["economic_validation"]["status"] == "VALIDATED"
        assert stats["economic_validation"]["account_currency"] == "USD"
        assert stats["economic_validation"]["gross_pnl_account_currency"] == Decimal("20")
        assert stats["economic_validation"]["spread_cost_account_currency"] == Decimal("0.4")
        assert stats["economic_validation"]["commission_cost_account_currency"] == Decimal("2")
        assert stats["economic_validation"]["slippage_cost_account_currency"] == Decimal("0.2")
        assert stats["economic_validation"]["financing_cost_account_currency"] == Decimal("0")
        assert stats["economic_validation"]["net_pnl_account_currency"] == Decimal("17.4")

        # Backtest portfolio accounting remains on the historical legacy PnL;
        # the verified model result is not injected into PortfolioManager.
        assert core.portfolio.get_balance() == START_BALANCE + legacy_trade["pnl"]
    finally:
        database.connection.close()


def test_adapter_provider_failure_keeps_net_pnl_unavailable():
    def fail_provider(_trade):
        raise RuntimeError("synthetic evidence provider failure")

    adapter = BacktestEconomicAdapter(inputs_provider=fail_provider)
    engine = BacktestEngine()
    engine.add_trade(
        {
            "symbol": "SYNTH",
            "side": "BUY",
            "entry": 100,
            "exit": 110,
            "size": 1,
            "pnl": 10,
            "open_time": datetime(2026, 1, 1, tzinfo=timezone.utc),
            "close_time": datetime(2026, 1, 2, tzinfo=timezone.utc),
        }
    )
    result = adapter.evaluate_trade(engine.history[0])
    engine.record_economic_evaluation(0, result)

    report = engine.run()
    assert result.validation_status == "NOT_VALIDATED"
    assert result.net_pnl_account_currency is None
    assert report["net_pnl"] is None
    assert report["economic_validation"]["status"] == "NOT_VALIDATED"
    assert report["economic_validation"]["cost_ledger"][0]["net_pnl"] is None
    assert report["economic_validation"]["costs_applied"] is False
