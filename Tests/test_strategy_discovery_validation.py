from Core.core_system import CoreSystem
from Core.strategy_validator import StrategyValidator
from Tests.strategy_validation_fixtures import add_validation_context, approved_policy


CRITERIA = {
    "min_net_profit": 0,
    "min_win_rate": 50.0,
    "min_profit_factor": 1.0,
    "max_drawdown": 30,
    "min_trades": 20,
}


def test_core_system_strategy_validator_accepts_discovery_result():
    core = CoreSystem()
    core.strategy_validator = StrategyValidator(approved_policy(CRITERIA))

    result = add_validation_context({
        "net_profit": 100,
        "win_rate": 60.0,
        "profit_factor": 1.50,
        "max_drawdown": 20,
        "total_trades": 50,
    })

    validation = core.strategy_validator.validate(result, CRITERIA)

    assert validation["valid"] is True
    assert validation["decision"] == "VALID"


def test_core_system_strategy_validator_rejects_bad_discovery_result():
    core = CoreSystem()
    core.strategy_validator = StrategyValidator(approved_policy(CRITERIA))

    result = add_validation_context({
        "net_profit": -100,
        "win_rate": 30.0,
        "profit_factor": 0.70,
        "max_drawdown": 50,
        "total_trades": 5,
    })

    validation = core.strategy_validator.validate(result, CRITERIA)

    assert validation["valid"] is False
    assert validation["decision"] == "INVALID"
