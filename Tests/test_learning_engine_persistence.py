from Database.database_manager import DatabaseManager
from Core.learning_engine import LearningEngine
from Core import core_system as core_system_module
from Config import settings
from Tests.strategy_validation_fixtures import approved_policy


CRITERIA = {
    "min_net_profit": 0,
    "min_win_rate": 50,
    "min_profit_factor": 1.0,
    "max_drawdown": 30,
    "min_trades": 20,
}
POLICY = approved_policy(CRITERIA)
STRATEGY = {"name": "persisted", "ema_fast": 10, "ema_slow": 30}
VALIDATION = {
    "valid": True,
    "decision": "VALID",
    "reasons": [],
    "policy_id": POLICY["policy_id"],
}


def make_database(tmp_path):
    return DatabaseManager(str(tmp_path / "learning.sqlite"))


def test_learned_strategy_survives_restart_under_same_policy(tmp_path):
    database = make_database(tmp_path)
    engine = LearningEngine(database, policy=POLICY)

    result = engine.learn(STRATEGY, VALIDATION)

    restarted = LearningEngine(database, policy=POLICY)
    assert result["learned"] is True
    assert restarted.get_learned_strategies() == [{
        "strategy": STRATEGY,
        "validation": VALIDATION,
    }]
    assert restarted.get_learning_history()[0]["decision"] == "LEARNED"
    assert restarted.get_learning_history()[0]["policy"] == POLICY


def test_policy_change_does_not_restore_old_learned_strategy(tmp_path):
    database = make_database(tmp_path)
    LearningEngine(database, policy=POLICY).learn(STRATEGY, VALIDATION)
    changed_criteria = dict(CRITERIA, min_net_profit=1)
    changed_policy = approved_policy(changed_criteria)

    restarted = LearningEngine(database, policy=changed_policy)

    assert restarted.get_learned_strategies() == []
    assert len(restarted.get_learning_history()) == 1


def test_rollback_is_append_only_and_survives_restart(tmp_path):
    database = make_database(tmp_path)
    engine = LearningEngine(database, policy=POLICY)
    engine.learn(STRATEGY, VALIDATION)

    rollback = engine.rollback(STRATEGY, reason="unit test rollback")
    restarted = LearningEngine(database, policy=POLICY)

    assert rollback["rolled_back"] is True
    assert restarted.get_learned_strategies() == []
    assert [event["decision"] for event in restarted.get_learning_history()] == [
        "LEARNED",
        "ROLLED_BACK",
    ]


def test_missing_policy_fails_closed_and_keeps_rejection_history(tmp_path):
    database = make_database(tmp_path)
    engine = LearningEngine(database, policy=None)

    result = engine.learn(STRATEGY, VALIDATION)
    restarted = LearningEngine(database, policy=None)

    assert result["learned"] is False
    assert result["decision"] == "REJECTED"
    assert restarted.get_learned_strategies() == []
    assert restarted.get_learning_history()[0]["decision"] == "REJECTED"


def test_non_finite_strategy_data_is_not_persisted_or_activated(tmp_path):
    database = make_database(tmp_path)
    engine = LearningEngine(database, policy=POLICY)

    result = engine.learn({"name": "invalid", "threshold": float("nan")}, VALIDATION)

    assert result["learned"] is False
    assert result["decision"] == "PERSISTENCE_FAILED"
    assert engine.get_learned_strategies() == []
    assert database.load_strategy_learning_events() == []


def test_learning_store_migrates_legacy_event_table(tmp_path):
    database = make_database(tmp_path)
    database.cursor.execute("""
        CREATE TABLE strategy_learning_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_version INTEGER NOT NULL,
            strategy_key TEXT NOT NULL,
            strategy_json TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            decision TEXT NOT NULL,
            policy_fingerprint TEXT,
            created_at TEXT NOT NULL
        )
    """)
    database.connection.commit()

    engine = LearningEngine(database, policy=POLICY)
    result = engine.learn(STRATEGY, VALIDATION)
    restarted = LearningEngine(database, policy=POLICY)

    columns = {
        row[1] for row in database.connection.execute(
            "PRAGMA table_info(strategy_learning_events)"
        )
    }
    assert result["learned"] is True
    assert "policy_json" in columns
    assert restarted.get_learned_strategies()[0]["strategy"] == STRATEGY


def test_tampered_policy_snapshot_cannot_restore_strategy(tmp_path):
    database = make_database(tmp_path)
    LearningEngine(database, policy=POLICY).learn(STRATEGY, VALIDATION)
    database.connection.execute(
        "UPDATE strategy_learning_events SET policy_json = '{}'"
    )
    database.connection.commit()

    restarted = LearningEngine(database, policy=POLICY)

    assert restarted.get_learned_strategies() == []


def test_core_system_rejects_and_persists_learning_without_cost_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "STRATEGY_VALIDATION_POLICY", POLICY)
    monkeypatch.setattr(
        core_system_module, "LIVE_DATABASE", str(tmp_path / "live.sqlite")
    )
    monkeypatch.setattr(
        core_system_module, "BACKTEST_DATABASE", str(tmp_path / "backtest.sqlite")
    )

    core = core_system_module.CoreSystem()
    result = core.learn_strategy_result(
        STRATEGY,
        {
            "net_profit": 100,
            "win_rate": 60,
            "profit_factor": 1.5,
            "max_drawdown": 20,
            "total_trades": 50,
            "max_drawdown_unit": "account_currency",
            "validation_context": POLICY["context"],
        },
        CRITERIA,
    )

    restarted = core_system_module.CoreSystem()

    assert result["validation"]["valid"] is False
    assert result["learning"]["learned"] is False
    assert restarted.get_learned_strategies() == []
    history = restarted.get_learning_history()
    assert len(history) == 1
    assert history[0]["decision"] == "REJECTED"
