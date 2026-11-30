from dataclasses import replace
from decimal import Decimal

import pytest

from Config import settings
from Core.paper_trading_engine import PaperTradingEngine
from test_economic_monetary_risk import (
    NOW, PROOF, EXPIRED, TERMS, JPY_TERMS, RATE,
)

D = Decimal


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(settings, "MAX_RISK", 1.0)
    monkeypatch.setattr(settings, "MAX_DAILY_LOSS_PERCENT", 3.0)

    paper = PaperTradingEngine()

    monkeypatch.setattr(
        paper, "get_equity", lambda: 10000
    )

    def forbidden(*args, **kwargs):
        pytest.fail("Position opening is forbidden during assessment")

    monkeypatch.setattr(paper, "open_trade", forbidden)

    monkeypatch.setattr(
        paper.position_controller,
        "open_position",
        forbidden,
    )

    return paper


def assess(engine, **changes):
    inputs = dict(
        symbol="EURUSD",
        side="BUY",
        entry=D("1.1000"),
        stop_loss=D("1.0990"),
        instrument=TERMS,
        estimated_cost_per_lot=D("0"),
        cost_evidence=PROOF,
        evaluated_at=NOW,
        conversions={},
        day_start_equity=D("10000"),
        risk_per_trade_percent=D("1"),
        daily_loss_percent=D("3"),
        minimum_volume=D("0.01"),
        maximum_volume=D("100"),
        volume_step=D("0.01"),
    )

    inputs.update(changes)

    return engine.assess_monetary_position(**inputs)


def test_exact_monetary_sizing(engine):
    result = assess(engine)
    assert result is not None
    assert result.volume == D("1")
    assert result.estimated_loss == D("100")
    assert not engine.has_position()


def test_phoenix_per_trade_cap(engine):
    result = assess(
        engine, risk_per_trade_percent=D("5")
    )
    assert result is not None
    assert result.estimated_loss == D("100")


def test_stricter_account_limit(engine):
    result = assess(
        engine, risk_per_trade_percent=D("0.5")
    )
    assert result is not None
    assert result.estimated_loss == D("50")


def test_daily_headroom(engine, monkeypatch):
    monkeypatch.setattr(
        engine, "get_equity", lambda: 9750
    )

    result = assess(
        engine, daily_loss_percent=D("5")
    )

    assert result is not None
    assert result.estimated_loss == D("50")


def test_daily_limit_exhausted(engine, monkeypatch):
    monkeypatch.setattr(
        engine, "get_equity", lambda: 9700
    )
    assert assess(engine) is None


def test_costs_included(engine):
    result = assess(
        engine, estimated_cost_per_lot=D("7")
    )
    assert result is not None
    assert result.volume == D("0.93")
    assert result.estimated_loss == D("99.51")


def test_currency_conversion(engine):
    result = assess(
        engine,
        symbol="USDJPY",
        entry=D("150"),
        stop_loss=D("149.50"),
        instrument=JPY_TERMS,
        conversions={("JPY", "USD", NOW): RATE},
    )

    assert result is not None
    assert result.volume == D("0.30")
    assert result.estimated_loss == D("97.50")


@pytest.mark.parametrize("changes", [
    {"cost_evidence": None},
    {"cost_evidence": EXPIRED},
    {"instrument": None},
    {"instrument": replace(TERMS, evidence=EXPIRED)},
    {"risk_per_trade_percent": D("0")},
    {"risk_per_trade_percent": D("NaN")},
    {"daily_loss_percent": D("-1")},
    {"minimum_volume": D("2")},
    {"stop_loss": D("1.1010")},
])
def test_invalid_inputs_blocked(engine, changes):
    assert assess(engine, **changes) is None
    assert not engine.has_position()


def test_missing_conversion(engine):
    assert assess(
        engine,
        symbol="USDJPY",
        entry=D("150"),
        stop_loss=D("149.50"),
        instrument=JPY_TERMS,
        conversions={},
    ) is None


def test_non_paper_mode_blocked(engine):
    engine.mode = "LIVE"
    assert assess(engine) is None


def test_existing_position_blocked(engine, monkeypatch):
    monkeypatch.setattr(
        engine, "has_position", lambda: True
    )
    assert assess(engine) is None


def test_invalid_phoenix_limit(engine, monkeypatch):
    monkeypatch.setattr(settings, "MAX_RISK", 0)
    assert assess(engine) is None
