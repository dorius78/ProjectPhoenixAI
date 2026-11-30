"""Offline tests for deterministic Trading Guard accounting."""

from dataclasses import replace, FrozenInstanceError
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, Inexact

import pytest

from Core.trading_guard_state import TradingGuardState

from Core.trading_guard_accounting import (
    ClosedTradeRiskEvent,
    TradingGuardAccountingError,
    apply_closed_trade,
)


ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440003"
OTHER_ACCOUNT_ID = "550e8400-e29b-41d4-a716-446655440004"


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
            2026, 11, 25, 10, 0,
            tzinfo=timezone.utc,
        ),
        revision=1,
    )


@pytest.fixture
def event(state):
    return ClosedTradeRiskEvent(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
        account_currency=state.account_currency,
        trade_id="TEST-CLOSE-001",
        net_pnl=Decimal("-50.25"),
        closed_at=state.observed_at + timedelta(minutes=1),
    )


def test_loss_accounting(state, event):
    result = apply_closed_trade(state, event)

    assert result.daily_pnl == Decimal("-175.75")
    assert result.consecutive_losses == 3
    assert result.revision == 2
    assert result.observed_at == event.closed_at
    assert result.release_authorized is False


def test_profit_accounting(state, event):
    event = replace(
        event,
        net_pnl=Decimal("150.50"),
    )

    result = apply_closed_trade(state, event)

    assert result.daily_pnl == Decimal("25.00")
    assert result.consecutive_losses == 0


def test_break_even_preserves_losses(state, event):
    event = replace(
        event,
        net_pnl=Decimal("0"),
    )

    result = apply_closed_trade(state, event)

    assert result.daily_pnl == state.daily_pnl
    assert result.consecutive_losses == 2
    assert result.revision == 2


def test_original_state_unchanged(state, event):
    apply_closed_trade(state, event)

    assert state.daily_pnl == Decimal("-125.50")
    assert state.consecutive_losses == 2
    assert state.revision == 1


def test_account_fields_preserved(state, event):
    result = apply_closed_trade(state, event)

    assert result.account_scope_id == state.account_scope_id
    assert result.server_id == state.server_id
    assert result.account_currency == state.account_currency
    assert result.balance_day == state.balance_day
    assert result.day_start_balance == state.day_start_balance


def test_event_immutable(event):
    with pytest.raises(FrozenInstanceError):
        event.net_pnl = Decimal("0")


def test_event_never_authorizes_release(event):
    assert event.release_authorized is False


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
        TradingGuardAccountingError,
        match="TRADE_ACCOUNT_MISMATCH",
    ):
        apply_closed_trade(state, event)


@pytest.mark.parametrize("minutes", [0, -1, -60])
def test_invalid_event_order(state, event, minutes):
    event = replace(
        event,
        closed_at=state.observed_at
        + timedelta(minutes=minutes),
    )

    with pytest.raises(
        TradingGuardAccountingError,
        match="TRADE_TIME_NOT_INCREASING",
    ):
        apply_closed_trade(state, event)


def test_cross_day_blocked(state, event):
    event = replace(
        event,
        closed_at=state.observed_at + timedelta(days=1),
    )

    with pytest.raises(
        TradingGuardAccountingError,
        match="DAY_RECONCILIATION_REQUIRED",
    ):
        apply_closed_trade(state, event)


def test_prague_midnight_blocked(state, event):
    state = replace(
        state,
        observed_at=datetime(
            2026, 11, 25, 22, 59,
            tzinfo=timezone.utc,
        ),
    )

    event = replace(
        event,
        closed_at=datetime(
            2026, 11, 25, 23, 0,
            tzinfo=timezone.utc,
        ),
    )

    with pytest.raises(
        TradingGuardAccountingError,
        match="DAY_RECONCILIATION_REQUIRED",
    ):
        apply_closed_trade(state, event)


def test_same_event_time_replay_blocked(state, event):
    result = apply_closed_trade(state, event)

    with pytest.raises(
        TradingGuardAccountingError,
        match="TRADE_TIME_NOT_INCREASING",
    ):
        apply_closed_trade(result, event)


def test_multiple_losses(state, event):
    first = apply_closed_trade(state, event)

    second_event = replace(
        event,
        trade_id="TEST-CLOSE-002",
        net_pnl=Decimal("-24.25"),
        closed_at=event.closed_at + timedelta(minutes=1),
    )

    second = apply_closed_trade(first, second_event)

    assert second.daily_pnl == Decimal("-200.00")
    assert second.consecutive_losses == 4
    assert second.revision == 3


def test_exact_decimal_arithmetic(state, event):
    state = replace(
        state,
        daily_pnl=Decimal("-0.1"),
    )

    event = replace(
        event,
        net_pnl=Decimal("-0.2"),
    )

    result = apply_closed_trade(state, event)

    assert result.daily_pnl == Decimal("-0.3")


def test_inexact_arithmetic_rejected(state, event):
    state = replace(
        state,
        daily_pnl=Decimal("1E+100"),
    )

    event = replace(
        event,
        net_pnl=Decimal("0.01"),
    )

    with pytest.raises(Inexact):
        apply_closed_trade(state, event)


@pytest.mark.parametrize(
    "field,value",
    [
        ("account_scope_id", None),
        ("account_scope_id", "invalid"),
        ("server_id", None),
        ("server_id", ""),
        ("trade_id", None),
        ("trade_id", ""),
        ("trade_id", " leading-space"),
        ("trade_id", "trailing-space "),
        ("trade_id", "invalid\nidentifier"),
        ("trade_id", "X" * 257),
        ("account_currency", None),
        ("account_currency", "usd"),
        ("account_currency", "US1"),
        ("net_pnl", None),
        ("net_pnl", -50.25),
        ("net_pnl", Decimal("NaN")),
        ("net_pnl", Decimal("Infinity")),
        ("closed_at", None),
        ("closed_at", datetime(2026, 11, 25)),
    ],
)
def test_invalid_event(event, field, value):
    with pytest.raises((ValueError, TypeError)):
        replace(event, **{field: value})


def test_invalid_state_type(event):
    with pytest.raises(
        TradingGuardAccountingError,
        match="RISK_STATE_INVALID",
    ):
        apply_closed_trade(None, event)


def test_invalid_event_type(state):
    with pytest.raises(
        TradingGuardAccountingError,
        match="TRADE_EVENT_INVALID",
    ):
        apply_closed_trade(state, None)
