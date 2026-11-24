from Core.core_system import CoreSystem
from Core.strategy_validator import StrategyValidator
from Tests.strategy_validation_fixtures import add_validation_context, approved_policy


def test_learn_validated_strategies_rejects_forged_validation_flag():
    core = CoreSystem()
    validated_results = [{
        "strategy": {"name": "forged_strategy"},
        "result": {"net_profit": 500},
        "validation": {"valid": True, "decision": "VALID", "reasons": []},
    }]

    learned = core.learn_validated_strategies(validated_results)

    assert learned == []
    assert core.learning_engine.get_learned_strategies() == []


def test_learn_validated_strategies_revalidates_against_approved_policy():
    core = CoreSystem()
    criteria = {
        "min_net_profit": 100,
        "min_win_rate": 50,
        "min_profit_factor": 1.2,
        "max_drawdown": 500,
        "min_trades": 30,
    }
    core.strategy_validator = StrategyValidator(approved_policy(criteria))
    validated_results = [{
        "strategy": {"name": "approved_strategy"},
        "result": add_validation_context({
            "net_profit": 500,
            "win_rate": 60,
            "profit_factor": 1.5,
            "max_drawdown": 200,
            "total_trades": 50,
        }),
        "criteria": criteria,
        "validation": {"valid": True, "decision": "VALID", "reasons": []},
    }]

    learned = core.learn_validated_strategies(validated_results)

    assert len(learned) == 1
    assert learned[0]["strategy"]["name"] == "approved_strategy"
    assert learned[0]["learning"]["learned"] is True
    assert len(core.learning_engine.get_learned_strategies()) == 1
