import pytest

from Config import settings
from Core.strategy_research_worker import (
    evaluate_brain_isolated,
    validate_research_parameters,
)


@pytest.mark.parametrize("weight", [0, 10, 20, 40])
def test_real_brain_parameter_binding(weight):
    original = settings.PHOENIX_WEIGHT_TREND

    result = evaluate_brain_isolated(
        parameters={"PHOENIX_WEIGHT_TREND": weight},
        analysis={"trend_bullish": True, "rsi": 50},
        risk={"risk_level": "BASSO"},
    )

    assert result["decision"]["bullish_score"] == weight
    assert result["decision"]["bearish_score"] == 0
    assert result["parameters"]["PHOENIX_WEIGHT_TREND"] == weight
    assert result["research_only"] is True
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False
    assert settings.PHOENIX_WEIGHT_TREND == original


@pytest.mark.parametrize("parameter", [
    "MODE",
    "MT5_DEMO_TRADING_ENABLED",
    "STRATEGY_VALIDATION_POLICY",
    "MAX_RISK",
    "MAX_DAILY_LOSS_PERCENT",
    "MAX_CONSECUTIVE_LOSSES",
    "START_BALANCE",
    "EMA_FAST",
    "UNKNOWN_PARAMETER",
])
def test_unsupported_parameters_rejected(parameter):
    with pytest.raises(ValueError):
        validate_research_parameters({parameter: 1})


@pytest.mark.parametrize("value", [
    True, False, None, "20", -1,
    float("nan"), float("inf"), float("-inf"),
])
def test_invalid_values_rejected(value):
    with pytest.raises(ValueError):
        validate_research_parameters({
            "PHOENIX_WEIGHT_TREND": value
        })


@pytest.mark.parametrize("parameters", [
    None, [], {}, "INVALID",
])
def test_invalid_parameter_container(parameters):
    with pytest.raises(ValueError):
        validate_research_parameters(parameters)


def test_multiple_weights():
    original_trend = settings.PHOENIX_WEIGHT_TREND
    original_ema = settings.PHOENIX_WEIGHT_EMA

    result = evaluate_brain_isolated(
        parameters={
            "PHOENIX_WEIGHT_TREND": 30,
            "PHOENIX_WEIGHT_EMA": 15,
        },
        analysis={
            "trend_bullish": True,
            "ema_alignment_bullish": True,
            "rsi": 50,
        },
        risk={"risk_level": "BASSO"},
    )

    assert result["decision"]["bullish_score"] == 45
    assert settings.PHOENIX_WEIGHT_TREND == original_trend
    assert settings.PHOENIX_WEIGHT_EMA == original_ema
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False
