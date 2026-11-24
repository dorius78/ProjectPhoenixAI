from Core.core_system import CoreSystem
from Core.strategy_validator import StrategyValidator
from Tests.strategy_validation_fixtures import add_validation_context, approved_policy


def test_core_system_learns_validated_strategy():
    core = CoreSystem()
    criteria = {
        "min_net_profit": 0,
        "min_win_rate": 50.0,
        "min_profit_factor": 1.0,
        "max_drawdown": 30,
        "min_trades": 20,
    }
    core.strategy_validator = StrategyValidator(approved_policy(criteria))
    strategy = {"name": "strategy_a", "ema_fast": 10, "ema_slow": 30}

    result = core.learn_strategy_result(
        strategy,
        add_validation_context({
            "net_profit": 100,
            "win_rate": 60.0,
            "profit_factor": 1.50,
            "max_drawdown": 20,
            "total_trades": 50,
        }),
        criteria,
    )

    assert result["validation"]["valid"] is True
    assert result["learning"]["learned"] is True
    assert result["learning"]["decision"] == "LEARNED"


def test_core_system_rejects_invalid_strategy():
    core = CoreSystem()
    criteria = {
        "min_net_profit": 0,
        "min_win_rate": 50.0,
        "min_profit_factor": 1.0,
        "max_drawdown": 30,
        "min_trades": 20,
    }
    core.strategy_validator = StrategyValidator(approved_policy(criteria))

    result = core.learn_strategy_result(
        {"name": "bad_strategy"},
        add_validation_context({
            "net_profit": -100,
            "win_rate": 30.0,
            "profit_factor": 0.70,
            "max_drawdown": 50,
            "total_trades": 5,
        }),
        criteria,
    )

    assert result["validation"]["valid"] is False
    assert result["learning"]["learned"] is False
    assert result["learning"]["decision"] == "REJECTED"
