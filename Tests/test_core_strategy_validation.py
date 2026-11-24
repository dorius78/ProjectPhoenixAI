from Core.core_system import CoreSystem
from Core.strategy_validator import StrategyValidator
from Tests.strategy_validation_fixtures import add_validation_context, approved_policy


def test_core_system_validate_strategy_result():
    core = CoreSystem()
    criteria = {
        "min_net_profit": 0,
        "min_win_rate": 50.0,
        "min_profit_factor": 1.0,
        "max_drawdown": 30,
        "min_trades": 20,
    }
    core.strategy_validator = StrategyValidator(approved_policy(criteria))
    result = core.validate_strategy_result(
        add_validation_context({
            "net_profit": 100,
            "win_rate": 60.0,
            "profit_factor": 1.50,
            "max_drawdown": 20,
            "total_trades": 50,
        }),
        criteria,
    )

    assert result["valid"] is True
    assert result["decision"] == "VALID"


def test_core_system_validate_strategy_result_rejects_invalid():
    core = CoreSystem()
    criteria = {
        "min_net_profit": 0,
        "min_win_rate": 50.0,
        "min_profit_factor": 1.0,
        "max_drawdown": 30,
        "min_trades": 20,
    }
    core.strategy_validator = StrategyValidator(approved_policy(criteria))
    result = core.validate_strategy_result(
        add_validation_context({
            "net_profit": -100,
            "win_rate": 30.0,
            "profit_factor": 0.70,
            "max_drawdown": 50,
            "total_trades": 5,
        }),
        criteria,
    )

    assert result["valid"] is False
    assert result["decision"] == "INVALID"
