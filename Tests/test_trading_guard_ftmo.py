"""Offline FTMO Trading Guard integration tests."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.trading_guard import TradingGuard
from Core.ftmo_2_step_risk import FTMOPhase
from Core.ftmo_news_session_guard import RestrictedNewsEvent


@pytest.fixture
def context():
    now = datetime(
        2026, 11, 25, 10, 0,
        tzinfo=timezone.utc,
    )

    return {
        "phase": FTMOPhase.ACCOUNT,
        "symbol": "EURUSD",
        "initial_capital": Decimal("10000"),
        "day_start_balance": Decimal("10000"),
        "balance_day": now.date(),
        "equity": Decimal("10000"),
        "equity_at": now,
        "evaluated_at": now,
        "max_equity_age": timedelta(seconds=30),
        "estimated_loss": Decimal("100"),
        "events": (),
        "calendar_verified": True,
        "calendar_valid_from": now - timedelta(hours=1),
        "calendar_valid_until": now + timedelta(hours=1),
        "market_close_at": now + timedelta(hours=5),
        "market_reopen_at": now + timedelta(hours=10),
        "schedule_verified": True,
        "safety_buffer": timedelta(minutes=30),
    }


def assess(context):
    guard = TradingGuard(10000)
    result = guard.assess_ftmo_opening(**context)
    assert result.release_authorized is False
    return result


@pytest.mark.parametrize("phase", list(FTMOPhase))
def test_valid_offline_assessment(context, phase):
    context["phase"] = phase
    result = assess(context)
    assert result.blocked is False


@pytest.mark.parametrize(
    "value",
    [
        None,
        100.0,
        Decimal("0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_invalid_estimated_loss(context, value):
    context["estimated_loss"] = value
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "INVALID_ESTIMATED_LOSS"


@pytest.mark.parametrize(
    "equity",
    ["9500", "9499", "9000", "8999"],
)
def test_daily_loss_limit(context, equity):
    context["equity"] = Decimal(equity)
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "FTMO_LOSS_LIMIT"


def test_total_loss_limit(context):
    context["day_start_balance"] = Decimal("9200")
    context["equity"] = Decimal("9000")
    assert assess(context).blocked is True


@pytest.mark.parametrize("loss", ["500", "501"])
def test_projected_daily_loss(context, loss):
    context["estimated_loss"] = Decimal(loss)
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "FTMO_PROJECTED_LOSS_LIMIT"


def test_projected_total_loss(context):
    context["day_start_balance"] = Decimal("9200")
    context["equity"] = Decimal("9100")
    context["estimated_loss"] = Decimal("100")
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "FTMO_PROJECTED_LOSS_LIMIT"


def test_stale_equity(context):
    context["equity_at"] -= timedelta(seconds=31)
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "FTMO_SNAPSHOT_UNAVAILABLE"


def test_future_equity(context):
    context["equity_at"] += timedelta(seconds=1)
    assert assess(context).blocked is True


def test_wrong_balance_day(context):
    context["balance_day"] -= timedelta(days=1)
    assert assess(context).blocked is True


def test_invalid_phase(context):
    context["phase"] = "ACCOUNT"
    assert assess(context).blocked is True


def test_unverified_calendar(context):
    context["calendar_verified"] = False
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "CALENDAR_UNVERIFIED"


def test_incomplete_calendar_coverage(context):
    context["calendar_valid_until"] = context["evaluated_at"]
    assert assess(context).blocked is True


@pytest.mark.parametrize("minutes", [-2, -1, 0, 1, 2])
def test_restricted_news(context, minutes):
    context["events"] = (
        RestrictedNewsEvent(
            context["evaluated_at"] + timedelta(minutes=minutes),
            ("EURUSD",),
        ),
    )
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "RESTRICTED_NEWS_WINDOW"


def test_unaffected_symbol(context):
    context["events"] = (
        RestrictedNewsEvent(
            context["evaluated_at"],
            ("GBPUSD",),
        ),
    )
    assert assess(context).blocked is False


def test_unverified_schedule(context):
    context["schedule_verified"] = False
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "SCHEDULE_UNVERIFIED"


def test_restricted_market_break(context):
    context["market_close_at"] = (
        context["evaluated_at"] + timedelta(minutes=15)
    )
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "RESTRICTED_MARKET_BREAK"


def test_market_closed(context):
    context["market_close_at"] = (
        context["evaluated_at"] - timedelta(minutes=1)
    )
    result = assess(context)
    assert result.blocked is True
    assert result.reason == "MARKET_CLOSED"


@pytest.mark.parametrize(
    "phase",
    [FTMOPhase.CHALLENGE, FTMOPhase.VERIFICATION],
)
def test_evaluation_phase_exemptions(context, phase):
    context["phase"] = phase
    context["calendar_verified"] = False
    context["schedule_verified"] = False
    assert assess(context).blocked is False


def test_offline_assessment_does_not_mutate_guard(context):
    guard = TradingGuard(10000)
    before = vars(guard).copy()

    result = guard.assess_ftmo_opening(**context)

    assert result.release_authorized is False
    assert vars(guard) == before


@pytest.fixture
def combined_guard(context):
    guard = TradingGuard(10000)
    guard.current_day = context["balance_day"]
    return guard


def assess_combined(guard, context):
    before = vars(guard).copy()
    result = guard.assess_combined_ftmo_opening(**context)
    assert result.release_authorized is False
    assert vars(guard) == before
    return result


@pytest.mark.parametrize("phase", list(FTMOPhase))
def test_combined_valid(combined_guard, context, phase):
    context["phase"] = phase
    result = assess_combined(combined_guard, context)
    assert result.blocked is False
    assert result.reason == "PHOENIX_FTMO_OFFLINE_CHECKS_PASSED"


@pytest.mark.parametrize("losses", [4, 5, 10])
def test_combined_consecutive_limit(combined_guard, context, losses):
    combined_guard.consecutive_losses = losses
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_CONSECUTIVE_LOSS_LIMIT"


def test_combined_three_losses(combined_guard, context):
    combined_guard.consecutive_losses = 3
    assert assess_combined(combined_guard, context).blocked is False


@pytest.mark.parametrize("pnl", [-300, -301])
def test_combined_daily_limit(combined_guard, context, pnl):
    combined_guard.daily_pnl = pnl
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_DAILY_LOSS_LIMIT"


@pytest.mark.parametrize("pnl", [-200, -201])
def test_combined_projected_daily_limit(combined_guard, context, pnl):
    combined_guard.daily_pnl = pnl
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_PROJECTED_DAILY_LOSS_LIMIT"


def test_combined_remaining_headroom(combined_guard, context):
    combined_guard.daily_pnl = -199
    context["equity"] = Decimal("9801")
    context["estimated_loss"] = Decimal("98.01")
    assert assess_combined(combined_guard, context).blocked is False


@pytest.mark.parametrize("loss, blocked", [
    ("98.00", False),
    ("98.01", False),
    ("98.02", True),
    ("100.00", True),
])
def test_combined_per_trade_equity_boundary(combined_guard, context, loss, blocked):
    combined_guard.daily_pnl = -199
    context["equity"] = Decimal("9801")
    context["estimated_loss"] = Decimal(loss)
    result = assess_combined(combined_guard, context)
    assert result.blocked is blocked
    if blocked:
        assert result.reason == "PHOENIX_PER_TRADE_RISK_LIMIT"


@pytest.mark.parametrize("equity", ["9800", "9799", "9700"])
def test_combined_projected_equity_limit(combined_guard, context, equity):
    context["equity"] = Decimal(equity)
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_PROJECTED_EQUITY_LIMIT"


def test_combined_wrong_day(combined_guard, context):
    combined_guard.current_day -= timedelta(days=1)
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_DAY_STATE_UNAVAILABLE"


@pytest.mark.parametrize("balance", [0, -1, float("nan"), float("inf")])
def test_combined_invalid_balance(combined_guard, context, balance):
    combined_guard.day_start_balance = balance
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_STATE_INVALID"


@pytest.mark.parametrize("losses", [-1, True, 1.5, None])
def test_combined_invalid_loss_counter(combined_guard, context, losses):
    combined_guard.consecutive_losses = losses
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_STATE_INVALID"


def test_combined_ftmo_limit_preserved(combined_guard, context):
    context["equity"] = Decimal("9500")
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "FTMO_LOSS_LIMIT"


def test_combined_news_limit_preserved(combined_guard, context):
    context["events"] = (
        RestrictedNewsEvent(
            context["evaluated_at"],
            ("EURUSD",),
        ),
    )
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "RESTRICTED_NEWS_WINDOW"


def test_combined_schedule_limit_preserved(combined_guard, context):
    context["schedule_verified"] = False
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "SCHEDULE_UNVERIFIED"


def test_combined_missing_context(combined_guard, context):
    del context["equity"]
    result = assess_combined(combined_guard, context)
    assert result.blocked is True
    assert result.reason == "PHOENIX_FTMO_ASSESSMENT_ERROR"

@pytest.mark.parametrize("balance, blocked", [
    ("10000", False),
    ("10001", True),
    ("9999", True),
    ("10000.01", True),
])
def test_combined_day_balance_reconciliation(
    combined_guard, context, balance, blocked
):
    context["day_start_balance"] = Decimal(balance)
    context["estimated_loss"] = Decimal("50")
    result = assess_combined(combined_guard, context)
    assert result.blocked is blocked
    if blocked:
        assert result.reason == "PHOENIX_DAY_BALANCE_MISMATCH"

@pytest.mark.parametrize("phase", list(FTMOPhase))
@pytest.mark.parametrize("minutes,blocked", [
    (-16, False),
    (-15, True),
    (-14, True),
    (-5, True),
    (0, True),
    (5, True),
    (14, True),
    (15, True),
    (16, False),
])
def test_phoenix_news_window(
    combined_guard, context, phase, minutes, blocked
):
    context["phase"] = phase
    context["events"] = (
        RestrictedNewsEvent(
            context["evaluated_at"] + timedelta(minutes=minutes),
            ("EURUSD",),
        ),
    )

    result = assess_combined(combined_guard, context)
    assert result.blocked is blocked

    if blocked:
        expected = "PHOENIX_RESTRICTED_NEWS_WINDOW"

        if phase is FTMOPhase.ACCOUNT and abs(minutes) <= 2:
            expected = "RESTRICTED_NEWS_WINDOW"

        assert result.reason == expected


@pytest.mark.parametrize("phase", list(FTMOPhase))
def test_phoenix_unaffected_symbol(
    combined_guard, context, phase
):
    context["phase"] = phase
    context["events"] = (
        RestrictedNewsEvent(
            context["evaluated_at"], ("USDJPY",)
        ),
    )
    assert not assess_combined(combined_guard, context).blocked


@pytest.mark.parametrize("phase", list(FTMOPhase))
@pytest.mark.parametrize("condition", [
    "unverified",
    "missing_start",
    "missing_end",
    "expired",
    "short_coverage",
    "invalid_events",
])
def test_phoenix_invalid_calendar(
    combined_guard, context, phase, condition
):
    context["phase"] = phase
    now = context["evaluated_at"]

    if condition == "unverified":
        context["calendar_verified"] = False
    elif condition == "missing_start":
        context["calendar_valid_from"] = None
    elif condition == "missing_end":
        context["calendar_valid_until"] = None
    elif condition == "expired":
        context["calendar_valid_until"] = now - timedelta(minutes=1)
    elif condition == "short_coverage":
        context["calendar_valid_until"] = now + timedelta(minutes=14)
    elif condition == "invalid_events":
        context["events"] = None

    assert assess_combined(combined_guard, context).blocked


@pytest.mark.parametrize("phase", list(FTMOPhase))
def test_phoenix_exact_calendar_coverage(
    combined_guard, context, phase
):
    context["phase"] = phase
    now = context["evaluated_at"]

    context["calendar_valid_from"] = now - timedelta(minutes=15)
    context["calendar_valid_until"] = now + timedelta(minutes=15)

    assert not assess_combined(combined_guard, context).blocked


@pytest.mark.parametrize("minutes", [0, 14, -1, True, None])
def test_phoenix_invalid_news_configuration(
    combined_guard, context, monkeypatch, minutes
):
    from Config import settings

    monkeypatch.setattr(
        settings, "PHOENIX_NEWS_WINDOW_MINUTES", minutes
    )

    result = assess_combined(combined_guard, context)

    assert result.blocked
    assert result.reason == "PHOENIX_INVALID_NEWS_POLICY"
