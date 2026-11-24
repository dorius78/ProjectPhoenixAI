"""Offline position sizing for an ordinary trading account."""

from dataclasses import dataclass
from decimal import Decimal, DecimalException, ROUND_FLOOR


@dataclass(frozen=True, slots=True)
class OrdinaryPositionAssessment:
    volume: Decimal
    estimated_loss: Decimal
    remaining_daily_headroom: Decimal


def assess_ordinary_position(
    *,
    equity: Decimal,
    day_start_equity: Decimal,
    risk_per_trade_percent: Decimal,
    daily_loss_percent: Decimal,
    loss_per_lot: Decimal,
    minimum_volume: Decimal,
    maximum_volume: Decimal,
    volume_step: Decimal,
) -> OrdinaryPositionAssessment | None:
    """Size a simulated position from positive inputs in account currency.

    The loss per lot includes estimated costs. The daily loss allowance is
    based on start-of-day equity and the per-position allowance on current
    equity. None means no usable proposal. This does not authorize orders.
    """
    amounts = (
        equity, day_start_equity, risk_per_trade_percent, daily_loss_percent,
        loss_per_lot, minimum_volume, maximum_volume, volume_step,
    )
    if not all(isinstance(value, Decimal) and value.is_finite() and value > 0
               for value in amounts):
        return None
    if max(risk_per_trade_percent, daily_loss_percent) > 100 or minimum_volume > maximum_volume:
        return None

    try:
        daily_floor = day_start_equity * (1 - daily_loss_percent / 100)
        daily_headroom = equity - daily_floor
        budget = min(equity * risk_per_trade_percent / 100, daily_headroom)
        raw_volume = min(budget / loss_per_lot, maximum_volume)
        steps = (raw_volume / volume_step).to_integral_value(rounding=ROUND_FLOOR)
        volume = steps * volume_step
        estimated_loss = volume * loss_per_lot
        if volume < minimum_volume or volume > maximum_volume or estimated_loss > budget:
            return None
        return OrdinaryPositionAssessment(volume, estimated_loss, daily_headroom - estimated_loss)
    except DecimalException:
        return None
