from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, Inexact
from zoneinfo import ZoneInfo

import pytest

from Core.trading_guard_state import TradingGuardState
from Core.trading_guard_rollover import (
    DailyRolloverEvent,
    TradingGuardRolloverError,
    apply_daily_rollover,
)


ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440003"
OTHER_ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440004"
PRAGUE = ZoneInfo("Europe/Prague")


@pytest.fixture
def state():
    return TradingGuardState(
        account_scope_id=ACCOUNT_ID,
        server_id="TEST-SERVER",
        account_currency="USD",
        balance_day=date(2026, 11, 25),
        day_start_balance=Decimal("10000.00"),
        daily_pnl=Decimal("-125.50"),
        consecutive_losses=2,
        observed_at=datetime(
            2026, 11, 25, 10,
            tzinfo=timezone.utc,
        ),
        revision=1,
    )


@pytest.fixture
def event():
    return DailyRolloverEvent(
        account_scope_id=ACCOUNT_ID,
        server_id="TEST-SERVER",
        account_currency="USD",
        previous_revision=1,
        balance_day=date(2026, 11, 26),
        midnight_balance=Decimal("9874.50"),
        boundary_at=datetime(
            2026, 11, 25, 23,
            tzinfo=timezone.utc,
        ),
    )


def test_valid_rollover(state, event):
    updated = apply_daily_rollover(state, event)

    assert updated.balance_day == event.balance_day
    assert updated.day_start_balance == Decimal("9874.50")
    assert updated.daily_pnl == Decimal("0")
    assert updated.consecutive_losses == 2
    assert updated.revision == 2
    assert updated.observed_at == event.boundary_at
    assert updated.release_authorized is False


def test_original_state_unchanged(state, event):
    apply_daily_rollover(state, event)

    assert state.daily_pnl == Decimal("-125.50")
    assert state.revision == 1
    assert state.balance_day == date(2026, 11, 25)


def test_event_immutable(event):
    with pytest.raises(FrozenInstanceError):
        event.midnight_balance = Decimal("1")


def test_event_never_authorizes_release(event):
    assert event.release_authorized is False


def test_account_identity_preserved(state, event):
    updated = apply_daily_rollover(state, event)

    assert updated.account_scope_id == state.account_scope_id
    assert updated.server_id == state.server_id
    assert updated.account_currency == state.account_currency


@pytest.mark.parametrize("losses", [0, 1, 4, 10])
def test_consecutive_losses_preserved(state, event, losses):
    state = replace(state, consecutive_losses=losses)

    updated = apply_daily_rollover(state, event)

    assert updated.consecutive_losses == losses


@pytest.mark.parametrize(
    "pnl,balance",
    [
        ("100.25", "10100.25"),
        ("0", "10000.00"),
        ("-500.00", "9500.00"),
        ("-0.000000000000000001", "9999.999999999999999999"),
    ],
)
def test_exact_balance_reconciliation(
    state, event, pnl, balance
):
    state = replace(state, daily_pnl=Decimal(pnl))
    event = replace(
        event,
        midnight_balance=Decimal(balance),
    )

    updated = apply_daily_rollover(state, event)

    assert updated.day_start_balance == Decimal(balance)
    assert updated.daily_pnl == Decimal("0")


@pytest.mark.parametrize(
    "balance",
    ["9874.49", "9874.51", "10000.00", "11000.00"],
)
def test_balance_mismatch_blocked(state, event, balance):
    event = replace(
        event,
        midnight_balance=Decimal(balance),
    )

    with pytest.raises(
        TradingGuardRolloverError,
        match="MIDNIGHT_BALANCE_RECONCILIATION_REQUIRED",
    ):
        apply_daily_rollover(state, event)


@pytest.mark.parametrize(
    "field,value",
    [
        ("account_scope_id", OTHER_ACCOUNT_ID),
        ("server_id", "OTHER-SERVER"),
        ("account_currency", "EUR"),
    ],
)
def test_account_mismatch(state, event, field, value):
    event = replace(event, **{field: value})

    with pytest.raises(
        TradingGuardRolloverError,
        match="ROLLOVER_ACCOUNT_MISMATCH",
    ):
        apply_daily_rollover(state, event)


def test_revision_mismatch(state, event):
    event = replace(event, previous_revision=2)

    with pytest.raises(
        TradingGuardRolloverError,
        match="ROLLOVER_REVISION_MISMATCH",
    ):
        apply_daily_rollover(state, event)


@pytest.mark.parametrize("days", [-1, 0, 2, 7])
def test_invalid_day_sequence(state, event, days):
    target = state.balance_day + timedelta(days=days)

    boundary = datetime(
        target.year,
        target.month,
        target.day,
        tzinfo=PRAGUE,
    )

    event = replace(
        event,
        balance_day=target,
        boundary_at=boundary,
    )

    with pytest.raises(
        TradingGuardRolloverError,
        match="ROLLOVER_DAY_SEQUENCE_INVALID",
    ):
        apply_daily_rollover(state, event)


def test_replay_blocked(state, event):
    updated = apply_daily_rollover(state, event)

    with pytest.raises(
        TradingGuardRolloverError,
        match="ROLLOVER_REVISION_MISMATCH",
    ):
        apply_daily_rollover(updated, event)


def test_multiple_days_reconciled_sequentially(state, event):
    first = apply_daily_rollover(state, event)

    following = replace(
        event,
        previous_revision=first.revision,
        balance_day=date(2026, 11, 27),
        boundary_at=event.boundary_at + timedelta(days=1),
    )

    second = apply_daily_rollover(first, following)

    assert second.revision == 3
    assert second.daily_pnl == Decimal("0")
    assert second.consecutive_losses == 2
    assert second.day_start_balance == Decimal("9874.50")


@pytest.mark.parametrize(
    "previous_day,next_day,expected_hours",
    [
        (date(2026, 3, 28), date(2026, 3, 29), 24),
        (date(2026, 3, 29), date(2026, 3, 30), 23),
        (date(2026, 10, 24), date(2026, 10, 25), 24),
        (date(2026, 10, 25), date(2026, 10, 26), 25),
    ],
)
def test_daylight_saving_transition(
    state, event, previous_day, next_day, expected_hours
):
    previous_midnight = datetime(
        previous_day.year,
        previous_day.month,
        previous_day.day,
        tzinfo=PRAGUE,
    ).astimezone(timezone.utc)

    next_midnight = datetime(
        next_day.year,
        next_day.month,
        next_day.day,
        tzinfo=PRAGUE,
    ).astimezone(timezone.utc)

    assert next_midnight - previous_midnight == timedelta(
        hours=expected_hours
    )

    state = replace(
        state,
        balance_day=previous_day,
        observed_at=previous_midnight,
    )

    event = replace(
        event,
        balance_day=next_day,
        boundary_at=next_midnight,
    )

    updated = apply_daily_rollover(state, event)

    assert updated.balance_day == next_day
    assert updated.observed_at == next_midnight
    assert updated.consecutive_losses == 2


@pytest.mark.parametrize(
    "delta",
    [
        timedelta(seconds=1),
        timedelta(minutes=1),
        timedelta(hours=1),
        timedelta(microseconds=1),
    ],
)
def test_non_midnight_boundary_blocked(event, delta):
    with pytest.raises(
        TradingGuardRolloverError,
        match="BOUNDARY_NOT_MIDNIGHT",
    ):
        replace(
            event,
            boundary_at=event.boundary_at + delta,
        )


def test_boundary_day_mismatch(event):
    with pytest.raises(
        TradingGuardRolloverError,
        match="BOUNDARY_DAY_MISMATCH",
    ):
        replace(
            event,
            balance_day=date(2026, 11, 27),
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("account_scope_id", None),
        ("account_scope_id", "invalid"),
        ("server_id", None),
        ("server_id", ""),
        ("account_currency", "usd"),
        ("account_currency", "US"),
        ("account_currency", "US1"),
        ("previous_revision", 0),
        ("previous_revision", -1),
        ("previous_revision", True),
        ("previous_revision", 1.5),
        ("balance_day", "2026-11-26"),
        ("balance_day", datetime(2026, 11, 26)),
        ("midnight_balance", Decimal("0")),
        ("midnight_balance", Decimal("-1")),
        ("midnight_balance", Decimal("NaN")),
        ("midnight_balance", Decimal("Infinity")),
        ("midnight_balance", 9874.50),
        ("midnight_balance", None),
        ("boundary_at", None),
        ("boundary_at", datetime(2026, 11, 26)),
    ],
)
def test_invalid_event_fields(event, field, value):
    with pytest.raises(TradingGuardRolloverError):
        replace(event, **{field: value})


def test_invalid_state_type(event):
    with pytest.raises(
        TradingGuardRolloverError,
        match="RISK_STATE_INVALID",
    ):
        apply_daily_rollover(None, event)


def test_invalid_event_type(state):
    with pytest.raises(
        TradingGuardRolloverError,
        match="ROLLOVER_EVENT_INVALID",
    ):
        apply_daily_rollover(state, None)


def test_inexact_arithmetic_rejected(state, event):
    state = replace(
        state,
        day_start_balance=Decimal("1E+100"),
        daily_pnl=Decimal("-0.01"),
    )

    with pytest.raises(Inexact):
        apply_daily_rollover(state, event)
