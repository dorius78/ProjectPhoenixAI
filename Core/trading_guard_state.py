"""PROJECT PHOENIX AI - Trading Guard State V1.

Offline risk state contract.
No broker verification or operational authorization.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from Core.mt5_position_identity import (
    _validate_scope,
    _validate_token,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TradingGuardState:
    account_scope_id: str
    server_id: str
    account_currency: str
    balance_day: date
    day_start_balance: Decimal
    daily_pnl: Decimal
    consecutive_losses: int
    observed_at: datetime
    revision: int

    def __post_init__(self):
        if _validate_scope(self.account_scope_id) is None:
            raise ValueError("ACCOUNT_SCOPE_REQUIRED")

        if _validate_token(self.server_id, "server_id") is None:
            raise ValueError("SERVER_REQUIRED")

        currency = self.account_currency

        if (
            not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or currency != currency.upper()
        ):
            raise ValueError("ACCOUNT_CURRENCY_INVALID")

        if type(self.balance_day) is not date:
            raise ValueError("BALANCE_DAY_INVALID")

        if (
            not isinstance(self.observed_at, datetime)
            or self.observed_at.utcoffset() is None
        ):
            raise ValueError("OBSERVED_TIME_INVALID")

        local_day = self.observed_at.astimezone(
            ZoneInfo("Europe/Prague")
        ).date()

        if local_day != self.balance_day:
            raise ValueError("BALANCE_DAY_MISMATCH")

        for amount in (
            self.day_start_balance,
            self.daily_pnl,
        ):
            if (
                not isinstance(amount, Decimal)
                or not amount.is_finite()
            ):
                raise ValueError("MONETARY_VALUE_INVALID")

        if self.day_start_balance <= 0:
            raise ValueError("START_BALANCE_INVALID")

        if (
            type(self.consecutive_losses) is not int
            or self.consecutive_losses < 0
        ):
            raise ValueError("LOSS_COUNTER_INVALID")

        if (
            type(self.revision) is not int
            or self.revision < 1
        ):
            raise ValueError("REVISION_INVALID")

    @property
    def release_authorized(self):
        return False
