"""
PROJECT PHOENIX AI
Trading Guard Daily Rollover V1

Offline reconciliation contract.
No broker authentication or trading authorization.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, Inexact, localcontext
from zoneinfo import ZoneInfo

from Core.trading_guard_state import TradingGuardState
from Core.mt5_position_identity import (
    _validate_scope,
    _validate_token,
)


class TradingGuardRolloverError(ValueError):
    pass


@dataclass(frozen=True, slots=True, kw_only=True)
class DailyRolloverEvent:

    account_scope_id: str
    server_id: str
    account_currency: str

    previous_revision: int
    balance_day: date
    midnight_balance: Decimal
    boundary_at: datetime

    def __post_init__(self):

        try:
            scope = _validate_scope(
                self.account_scope_id
            )
        except (ValueError, TypeError) as exc:
            raise TradingGuardRolloverError(
                "ACCOUNT_SCOPE_INVALID"
            ) from exc

        if scope is None:
            raise TradingGuardRolloverError(
                "ACCOUNT_SCOPE_REQUIRED"
            )

        try:
            server = _validate_token(
                self.server_id,
                "server_id",
            )
        except (ValueError, TypeError) as exc:
            raise TradingGuardRolloverError(
                "SERVER_INVALID"
            ) from exc

        if server is None:
            raise TradingGuardRolloverError(
                "SERVER_REQUIRED"
            )

        currency = self.account_currency

        if (
            not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or currency != currency.upper()
        ):
            raise TradingGuardRolloverError(
                "ACCOUNT_CURRENCY_INVALID"
            )

        if (
            type(self.previous_revision) is not int
            or self.previous_revision < 1
        ):
            raise TradingGuardRolloverError(
                "PREVIOUS_REVISION_INVALID"
            )

        if type(self.balance_day) is not date:
            raise TradingGuardRolloverError(
                "BALANCE_DAY_INVALID"
            )

        if (
            not isinstance(self.midnight_balance, Decimal)
            or not self.midnight_balance.is_finite()
            or self.midnight_balance <= 0
        ):
            raise TradingGuardRolloverError(
                "MIDNIGHT_BALANCE_INVALID"
            )

        if (
            not isinstance(self.boundary_at, datetime)
            or self.boundary_at.utcoffset() is None
        ):
            raise TradingGuardRolloverError(
                "BOUNDARY_TIME_INVALID"
            )

        local_boundary = self.boundary_at.astimezone(
            timezone.utc
        ).astimezone(
            ZoneInfo("Europe/Prague")
        )

        if local_boundary.date() != self.balance_day:
            raise TradingGuardRolloverError(
                "BOUNDARY_DAY_MISMATCH"
            )

        if (
            local_boundary.hour != 0
            or local_boundary.minute != 0
            or local_boundary.second != 0
            or local_boundary.microsecond != 0
        ):
            raise TradingGuardRolloverError(
                "BOUNDARY_NOT_MIDNIGHT"
            )

    @property
    def release_authorized(self):
        return False


def apply_daily_rollover(
    state: TradingGuardState,
    event: DailyRolloverEvent,
) -> TradingGuardState:

    if not isinstance(state, TradingGuardState):
        raise TradingGuardRolloverError(
            "RISK_STATE_INVALID"
        )

    if not isinstance(event, DailyRolloverEvent):
        raise TradingGuardRolloverError(
            "ROLLOVER_EVENT_INVALID"
        )

    if (
        state.account_scope_id != event.account_scope_id
        or state.server_id != event.server_id
        or state.account_currency != event.account_currency
    ):
        raise TradingGuardRolloverError(
            "ROLLOVER_ACCOUNT_MISMATCH"
        )

    if event.previous_revision != state.revision:
        raise TradingGuardRolloverError(
            "ROLLOVER_REVISION_MISMATCH"
        )

    if event.balance_day != (
        state.balance_day + timedelta(days=1)
    ):
        raise TradingGuardRolloverError(
            "ROLLOVER_DAY_SEQUENCE_INVALID"
        )

    boundary = event.boundary_at.astimezone(
        timezone.utc
    )

    if boundary <= state.observed_at.astimezone(
        timezone.utc
    ):
        raise TradingGuardRolloverError(
            "ROLLOVER_TIME_NOT_INCREASING"
        )

    with localcontext() as ctx:
        ctx.prec = 64
        ctx.traps[Inexact] = True

        expected_balance = (
            state.day_start_balance
            + state.daily_pnl
        )

    if event.midnight_balance != expected_balance:
        raise TradingGuardRolloverError(
            "MIDNIGHT_BALANCE_RECONCILIATION_REQUIRED"
        )

    return replace(
        state,
        balance_day=event.balance_day,
        day_start_balance=event.midnight_balance,
        daily_pnl=Decimal("0"),
        consecutive_losses=state.consecutive_losses,
        observed_at=boundary,
        revision=state.revision + 1,
    )
