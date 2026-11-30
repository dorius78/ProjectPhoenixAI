"""Offline tests for persistent Trading Guard state."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from Core.trading_guard_state import TradingGuardState


@pytest.fixture
def state():
    return TradingGuardState(
        account_scope_id="550e8400-e29b-41d4-a716-446655440000",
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


def test_valid_state(state):
    assert state.day_start_balance == Decimal("10000.00")
    assert state.daily_pnl == Decimal("-125.50")
    assert state.consecutive_losses == 2
    assert state.revision == 1
    assert state.release_authorized is False


def test_state_is_immutable(state):
    with pytest.raises(FrozenInstanceError):
        state.consecutive_losses = 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("account_scope_id", None),
        ("account_scope_id", ""),
        ("server_id", None),
        ("server_id", ""),
        ("account_currency", None),
        ("account_currency", "usd"),
        ("account_currency", "US"),
        ("account_currency", "US1"),
        ("account_currency", "USDD"),
        ("balance_day", "2026-11-25"),
        ("balance_day", date(2026, 11, 24)),
        ("observed_at", None),
        ("observed_at", datetime(2026, 11, 25)),
        ("day_start_balance", Decimal("0")),
        ("day_start_balance", Decimal("-1")),
        ("day_start_balance", Decimal("NaN")),
        ("day_start_balance", Decimal("Infinity")),
        ("day_start_balance", 10000.0),
        ("daily_pnl", Decimal("NaN")),
        ("daily_pnl", Decimal("Infinity")),
        ("daily_pnl", -125.50),
        ("consecutive_losses", -1),
        ("consecutive_losses", True),
        ("consecutive_losses", 1.5),
        ("consecutive_losses", None),
        ("revision", 0),
        ("revision", -1),
        ("revision", True),
        ("revision", 1.5),
    ],
)
def test_invalid_state(state, field, value):
    with pytest.raises((ValueError, TypeError)):
        replace(state, **{field: value})


@pytest.mark.parametrize(
    "observed_at,balance_day",
    [
        (
            datetime(
                2026, 1, 15, 23, 0,
                tzinfo=timezone.utc,
            ),
            date(2026, 1, 16),
        ),
        (
            datetime(
                2026, 7, 15, 22, 0,
                tzinfo=timezone.utc,
            ),
            date(2026, 7, 16),
        ),
    ],
)
def test_ftmo_midnight(state, observed_at, balance_day):
    updated = replace(
        state,
        observed_at=observed_at,
        balance_day=balance_day,
    )

    assert updated.balance_day == balance_day

    with pytest.raises(ValueError):
        replace(
            updated,
            balance_day=observed_at.date(),
        )


@pytest.mark.parametrize(
    "pnl",
    [
        Decimal("0"),
        Decimal("150.25"),
        Decimal("-500.75"),
    ],
)
def test_signed_daily_pnl(state, pnl):
    updated = replace(state, daily_pnl=pnl)
    assert updated.daily_pnl == pnl
    assert updated.release_authorized is False


def test_revision_preserved(state):
    updated = replace(state, revision=2)
    assert state.revision == 1
    assert updated.revision == 2
    assert updated.release_authorized is False
