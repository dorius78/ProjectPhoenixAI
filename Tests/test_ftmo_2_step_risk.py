from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.ftmo_2_step_risk import (
    FTMOPhase,
    assess_ftmo_2_step_loss,
    assess_ftmo_2_step_objectives,
    assess_ftmo_2_step_snapshot,
)


def test_first_day_uses_initial_balance_as_supplied_reference():
    result = assess_ftmo_2_step_loss(
        initial_capital=Decimal("100000"),
        day_start_balance=Decimal("100000"),
        equity=Decimal("100000"),
    )
    assert result.daily_floor == Decimal("95000")
    assert result.total_floor == Decimal("90000")
    assert result.has_loss_headroom


@pytest.mark.parametrize("amount", ["125.50", "10000", "50000", "200000", "1000000.25"])
def test_loss_and_profit_thresholds_scale_with_initial_capital(amount):
    capital = Decimal(amount)
    loss = assess_ftmo_2_step_loss(
        initial_capital=capital, day_start_balance=capital, equity=capital,
    )
    assert loss.daily_floor == capital * Decimal("0.95")
    assert loss.total_floor == capital * Decimal("0.90")

    for phase, multiplier in (
        (FTMOPhase.CHALLENGE, Decimal("1.10")),
        (FTMOPhase.VERIFICATION, Decimal("1.05")),
    ):
        objectives = assess_ftmo_2_step_objectives(
            phase=phase, initial_capital=capital, balance=capital,
            open_positions=0, phase_openings=(),
        )
        assert objectives.target_balance == capital * multiplier


@pytest.mark.parametrize(
    "day_start, equity, daily, total, daily_breach, total_breach, has_headroom",
    [
        ("102000", "98000", "1000", "8000", False, False, True),
        ("102000", "97000", "0", "7000", False, False, False),
        ("102000", "96999.99", "-0.01", "6999.99", True, False, False),
        ("93000", "90000", "2000", "0", False, False, False),
        ("93000", "89999.99", "1999.99", "-0.01", False, True, False),
        ("102000", "89999.99", "-7000.01", "-0.01", True, True, False),
    ],
)
def test_limits_and_breaches(
    day_start, equity, daily, total, daily_breach, total_breach, has_headroom
):
    result = assess_ftmo_2_step_loss(
        initial_capital=Decimal("100000"),
        day_start_balance=Decimal(day_start),
        equity=Decimal(equity),
    )
    assert result.daily_headroom == Decimal(daily)
    assert result.total_headroom == Decimal(total)
    assert result.daily_breached is daily_breach
    assert result.total_breached is total_breach
    assert result.has_loss_headroom is has_headroom


@pytest.mark.parametrize(
    "field, value",
    [
        ("initial_capital", Decimal("0")),
        ("initial_capital", Decimal("-1")),
        ("day_start_balance", None),
        ("day_start_balance", Decimal("Infinity")),
        ("equity", None),
        ("equity", Decimal("NaN")),
        ("equity", 98000.0),
    ],
)
def test_missing_or_invalid_inputs_make_assessment_unavailable(field, value):
    amounts = {
        "initial_capital": Decimal("100000"),
        "day_start_balance": Decimal("102000"),
        "equity": Decimal("98000"),
    }
    amounts[field] = value
    assert assess_ftmo_2_step_loss(**amounts) is None


@pytest.mark.parametrize("month, utc_hour", [(1, 23), (7, 22)])
def test_snapshot_uses_ftmo_midnight_in_winter_and_summer(month, utc_hour):
    midnight = datetime(2026, month, 15, utc_hour, tzinfo=timezone.utc)
    inputs = {
        "initial_capital": Decimal("100000"),
        "day_start_balance": Decimal("102000"),
        "balance_day": date(2026, month, 16),
        "equity": Decimal("98000"),
        "equity_at": midnight,
        "evaluated_at": midnight,
        "max_equity_age": timedelta(seconds=30),
    }
    result = assess_ftmo_2_step_snapshot(**inputs)
    assert result.daily_headroom == Decimal("1000")
    assert assess_ftmo_2_step_snapshot(
        **(inputs | {"equity_at": midnight - timedelta(seconds=1)})
    ) is None
    assert assess_ftmo_2_step_snapshot(
        **(inputs | {"balance_day": date(2026, month, 15)})
    ) is None


@pytest.mark.parametrize("age_seconds, available", [(-1, False), (0, True), (30, True), (31, False)])
def test_equity_age_bounds(age_seconds, available):
    evaluated_at = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
    result = assess_ftmo_2_step_snapshot(
        initial_capital=Decimal("100000"),
        day_start_balance=Decimal("102000"),
        balance_day=date(2026, 11, 23),
        equity=Decimal("98000"),
        equity_at=evaluated_at - timedelta(seconds=age_seconds),
        evaluated_at=evaluated_at,
        max_equity_age=timedelta(seconds=30),
    )
    assert (result is not None) is available


@pytest.mark.parametrize(
    "override",
    [
        {"equity_at": datetime(2026, 11, 23, 12)},
        {"evaluated_at": datetime(2026, 11, 23, 12)},
        {"balance_day": None},
        {"max_equity_age": None},
        {"max_equity_age": timedelta(0)},
    ],
)
def test_invalid_snapshot_metadata_is_rejected(override):
    instant = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
    inputs = {
        "initial_capital": Decimal("100000"),
        "day_start_balance": Decimal("102000"),
        "balance_day": date(2026, 11, 23),
        "equity": Decimal("98000"),
        "equity_at": instant,
        "evaluated_at": instant,
        "max_equity_age": timedelta(seconds=30),
    }
    assert assess_ftmo_2_step_snapshot(**(inputs | override)) is None


@pytest.mark.parametrize(
    "day_start, equity, loss, daily, total, has_headroom",
    [
        ("102000", "98000", "0", "1000", "8000", True),
        ("102000", "98000", "999.99", "0.01", "7000.01", True),
        ("102000", "98000", "1000", "0", "7000", False),
        ("102000", "98000", "1000.01", "-0.01", "6999.99", False),
        ("93000", "91000", "1000", "2000", "0", False),
    ],
)
def test_projected_order_loss(day_start, equity, loss, daily, total, has_headroom):
    current = assess_ftmo_2_step_loss(
        initial_capital=Decimal("100000"),
        day_start_balance=Decimal(day_start),
        equity=Decimal(equity),
    )
    projected = current.project_order_loss(Decimal(loss))
    assert projected.daily_floor == current.daily_floor
    assert projected.total_floor == current.total_floor
    assert projected.daily_headroom == Decimal(daily)
    assert projected.total_headroom == Decimal(total)
    assert projected.has_loss_headroom is has_headroom
    assert current.daily_headroom == Decimal(equity) - current.daily_floor


@pytest.mark.parametrize("loss", [None, 10.0, Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_projected_order_loss_requires_valid_estimate(loss):
    current = assess_ftmo_2_step_loss(
        initial_capital=Decimal("100000"),
        day_start_balance=Decimal("102000"),
        equity=Decimal("98000"),
    )
    assert current.project_order_loss(loss) is None


@pytest.mark.parametrize(
    "phase, target", [(FTMOPhase.CHALLENGE, "110000"), (FTMOPhase.VERIFICATION, "105000")]
)
def test_evaluation_objectives_require_target_closed_positions_and_four_days(phase, target):
    openings = (
        datetime(2026, 7, 1, 21, 59, tzinfo=timezone.utc),
        datetime(2026, 7, 1, 22, tzinfo=timezone.utc),
        datetime(2026, 7, 2, 10, tzinfo=timezone.utc),
        datetime(2026, 7, 3, 10, tzinfo=timezone.utc),
        datetime(2026, 7, 4, 10, tzinfo=timezone.utc),
    )
    inputs = dict(phase=phase, initial_capital=Decimal("100000"), balance=Decimal(target),
                  open_positions=0, phase_openings=openings)
    result = assess_ftmo_2_step_objectives(**inputs)
    assert result.target_balance == Decimal(target)
    assert result.trading_days == result.minimum_trading_days == 4
    assert result.objectives_met is True
    for override in (
        {"balance": Decimal(target) - Decimal("0.01")},
        {"open_positions": 1},
        {"phase_openings": openings[:-1]},
    ):
        assert assess_ftmo_2_step_objectives(**(inputs | override)).objectives_met is False


def test_ftmo_account_has_no_target_or_minimum_days():
    result = assess_ftmo_2_step_objectives(
        phase=FTMOPhase.ACCOUNT, initial_capital=Decimal("100000"),
        balance=Decimal("100000"), open_positions=1, phase_openings=(),
    )
    assert result.target_balance is None
    assert result.minimum_trading_days is None
    assert result.objectives_met is None


@pytest.mark.parametrize("override", [
    {"phase": "CHALLENGE"}, {"balance": Decimal("NaN")},
    {"open_positions": -1}, {"open_positions": True},
    {"phase_openings": (datetime(2026, 7, 1),)}, {"phase_openings": None},
])
def test_invalid_objective_inputs_are_unavailable(override):
    inputs = dict(phase=FTMOPhase.CHALLENGE, initial_capital=Decimal("100000"),
                  balance=Decimal("110000"), open_positions=0, phase_openings=())
    assert assess_ftmo_2_step_objectives(**(inputs | override)) is None
