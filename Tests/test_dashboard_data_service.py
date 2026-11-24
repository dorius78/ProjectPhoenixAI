import hashlib
import sqlite3
from contextlib import closing

import pytest

from Dashboard import data_service


def make_trade_db(path):
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute("""
            CREATE TABLE trades (
                id INTEGER PRIMARY KEY,
                symbol TEXT,
                side TEXT,
                entry REAL,
                exit REAL,
                pnl REAL,
                status TEXT,
                open_time TEXT,
                close_time TEXT
            )
        """)
            connection.executemany(
                "INSERT INTO trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (1, "EURUSD", "BUY", 1.0, 1.1, 10.0, "CLOSED", "a", "2026-01-01"),
                    (2, "BTCUSD", "SELL", 100.0, 104.0, -4.0, "CLOSED", "b", "2026-01-02"),
                    (3, "XAUUSD", "BUY", 2000.0, None, None, "OPEN", "c", None),
                ],
            )


def test_dashboard_loads_historical_data_read_only(tmp_path, monkeypatch):
    database_path = tmp_path / "paper.sqlite"
    make_trade_db(database_path)
    before = hashlib.sha256(database_path.read_bytes()).hexdigest()
    monkeypatch.setattr(data_service, "DATABASES", {"PAPER": database_path})

    data = data_service.load_dashboard_data(
        "PAPER",
        limit=1,
        initial_capital=1000,
    )

    assert data["total"] == 2
    assert data["wins"] == 1
    assert data["losses"] == 1
    assert data["net_profit"] == 6
    assert data["profit_factor"] == 2.5
    assert data["pnl_basis"] == "recorded_trade_pnl_before_unverified_costs"
    assert data["equity"] == 1006
    assert data["max_drawdown"] == 4
    assert data["trades"][0]["symbol"] == "BTCUSD"
    assert data["universe"] == ["BTCUSD", "EURUSD"]
    assert data["open_positions_in_journal"] == 1
    assert data["open_positions_complete"] is False

    after = hashlib.sha256(database_path.read_bytes()).hexdigest()
    assert after == before


def test_dashboard_releases_read_only_database_handle(tmp_path, monkeypatch):
    database_path = tmp_path / "paper.sqlite"
    make_trade_db(database_path)
    monkeypatch.setattr(data_service, "DATABASES", {"PAPER": database_path})

    data_service.load_dashboard_data("PAPER")
    moved_path = tmp_path / "paper-renamed.sqlite"
    database_path.rename(moved_path)

    assert moved_path.is_file()
    assert not database_path.exists()


def test_dashboard_equity_and_period_follow_close_time_not_row_id(tmp_path, monkeypatch):
    database_path = tmp_path / "paper.sqlite"
    make_trade_db(database_path)
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            # Row id 4 closes before row id 1. The chronological PnL path is
            # +10, -4, so its peak-to-trough drawdown is 4.
            connection.execute(
                "UPDATE trades SET close_time = ? WHERE id = 1",
                ("2026-01-02",),
            )
            connection.execute(
                "INSERT INTO trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (4, "GBPUSD", "BUY", 1.0, 1.2, 10.0, "CLOSED", "d", "2026-01-01"),
            )
    monkeypatch.setattr(data_service, "DATABASES", {"PAPER": database_path})

    data = data_service.load_dashboard_data("PAPER", initial_capital=1000)

    assert data["equity_curve"] == [1000.0, 1010.0, 1020.0, 1016.0]
    assert data["max_drawdown"] == 4.0
    assert data["data_as_of"] == "2026-01-02"
    assert data["period"] == "2026-01-01 - 2026-01-02"


def test_dashboard_equity_curve_includes_starting_balance_for_one_trade(tmp_path, monkeypatch):
    database_path = tmp_path / "paper.sqlite"
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            connection.execute(
                "CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, side TEXT, "
                "pnl REAL, status TEXT, open_time TEXT, close_time TEXT)"
            )
            connection.execute(
                "INSERT INTO trades (symbol, side, pnl, status, open_time, close_time) "
                "VALUES ('EURUSD', 'BUY', 12.5, 'CLOSED', '2026-01-01', '2026-01-02')"
            )
    monkeypatch.setattr(data_service, "DATABASES", {"PAPER": database_path})

    data = data_service.load_dashboard_data("PAPER", initial_capital=1000)

    assert data["equity_curve"] == [1000.0, 1012.5]


def test_dashboard_refuses_live_database_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(
        data_service,
        "DATABASES",
        {"BACKTEST": tmp_path / "backtest.sqlite"},
    )

    with pytest.raises(ValueError, match="Modalità database non valida"):
        data_service.load_dashboard_data("LIVE")


@pytest.mark.parametrize("limit", [0, -1, 1.5, True])
def test_dashboard_requires_positive_integer_limit(tmp_path, monkeypatch, limit):
    monkeypatch.setattr(
        data_service,
        "DATABASES",
        {"PAPER": tmp_path / "paper.sqlite"},
    )

    with pytest.raises(ValueError, match="limit deve essere un intero positivo"):
        data_service.load_dashboard_data("PAPER", limit=limit)
