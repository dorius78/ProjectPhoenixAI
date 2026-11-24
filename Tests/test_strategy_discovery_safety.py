import pytest

from Config import settings
from Core.strategy_discovery import StrategyDiscovery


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
