import pandas as pd
import pytest

from Config import settings
from Core.isolated_research_analysis import IsolatedResearchAnalysis


@pytest.mark.parametrize("weight", [10, 40])
def test_isolated_analysis_engine(weight):
    original = settings.PHOENIX_WEIGHT_TREND

    index = pd.date_range(
        "2026-01-01",
        periods=120,
        freq="min",
        tz="UTC",
    )

    prices = [100 + i * 0.02 for i in range(120)]

    data = pd.DataFrame({
        "Open": prices,
        "High": [p + 0.05 for p in prices],
        "Low": [p - 0.05 for p in prices],
        "Close": prices,
        "Volume": [1000] * 120,
    }, index=index)

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": weight}
    )

    with worker:
        assert worker.process.is_alive()
        pid = worker.process.pid

        result = worker.analyze(
            data, prices[-1], "TESTUSD", 10000.0
        )

        assert isinstance(result, dict)
        assert "decision" in result
        assert "risk" in result
        assert "trade" in result

        second = worker.analyze(
            data, prices[-1], "TESTUSD", 10000.0
        )

        assert isinstance(second, dict)
        assert worker.process.pid == pid
        assert settings.PHOENIX_WEIGHT_TREND == original

    assert worker.process is None
    assert worker.connection is None
    assert settings.PHOENIX_WEIGHT_TREND == original


@pytest.mark.parametrize("parameters", [
    {"MODE": "LIVE"},
    {"MAX_RISK": 100},
    {"MT5_DEMO_TRADING_ENABLED": True},
    {"PHOENIX_WEIGHT_TREND": -1},
])
def test_isolated_analysis_rejects_parameters(parameters):
    with pytest.raises(ValueError):
        IsolatedResearchAnalysis(parameters)


def test_analysis_requires_started_worker():
    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20}
    )

    with pytest.raises(RuntimeError):
        worker.analyze(None, 100, "TESTUSD", 10000)

def test_isolated_walk_forward_fail_closed():
    from decimal import Decimal
    import multiprocessing

    from Core.isolated_research_analysis import (
        run_isolated_walk_forward,
    )

    original = settings.PHOENIX_WEIGHT_TREND

    index = pd.date_range(
        "2026-01-01",
        periods=240,
        freq="min",
        tz="UTC",
    )

    prices = [100 + i * 0.02 for i in range(240)]

    data = pd.DataFrame({
        "Open": prices,
        "High": [p + 0.05 for p in prices],
        "Low": [p - 0.05 for p in prices],
        "Close": prices,
        "Volume": [1000] * 240,
    }, index=index)

    selections = []
    provider_calls = []

    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    def selector(selection):
        selections.append(selection.index[-1])
        return {"PHOENIX_WEIGHT_TREND": 40}

    def sizing_provider(*args, **kwargs):
        provider_calls.append("SIZING")
        return None

    def economic_provider(*args, **kwargs):
        provider_calls.append("ECONOMIC")
        return None

    result = run_isolated_walk_forward(
        data=data,
        symbol="TESTUSD",
        selection_bars=200,
        evaluation_bars=20,
        strategy_selector=selector,
        initial_capital=Decimal("10000"),
        account_currency="USD",
        sizing_provider=sizing_provider,
        economic_inputs_provider=economic_provider,
    )

    report = result["report"]

    assert report["evaluation_mode"] == "WALK_FORWARD"
    assert report["planned_windows"] == 2
    assert report["processed_windows"] == 1
    assert report["status"] == "NOT_VALIDATED"
    assert report["final_capital"] is None

    assert selections == [index[199]]
    assert "SIZING" in provider_calls

    assert result["aggregate"] is None
    assert result["robustness"] is None
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False

    assert settings.PHOENIX_WEIGHT_TREND == original

    after = {
        child.pid
        for child in multiprocessing.active_children()
    }

    assert after <= before
