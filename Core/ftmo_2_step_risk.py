"""Offline loss limits for the FTMO 2-Step CFD account profile."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class FTMOPhase(Enum):
    CHALLENGE = "CHALLENGE"
    VERIFICATION = "VERIFICATION"
    ACCOUNT = "ACCOUNT"


@dataclass(frozen=True, slots=True)
class FTMOObjectivesAssessment:
    target_balance: Decimal | None
    trading_days: int
    minimum_trading_days: int | None
    objectives_met: bool | None


def assess_ftmo_2_step_objectives(
    *,
    phase: FTMOPhase,
    initial_capital: Decimal,
    balance: Decimal,
    open_positions: int,
    phase_openings: tuple[datetime, ...],
) -> FTMOObjectivesAssessment | None:
    """Check target and trading days using opening times scoped to the phase.

    None as a result means unusable inputs. On the FTMO Account these two
    objectives do not apply. Loss limits and other rules are assessed separately.
    """
    if (
        not isinstance(phase, FTMOPhase)
        or type(open_positions) is not int
        or open_positions < 0
        or not isinstance(phase_openings, tuple)
        or not all(isinstance(value, Decimal) and value.is_finite()
                   for value in (initial_capital, balance))
        or initial_capital <= 0
    ):
        return None

    days = set()
    try:
        trading_zone = ZoneInfo("Europe/Prague")
        for opened_at in phase_openings:
            if not isinstance(opened_at, datetime) or opened_at.utcoffset() is None:
                return None
            days.add(opened_at.astimezone(trading_zone).date())
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None

    if phase is FTMOPhase.ACCOUNT:
        return FTMOObjectivesAssessment(None, len(days), None, None)

    multiplier = Decimal("1.10") if phase is FTMOPhase.CHALLENGE else Decimal("1.05")
    target = initial_capital * multiplier
    minimum_days = 4
    return FTMOObjectivesAssessment(
        target_balance=target,
        trading_days=len(days),
        minimum_trading_days=minimum_days,
        objectives_met=(balance >= target and open_positions == 0 and len(days) >= minimum_days),
    )


@dataclass(frozen=True, slots=True)
class FTMOLossAssessment:
    daily_floor: Decimal
    total_floor: Decimal
    daily_headroom: Decimal
    total_headroom: Decimal

    @property
    def daily_breached(self) -> bool:
        return self.daily_headroom < 0

    @property
    def total_breached(self) -> bool:
        return self.total_headroom < 0

    @property
    def has_loss_headroom(self) -> bool:
        return self.daily_headroom > 0 and self.total_headroom > 0

    def project_order_loss(self, additional_loss: Decimal) -> "FTMOLossAssessment | None":
        """Project a same-day equity drop, including additional order costs.

        Supply a loss estimate in account currency. The result describes a
        simulated scenario and does not authorize an order.
        """
        if (
            not isinstance(additional_loss, Decimal)
            or not additional_loss.is_finite()
            or additional_loss < 0
        ):
            return None

        return replace(
            self,
            daily_headroom=self.daily_headroom - additional_loss,
            total_headroom=self.total_headroom - additional_loss,
        )


def assess_ftmo_2_step_loss(
    *,
    initial_capital: Decimal,
    day_start_balance: Decimal,
    equity: Decimal,
) -> FTMOLossAssessment | None:
    """Assess supplied account values in the same currency.

    Use the initial capital as day_start_balance on day one, otherwise
    supply the balance at 00:00 CE(S)T. Supply equity inclusive of floating
    P&L, swaps and commissions. None means the assessment is unavailable.
    Positive headroom alone does not authorize an opening.
    """
    if not all(
        isinstance(value, Decimal) and value.is_finite()
        for value in (initial_capital, day_start_balance, equity)
    ) or initial_capital <= 0:
        return None

    daily_floor = day_start_balance - initial_capital * Decimal("0.05")
    total_floor = initial_capital * Decimal("0.90")
    return FTMOLossAssessment(
        daily_floor=daily_floor,
        total_floor=total_floor,
        daily_headroom=equity - daily_floor,
        total_headroom=equity - total_floor,
    )


def assess_ftmo_2_step_snapshot(
    *,
    initial_capital: Decimal,
    day_start_balance: Decimal,
    balance_day: date,
    equity: Decimal,
    equity_at: datetime,
    evaluated_at: datetime,
    max_equity_age: timedelta,
) -> FTMOLossAssessment | None:
    """Assess equity from the current CE(S)T day using an explicit age limit.

    The caller supplies the midnight balance and its FTMO calendar day.
    This verifies temporal consistency, not the source of either value.
    """
    if (
        type(balance_day) is not date
        or not isinstance(max_equity_age, timedelta)
        or max_equity_age <= timedelta(0)
        or not isinstance(equity_at, datetime)
        or not isinstance(evaluated_at, datetime)
    ):
        return None

    try:
        if equity_at.utcoffset() is None or evaluated_at.utcoffset() is None:
            return None
        captured = equity_at.astimezone(timezone.utc)
        evaluated = evaluated_at.astimezone(timezone.utc)
        trading_zone = ZoneInfo("Europe/Prague")
        capture_day = captured.astimezone(trading_zone).date()
        evaluation_day = evaluated.astimezone(trading_zone).date()
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None

    if (
        not timedelta(0) <= evaluated - captured <= max_equity_age
        or capture_day != evaluation_day
        or balance_day != evaluation_day
    ):
        return None

    return assess_ftmo_2_step_loss(
        initial_capital=initial_capital,
        day_start_balance=day_start_balance,
        equity=equity,
    )
