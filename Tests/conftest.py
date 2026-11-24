import sys

import pytest


@pytest.fixture(autouse=True)
def isolate_core_system_databases(monkeypatch, tmp_path):
    """Keep CoreSystem tests away from configured user databases."""
    core_system = sys.modules.get("Core.core_system")
    if core_system is None:
        return
    monkeypatch.setattr(
        core_system,
        "LIVE_DATABASE",
        str(tmp_path / "phoenix_live_test.db"),
    )
    monkeypatch.setattr(
        core_system,
        "BACKTEST_DATABASE",
        str(tmp_path / "phoenix_backtest_test.db"),
    )
