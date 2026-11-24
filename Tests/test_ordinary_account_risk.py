from decimal import Decimal

import pytest

from Core.ordinary_account_risk import assess_ordinary_position


def assess(**overrides):
    inputs = {
        "equity": Decimal("1000"),
        "day_start_equity": Decimal("1000"),
        "risk_per_trade_percent": Decimal("1"),
        "daily_loss_percent": Decimal("3"),
        "loss_per_lot": Decimal("120"),
        "minimum_volume": Decimal("0.05"),
        "maximum_volume": Decimal("0.50"),
        "volume_step": Decimal("0.05"),
    }
    return assess_ordinary_position(**(inputs | overrides))


@pytest.mark.parametrize(
    "capital, volume", [("599.99", None), ("600", "0.05"), ("2400", "0.20"), ("100000", "0.50")]
)
def test_volume_scales_with_capital_within_instrument_limits(capital, volume):
    equity = Decimal(capital)
    result = assess(equity=equity, day_start_equity=equity)
    if volume is None:
        assert result is None
    else:
        assert result.volume == Decimal(volume)
        assert result.estimated_loss == Decimal(volume) * 120
        assert result.estimated_loss <= equity / 100


def test_configured_risk_and_daily_headroom_limit_position():
    assert assess(risk_per_trade_percent=Decimal("2")).volume == Decimal("0.15")
    result = assess(equity=Decimal("982"), risk_per_trade_percent=Decimal("5"))
    assert result.volume == Decimal("0.10")
    assert result.estimated_loss == Decimal("12")
    assert result.remaining_daily_headroom == 0
    assert assess(equity=Decimal("975.99")) is None
    assert assess(equity=Decimal("970")) is None


@pytest.mark.parametrize("override", [
    {"loss_per_lot": None}, {"equity": Decimal("NaN")},
    {"day_start_equity": Decimal("0")}, {"volume_step": Decimal("0")},
    {"daily_loss_percent": Decimal("101")}, {"maximum_volume": Decimal("0.04")},
])
def test_invalid_account_or_instrument_inputs_produce_no_proposal(override):
    assert assess(**override) is None
