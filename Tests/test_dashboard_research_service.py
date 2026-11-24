import sqlite3
from contextlib import closing

from Dashboard import research_service


def test_research_service_releases_read_only_database_handle(tmp_path, monkeypatch):
    database_path = tmp_path / "backtest.sqlite"
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE trades (
                    id INTEGER PRIMARY KEY,
                    symbol TEXT,
                    side TEXT,
                    reason TEXT,
                    regime TEXT,
                    pnl REAL,
                    duration REAL,
                    risk_reward REAL,
                    open_time TEXT
                )
            """)
    monkeypatch.setattr(
        research_service,
        "DATABASES",
        {"BACKTEST": database_path},
    )

    result = research_service.load_research_data("BACKTEST")
    moved_path = tmp_path / "backtest-renamed.sqlite"
    database_path.rename(moved_path)

    assert result["total_trades"] == 0
    assert moved_path.is_file()
    assert not database_path.exists()
