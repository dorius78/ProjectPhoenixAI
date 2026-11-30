from datetime import timedelta
from decimal import Decimal

import pytest

from Core.ftmo_2_step_risk import FTMOPhase
from Core.trading_guard import TradingGuard

from test_trading_guard_ftmo import context
from test_paper_monetary_risk import engine
from test_economic_monetary_risk import PROOF, TERMS

D = Decimal


@pytest.fixture
def proposal(engine, context):
    now = context["evaluated_at"]

    from dataclasses import replace

    proof = replace(
        PROOF,
        valid_from=now - timedelta(minutes=1),
        valid_until=now + timedelta(minutes=1),
    )

    monetary = {
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": D("1.1000"),
        "stop_loss": D("1.0990"),
        "instrument": replace(TERMS, evidence=proof),
        "estimated_cost_per_lot": D("0"),
        "cost_evidence": proof,
        "evaluated_at": now,
        "conversions": {},
        "day_start_equity": D("10000"),
        "risk_per_trade_percent": D("1"),
        "daily_loss_percent": D("3"),
        "minimum_volume": D("0.01"),
        "maximum_volume": D("100"),
        "volume_step": D("0.01"),
    }

    guard = TradingGuard(10000)
    guard.current_day = context["balance_day"]

    return engine, guard, context, monetary


def evaluate(proposal):
    engine, guard, context, monetary = proposal

    return engine.assess_ftmo_position(
        guard=guard,
        ftmo_context=context,
        monetary_context=monetary,
    )


@pytest.mark.parametrize("phase", list(FTMOPhase))
def test_ftmo_valid_proposal(proposal, phase):
    proposal[2]["phase"] = phase

    assessment, result = evaluate(proposal)

    assert not result.blocked
    assert assessment.volume == D("1")
    assert assessment.estimated_loss == D("100")


@pytest.mark.parametrize("declared", [
    D("0.01"), D("999999"), None,
])
def test_ftmo_recalculates_risk(proposal, declared):
    proposal[2]["estimated_loss"] = declared

    assessment, result = evaluate(proposal)

    assert not result.blocked
    assert assessment.estimated_loss == D("100")


def test_ftmo_four_losses(proposal):
    proposal[1].consecutive_losses = 4

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked
    assert result.reason == "PHOENIX_CONSECUTIVE_LOSS_LIMIT"


def test_ftmo_daily_loss(proposal):
    proposal[1].daily_pnl = -300

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked


@pytest.mark.parametrize("phase", list(FTMOPhase))
def test_ftmo_unverified_calendar(proposal, phase):
    proposal[2]["phase"] = phase
    proposal[2]["calendar_verified"] = False

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked


@pytest.mark.parametrize("key,value,reason", [
    ("symbol", "GBPUSD", "FTMO_SYMBOL_MISMATCH"),
    ("equity", D("9999"), "FTMO_EQUITY_MISMATCH"),
    ("phase", "ACCOUNT", "FTMO_PHASE_INVALID"),
])
def test_ftmo_context_mismatch(proposal, key, value, reason):
    proposal[2][key] = value

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked
    assert result.reason == reason


def test_ftmo_time_mismatch(proposal):
    proposal[3]["evaluated_at"] += timedelta(seconds=1)

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.reason == "FTMO_TIME_MISMATCH"


@pytest.mark.parametrize("value", [
    D("9999"), D("10001"), D("NaN"), None,
])
def test_ftmo_day_start_mismatch(proposal, value):
    proposal[3]["day_start_equity"] = value

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked
    assert result.reason == "FTMO_DAY_START_MISMATCH"


@pytest.mark.parametrize("key", [
    "symbol", "equity", "phase", "evaluated_at",
])
def test_ftmo_missing_context(proposal, key):
    del proposal[2][key]

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked


def test_ftmo_missing_monetary_evidence(proposal):
    proposal[3]["cost_evidence"] = None

    assessment, result = evaluate(proposal)

    assert assessment is None
    assert result.blocked


def test_ftmo_missing_guard(proposal):
    assessment, result = proposal[0].assess_ftmo_position(
        guard=None,
        ftmo_context=proposal[2],
        monetary_context=proposal[3],
    )

    assert assessment is None
    assert result.reason == "FTMO_GUARD_UNAVAILABLE"
