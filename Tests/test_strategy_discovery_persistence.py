import pytest

from Database.database_manager import DatabaseManager


RESULTS = [{
    "strategy": {"PHOENIX_MIN_CONFIDENCE": 60},
    "result": {"net_profit": 12.5},
    "discovery_run_id": "run-1",
}]


def test_discovery_run_survives_database_restart(tmp_path):
    path = tmp_path / "discovery.sqlite"
    first = DatabaseManager(str(path))
    first.save_strategy_discovery_run("run-1", RESULTS, created_at="2026-11-19T00:00:00Z")
    first.close()

    restarted = DatabaseManager(str(path))
    try:
        assert restarted.load_strategy_discovery_runs() == [{
            "event_id": 1,
            "run_id": "run-1",
            "results": RESULTS,
            "created_at": "2026-11-19T00:00:00Z",
            "rolled_back": False,
        }]
    finally:
        restarted.close()


def test_discovery_rollback_is_append_only_and_persists_after_restart(tmp_path):
    path = tmp_path / "discovery-rollback.sqlite"
    database = DatabaseManager(str(path))
    database.save_strategy_discovery_run("run-1", RESULTS)
    database.close()

    restarted = DatabaseManager(str(path))
    try:
        restarted.rollback_strategy_discovery_run("run-1", "invalid validation")
        assert restarted.load_strategy_discovery_runs() == []
        assert restarted.load_strategy_discovery_runs(include_rolled_back=True)[0]["rolled_back"] is True
        assert restarted.connection.execute(
            "SELECT event_type FROM strategy_discovery_events ORDER BY id"
        ).fetchall() == [("COMPLETED",), ("ROLLED_BACK",)]
        with pytest.raises(ValueError, match="già revocato"):
            restarted.rollback_strategy_discovery_run("run-1")
    finally:
        restarted.close()


@pytest.mark.parametrize("results", [[{"x": float("nan")}], [{"x": object()}]])
def test_discovery_run_rejects_non_json_or_nonfinite_payload(tmp_path, results):
    database = DatabaseManager(str(tmp_path / "invalid.sqlite"))
    try:
        with pytest.raises(ValueError, match="non serializzabili"):
            database.save_strategy_discovery_run("invalid", results)
        assert database.load_strategy_discovery_runs() == []
    finally:
        database.close()


def test_core_discovery_persists_artifact_without_changing_runtime_gates(tmp_path, monkeypatch):
    from Config import settings
    from Core.core_system import CoreSystem

    monkeypatch.setattr(
        "Core.core_system.BACKTEST_DATABASE", str(tmp_path / "core-discovery.sqlite")
    )
    monkeypatch.setattr(
        "Core.core_system.LIVE_DATABASE", str(tmp_path / "core-live.sqlite")
    )
    core = CoreSystem()
    original_confidence = settings.PHOENIX_MIN_CONFIDENCE
    try:
        core.run_backtest = lambda **kwargs: {
            "net_profit": float(settings.PHOENIX_MIN_CONFIDENCE)
        }
        ranked = core.run_strategy_discovery(
            {"PHOENIX_MIN_CONFIDENCE": [30, 60]},
            symbol="TEST",
        )
        assert len(ranked) == 2
        run_ids = {item["discovery_run_id"] for item in ranked}
        assert len(run_ids) == 1
        assert settings.PHOENIX_MIN_CONFIDENCE == original_confidence
        assert settings.MODE == "DEMO"
        assert settings.MT5_DEMO_TRADING_ENABLED is False
        assert settings.STRATEGY_VALIDATION_POLICY is None
        assert core.learning_engine.database is None

        core.backtest_database.close()
        core.backtest_database = DatabaseManager(str(tmp_path / "core-discovery.sqlite"))
        restored = core.load_strategy_discovery_runs()
        assert len(restored) == 1
        assert restored[0]["run_id"] in run_ids
        assert restored[0]["results"] == ranked

        core.rollback_strategy_discovery_run(restored[0]["run_id"], "test revocation")
        assert core.load_strategy_discovery_runs() == []
    finally:
        core.live_database.close()
        core.backtest_database.close()
