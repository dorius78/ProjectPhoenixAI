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
    "EMA_PERIOD",
    "STOP_LOSS_ATR",
    "TAKE_PROFIT_ATR",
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


def test_brain_worker_rejects_indicator_parameters():
    assert validate_research_parameters({"EMA_FAST": 7}) == {"EMA_FAST": 7}

    with pytest.raises(ValueError, match="UNSUPPORTED_PARAMETER"):
        evaluate_brain_isolated(
            parameters={"EMA_FAST": 7},
            analysis={"trend_bullish": True},
            risk={"risk_level": "BASSO"},
        )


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


def test_all_phoenix_weights_bind_in_isolated_brain():
    parameters = {
        "PHOENIX_WEIGHT_TREND": 1,
        "PHOENIX_WEIGHT_EMA": 2,
        "PHOENIX_WEIGHT_MACD": 3,
        "PHOENIX_WEIGHT_RSI": 4,
        "PHOENIX_WEIGHT_ADX": 5,
        "PHOENIX_WEIGHT_VOLUME": 6,
        "PHOENIX_WEIGHT_BOS": 7,
        "PHOENIX_WEIGHT_CHOCH": 8,
        "PHOENIX_WEIGHT_FVG": 9,
        "PHOENIX_WEIGHT_ORDER_BLOCK": 10,
        "PHOENIX_WEIGHT_LIQUIDITY": 11,
    }
    original = {
        key: getattr(settings, key)
        for key in parameters
    }
    analysis = {
        "trend_bullish": True,
        "ema_alignment_bullish": True,
        "macd_buy": True,
        "rsi": 20,
        "adx_strong": True,
        "volume_high": True,
        "bos_bullish": True,
        "choch_bullish": True,
        "fvg_bullish": True,
        "order_block_bullish": True,
        "liquidity_bullish": True,
    }

    result = evaluate_brain_isolated(
        parameters=parameters,
        analysis=analysis,
        risk={"risk_level": "BASSO"},
    )

    assert result["decision"]["bullish_score"] == sum(parameters.values())
    assert result["decision"]["bearish_score"] == 0
    assert result["parameters"] == parameters
    assert result["research_only"] is True
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False
    assert {
        key: getattr(settings, key)
        for key in parameters
    } == original


@pytest.mark.parametrize(("parameter", "value"), [
    ("EMA_FAST", 7.5),
    ("EMA_SLOW", 0),
    ("SMA_PERIOD", True),
    ("RSI_PERIOD", "6"),
    ("ATR_PERIOD", float("inf")),
    ("ADX_PERIOD", -1),
    ("MACD_FAST", 0),
    ("MACD_SLOW", 12.5),
    ("MACD_SIGNAL", float("nan")),
    ("BOLLINGER_PERIOD", 0),
    ("BOLLINGER_STD", 0),
])
def test_invalid_indicator_parameters_rejected(parameter, value):
    with pytest.raises(ValueError):
        validate_research_parameters({parameter: value})
