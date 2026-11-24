import json
from decimal import Decimal
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
import pandas as pd

from Core.paper_trading_engine import PaperTradingEngine
from Core.paper_history_replay import PaperReplayQuote, replay_ordinary_candles, replay_ordinary_paper
from Database.database_manager import DatabaseManager


def open_trade(engine, **overrides):
    inputs = {
        "side": "BUY",
        "entry": Decimal("100"),
        "stop_loss": Decimal("99"),
        "take_profit": Decimal("102"),
        "symbol": "SYNTHETIC",
        "day_start_equity": Decimal(str(engine.get_equity())),
        "risk_per_trade_percent": Decimal("1"),
        "daily_loss_percent": Decimal("3"),
        "units_per_lot": Decimal("100"),
        "estimated_cost_per_lot": Decimal("20"),
        "minimum_volume": Decimal("0.05"),
        "maximum_volume": Decimal("0.50"),
        "volume_step": Decimal("0.05"),
    }
    return engine.open_ordinary_trade(**(inputs | overrides))


def test_paper_ordinary_position_sizes_opens_and_closes(monkeypatch):
    monkeypatch.setattr("Core.portfolio_manager.START_BALANCE", 1000)
    database = Mock()
    engine = PaperTradingEngine(database=database)

    position = open_trade(engine)
    assert position["size"] == 5.0  # 0.05 lot of 100 units
    assert open_trade(engine) is None
    closed = engine.update_price(99.0)
    assert not engine.has_position()
    assert engine.get_balance() == 994.0
    assert closed["paper_gross_pnl"] == -5.0
    assert closed["paper_estimated_cost"] == 1.0
    assert closed["current_profit"] == -6.0
    assert database.save_trade.call_args.args[0]["pnl"] == -6.0
    assert engine.update_price(99.0) is None
    assert database.save_trade.call_count == 1


def test_candle_replay_runs_phoenix_analysis_offline(tmp_path, local_profile):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(local_profile), encoding="utf-8")
    index = pd.date_range("2026-07-01", periods=201, freq="h", tz="UTC")
    close = pd.Series([100 + (i % 7) * 0.25 for i in range(len(index))], index=index)
    candles = pd.DataFrame({
        "Open": close, "High": close + 1, "Low": close - 1,
        "Close": close, "Volume": 100,
    })
    assert replay_ordinary_candles(
        PaperTradingEngine(), symbol="SYNTHETIC", candles=candles, profile_path=path,
    ) == []


@pytest.mark.parametrize("capital, overrides", [
    (500, {}),
    (975, {"day_start_equity": Decimal("1000")}),
    (1000, {"estimated_cost_per_lot": None}),
    (1000, {"stop_loss": Decimal("101")}),
])
def test_paper_ordinary_rejects_unaffordable_or_invalid_orders(monkeypatch, capital, overrides):
    monkeypatch.setattr("Core.portfolio_manager.START_BALANCE", capital)
    engine = PaperTradingEngine()

    assert open_trade(engine, **overrides) is None
    assert not engine.has_position()
    assert engine.get_balance() == capital


def test_paper_bridge_uses_profile_volume_and_blocks_if_risk_is_missing(monkeypatch):
    from Core import paper_decision_bridge

    for dependency in ("MT5Provider", "DatabaseManager", "AnalysisEngine"):
        monkeypatch.setattr(paper_decision_bridge, dependency, Mock())
    monkeypatch.setattr("Core.portfolio_manager.START_BALANCE", 1000)
    risk = Mock(return_value=None)
    bridge = paper_decision_bridge.PaperDecisionBridge(ordinary_risk_for_symbol=risk)
    trade = dict(side="BUY", entry=100.0, stop_loss=99.0, take_profit=102.0,
                 symbol="SYNTHETIC", size=999.0)
    assert bridge._open_paper_trade(trade) is None
    assert not bridge.paper_engine.has_position()

    risk.return_value = {
        "day_start_equity": Decimal("1000"),
        "risk_per_trade_percent": Decimal("1"),
        "daily_loss_percent": Decimal("3"),
        "units_per_lot": Decimal("100"),
        "estimated_cost_per_lot": Decimal("20"),
        "minimum_volume": Decimal("0.05"),
        "maximum_volume": Decimal("0.50"),
        "volume_step": Decimal("0.05"),
    }
    assert bridge._open_paper_trade(trade)["size"] == 5.0
    risk.assert_called_with("SYNTHETIC")


@pytest.fixture
def local_profile():
    return {
        "schema_version": 1, "account_type": "ORDINARY",
        "source": "Synthetic fixture", "profile_version": "test-1",
        "limits": {"risk_per_trade_percent": "1", "daily_loss_percent": "3"},
        "symbols": {"SYNTHETIC": {
            "units_per_lot": "100", "estimated_cost_per_lot": "20",
            "minimum_volume": "0.05", "maximum_volume": "0.50", "volume_step": "0.05",
        }},
    }


def test_paper_bridge_reloads_local_profile_after_restart(monkeypatch, tmp_path, local_profile):
    from Core import paper_decision_bridge

    for dependency in ("MT5Provider", "DatabaseManager", "AnalysisEngine"):
        monkeypatch.setattr(paper_decision_bridge, dependency, Mock())
    monkeypatch.setattr("Core.portfolio_manager.START_BALANCE", 1000)
    profile = local_profile
    path = tmp_path / "profile.json"
    equity = Mock(return_value=None)
    options = dict(ordinary_profile_path=path, day_start_equity_for_symbol=equity)
    with pytest.raises(FileNotFoundError):
        paper_decision_bridge.PaperDecisionBridge(**options)
    path.write_text(json.dumps(profile), encoding="utf-8")

    trade = dict(side="BUY", entry=100.0, stop_loss=99.0, take_profit=102.0,
                 symbol="SYNTHETIC", size=999.0)
    first = paper_decision_bridge.PaperDecisionBridge(**options)
    assert first._open_paper_trade(trade) is None
    equity.return_value = Decimal("1000")
    assert first._open_paper_trade(trade)["size"] == 5.0

    restarted = paper_decision_bridge.PaperDecisionBridge(**options)
    assert restarted._open_paper_trade(trade | {"symbol": "UNKNOWN"}) is None
    assert restarted._open_paper_trade(trade)["size"] == 5.0

    del profile["symbols"]["SYNTHETIC"]["volume_step"]
    path.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(ValueError, match="profile fields"):
        paper_decision_bridge.PaperDecisionBridge(**options)


def test_ordinary_replay_resets_daily_budget_and_persists_net_result(
    monkeypatch, tmp_path, local_profile,
):
    monkeypatch.setattr("Core.portfolio_manager.START_BALANCE", 1000)
    local_profile["limits"]["daily_loss_percent"] = "0.7"
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(local_profile), encoding="utf-8")
    database_path = tmp_path / "history.sqlite"
    database = DatabaseManager(str(database_path))
    engine = PaperTradingEngine(database=database)

    def quote(day, hour, price, side=None):
        return PaperReplayQuote(datetime(2026, 7, day, hour, tzinfo=timezone.utc),
                                Decimal(price), side, Decimal("99"), Decimal("102"))

    history = [
        quote(1, 10, "100", "BUY"), quote(1, 11, "99"),
        quote(1, 12, "100", "BUY"),
        quote(2, 10, "100", "BUY"), quote(2, 11, "99"),
    ]
    try:
        closed = replay_ordinary_paper(engine, symbol="SYNTHETIC", quotes=history,
                                       profile_path=profile_path)
        assert [position["current_profit"] for position in closed] == [-6.0, -6.0]
        assert engine.get_balance() == 988.0
    finally:
        database.connection.close()

    reopened = DatabaseManager(str(database_path))
    try:
        rows = reopened.load_trades()
        assert len(rows) == 2
        for row, day in zip(rows, (2, 1)):
            record = dict(zip(reopened.TRADE_COLUMNS, row))
            assert record["pnl"] == -6.0
            assert datetime.fromisoformat(record["open_time"]).day == day
            assert datetime.fromisoformat(record["close_time"]).hour == 11
    finally:
        reopened.connection.close()


@pytest.mark.parametrize("low, high, exit_price, balance", [
    (98, 103, 99.0, 994.0),  # Both touched: stop first.
    (100, 103, 102.0, 1009.0),
])
def test_candle_replay_uses_completed_history_and_intrabar_exits(
    monkeypatch, tmp_path, local_profile, low, high, exit_price, balance,
):
    monkeypatch.setattr("Core.portfolio_manager.START_BALANCE", 1000)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(local_profile), encoding="utf-8")
    engine = PaperTradingEngine()
    index = pd.date_range("2026-07-01", periods=4, freq="h", tz="UTC")
    candles = pd.DataFrame({
        "Open": [98, 100, 99, 102], "High": [99, high, 101, 104],
        "Low": [98, low, 98, 101], "Close": [99, 101, 100, 103],
    }, index=index)
    trade = {"side": "BUY", "stop_loss": 99, "take_profit": 102}
    analyzer = Mock()
    analyzer.analyze.side_effect = [
        {"signal": {"valid": True}, "trade": trade},
        {"signal": {"valid": False}, "trade": trade},
        {"signal": {"valid": False}, "trade": trade},
    ]
    closed = replay_ordinary_candles(engine, symbol="SYNTHETIC", candles=candles,
                                    profile_path=path, warmup=1, analyzer=analyzer)
    for index_number, call in enumerate(analyzer.analyze.call_args_list, start=1):
        assert list(call.kwargs["data"].index) == list(index[:index_number])
        assert call.kwargs["price"] == candles["Close"].iloc[index_number - 1]
    assert len(closed) == 1
    assert closed[0]["entry"] == 100.0
    assert closed[0]["exit"] == exit_price
    assert closed[0]["open_time"] == index[1]
    assert closed[0]["close_time"] == index[1]
    assert engine.get_balance() == balance
