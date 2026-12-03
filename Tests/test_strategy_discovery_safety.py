import pytest

from Config import settings
from Core.strategy_discovery import StrategyDiscovery
from Core.strategy_research_worker import (
    BRAIN_PARAMETERS,
    INDICATOR_PARAMETERS,
    SUPPORTED_PARAMETERS,
    validate_research_parameters,
)


@pytest.mark.parametrize(
    "key,value",
    [
        ("MODE", "LIVE"),
        ("MT5_DEMO_TRADING_ENABLED", True),
        ("MAX_RISK", 99.0),
        ("MAX_DAILY_LOSS_PERCENT", 100.0),
        ("COMMISSION", 0.0),
        ("SLIPPAGE", 0.0),
        ("STRATEGY_VALIDATION_POLICY", {"policy_id": "bypass"}),
        ("START_BALANCE", 999999),
    ],
)
def test_discovery_cannot_tune_runtime_risk_or_validation_settings(key, value):
    original = getattr(settings, key)

    with pytest.raises(ValueError, match="non autorizzato"):
        StrategyDiscovery().apply_parameters({key: value})

    assert getattr(settings, key) == original


def test_discovery_parameter_updates_are_atomic():
    original = settings.PHOENIX_MIN_CONFIDENCE

    with pytest.raises(ValueError, match="non autorizzato"):
        StrategyDiscovery().apply_parameters({
            "PHOENIX_MIN_CONFIDENCE": 80,
            "MODE": "LIVE",
        })

    assert settings.PHOENIX_MIN_CONFIDENCE == original
    assert settings.MODE == "DEMO"


@pytest.mark.parametrize(
    "key,value",
    [
        ("PHOENIX_MIN_CONFIDENCE", True),
        ("PHOENIX_MIN_CONFIDENCE", float("nan")),
        ("PHOENIX_MIN_CONFIDENCE", 101),
        ("EMA_PERIOD", 0),
        ("EMA_PERIOD", 20.5),
    ],
)
def test_discovery_rejects_invalid_tunable_values(key, value):
    original = getattr(settings, key)

    with pytest.raises(ValueError):
        StrategyDiscovery().apply_parameters({key: value})

    assert getattr(settings, key) == original


def test_discovery_rejects_protected_parameter_space_before_evaluation():
    with pytest.raises(ValueError, match="non autorizzato"):
        StrategyDiscovery.validate_parameter_space({"MT5_DEMO_TRADING_ENABLED": [True]})


def test_discovery_accepts_strategy_parameters_and_restores_them():
    discovery = StrategyDiscovery()
    original = settings.PHOENIX_MIN_CONFIDENCE

    discovery.validate_parameter_space({"PHOENIX_MIN_CONFIDENCE": [30, 60]})
    discovery.apply_parameters({"PHOENIX_MIN_CONFIDENCE": 30})
    assert settings.PHOENIX_MIN_CONFIDENCE == 30

    discovery.restore_parameters({"PHOENIX_MIN_CONFIDENCE": original})
    assert settings.PHOENIX_MIN_CONFIDENCE == original


def test_all_22_research_parameters_are_discovery_compatible():
    parameters = {key: 1 for key in BRAIN_PARAMETERS}
    parameters.update({
        "EMA_FAST": 10,
        "EMA_SLOW": 20,
        "SMA_PERIOD": 15,
        "RSI_PERIOD": 11,
        "ATR_PERIOD": 10,
        "ADX_PERIOD": 12,
        "MACD_FAST": 5,
        "MACD_SLOW": 15,
        "MACD_SIGNAL": 3,
        "BOLLINGER_PERIOD": 18,
        "BOLLINGER_STD": 1.5,
    })

    assert len(BRAIN_PARAMETERS) == 11
    assert len(INDICATOR_PARAMETERS) == 11
    assert set(parameters) == SUPPORTED_PARAMETERS
    assert SUPPORTED_PARAMETERS <= StrategyDiscovery.TUNABLE_PARAMETERS
    assert validate_research_parameters(parameters) == parameters
    assert StrategyDiscovery._validate_parameter_updates(parameters) == parameters
    StrategyDiscovery.validate_parameter_space({
        key: [value]
        for key, value in parameters.items()
    })


def test_period_parameter_space_validates_combinations_not_defaults():
    StrategyDiscovery.validate_parameter_space({
        "EMA_FAST": [60],
        "EMA_SLOW": [70],
        "MACD_FAST": [30],
        "MACD_SLOW": [40],
        "BOLLINGER_STD": [1.25],
    })

    with pytest.raises(ValueError):
        StrategyDiscovery.validate_parameter_space({
            "EMA_FAST": [40, 60],
            "EMA_SLOW": [50, 70],
        })


@pytest.mark.parametrize("parameters", [
    {"EMA_FAST": 50, "EMA_SLOW": 50},
    {"MACD_FAST": 26, "MACD_SLOW": 26},
])
def test_invalid_period_combinations_rejected(parameters):
    with pytest.raises(ValueError, match="INVALID_PARAMETER_COMBINATION"):
        validate_research_parameters(parameters)

    with pytest.raises(ValueError):
        StrategyDiscovery._validate_parameter_updates(parameters)

    with pytest.raises(ValueError):
        StrategyDiscovery.validate_parameter_space({
            key: [value]
            for key, value in parameters.items()
        })
