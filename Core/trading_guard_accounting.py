"""PROJECT PHOENIX AI - Trading Guard Accounting V1.

Deterministic offline risk accounting.
No broker verification or operational authorization.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, localcontext, Inexact
from zoneinfo import ZoneInfo

from Core.trading_guard_state import TradingGuardState
from Core.mt5_position_identity import (
    _validate_scope,
    _validate_token,
)


class TradingGuardAccountingError(ValueError):
    """Risk accounting cannot be safely applied."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ClosedTradeRiskEvent:
    account_scope_id: str
    server_id: str
    account_currency: str
    trade_id: str
    net_pnl: Decimal
    closed_at: datetime

    def __post_init__(self):
        if _validate_scope(self.account_scope_id) is None:
            raise TradingGuardAccountingError(
                "ACCOUNT_SCOPE_REQUIRED"
            )

        if _validate_token(self.server_id, "server_id") is None:
            raise TradingGuardAccountingError(
                "SERVER_REQUIRED"
            )

        if (
            not isinstance(self.trade_id, str)
            or not self.trade_id
            or self.trade_id != self.trade_id.strip()
            or len(self.trade_id) > 256
            or not self.trade_id.isprintable()
        ):
            raise TradingGuardAccountingError(
                "TRADE_ID_INVALID"
            )

        currency = self.account_currency

        if (
            not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or currency != currency.upper()
        ):
            raise TradingGuardAccountingError(
                "ACCOUNT_CURRENCY_INVALID"
            )

        if (
            not isinstance(self.net_pnl, Decimal)
            or not self.net_pnl.is_finite()
        ):
            raise TradingGuardAccountingError(
                "NET_PNL_INVALID"
            )

        if (
            not isinstance(self.closed_at, datetime)
            or self.closed_at.utcoffset() is None
        ):
            raise TradingGuardAccountingError(
                "CLOSE_TIME_INVALID"
            )

    @property
    def release_authorized(self):
        return False


def apply_closed_trade(
    state: TradingGuardState,
    event: ClosedTradeRiskEvent,
) -> TradingGuardState:
    """Calculate the next state without mutating the input.

    The caller must enforce persistent trade idempotency.
    Cross-day events require separate reconciliation.
    """

    if not isinstance(state, TradingGuardState):
        raise TradingGuardAccountingError(
            "RISK_STATE_INVALID"
        )

    if not isinstance(event, ClosedTradeRiskEvent):
        raise TradingGuardAccountingError(
            "TRADE_EVENT_INVALID"
        )

    if (
        state.account_scope_id != event.account_scope_id
        or state.server_id != event.server_id
        or state.account_currency != event.account_currency
    ):
        raise TradingGuardAccountingError(
            "TRADE_ACCOUNT_MISMATCH"
        )

    closed_at = event.closed_at.astimezone(timezone.utc)
    observed_at = state.observed_at.astimezone(timezone.utc)

    if closed_at <= observed_at:
        raise TradingGuardAccountingError(
            "TRADE_TIME_NOT_INCREASING"
        )

    close_day = closed_at.astimezone(
        ZoneInfo("Europe/Prague")
    ).date()

    if close_day != state.balance_day:
        raise TradingGuardAccountingError(
            "DAY_RECONCILIATION_REQUIRED"
        )

    with localcontext() as ctx:
        ctx.prec = 64
        ctx.traps[Inexact] = True

        daily_pnl = state.daily_pnl + event.net_pnl

    if event.net_pnl < 0:
        consecutive_losses = state.consecutive_losses + 1

    elif event.net_pnl > 0:
        consecutive_losses = 0

    else:
        consecutive_losses = state.consecutive_losses

    return replace(
        state,
        daily_pnl=daily_pnl,
        consecutive_losses=consecutive_losses,
        observed_at=closed_at,
        revision=state.revision + 1,
    )
