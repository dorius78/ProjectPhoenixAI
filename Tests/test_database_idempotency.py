import sqlite3
from contextlib import closing

import pytest

from Database.database_manager import DatabaseManager


def closed_trade(trade_id=None):
    trade = {
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "exit": 1.11,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "size": 0.1,
        "pnl": 1.0,
        "status": "CLOSED",
        "reason": "TEST",
        "open_time": "2026-01-01 10:00:00",
        "close_time": "2026-01-01 11:00:00",
        "duration": 3600,
        "result": "WIN",
        "risk_reward": 1.0,
    }
    if trade_id is not None:
        trade["trade_id"] = trade_id
    return trade


def test_save_trade_is_idempotent_for_stable_trade_id():
    database = DatabaseManager(":memory:")
    try:
        assert database.save_trade(closed_trade("mt5-123")) is True
        assert database.save_trade(closed_trade("mt5-123")) is False
        assert database.has_trade("mt5-123") is True
        assert database.count() == 1
    finally:
        database.close()


def test_save_trade_without_id_keeps_existing_append_behavior():
    database = DatabaseManager(":memory:")
    try:
        assert database.save_trade(closed_trade()) is True
        assert database.save_trade(closed_trade()) is True
        assert database.count() == 2
        assert database.has_trade(None) is False
    finally:
        database.close()


def test_save_trade_does_not_hide_unrelated_integrity_errors():
    database = DatabaseManager(":memory:")
    try:
        assert database.save_trade(closed_trade("mt5-unique-1")) is True
        database.cursor.execute(
            "CREATE UNIQUE INDEX idx_test_trade_reason ON trades(reason)"
        )

        with pytest.raises(sqlite3.IntegrityError):
            database.save_trade(closed_trade("mt5-unique-2"))

        assert database.count() == 1
        assert database.has_trade("mt5-unique-2") is False
    finally:
        database.close()


def test_legacy_schema_migration_preserves_records_without_trade_id(tmp_path):
    database_path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT,
                    side TEXT,
                    entry REAL,
                    exit REAL,
                    stop_loss REAL,
                    take_profit REAL,
                    pnl REAL,
                    status TEXT,
                    reason TEXT,
                    open_time TEXT,
                    close_time TEXT,
                    duration REAL,
                    result TEXT,
                    risk_reward REAL
                )
            """)
            connection.execute("""
                INSERT INTO trades (
                    symbol, side, entry, exit, stop_loss, take_profit, pnl,
                    status, reason, open_time, close_time, duration, result,
                    risk_reward
                ) VALUES (
                    'EURUSD', 'BUY', 1.1, 1.11, 1.09, 1.12, 1.0,
                    'CLOSED', 'LEGACY', 'old-open', 'old-close', 3600,
                    'WIN', 1.0
                )
            """)

    database = DatabaseManager(str(database_path))
    try:
        assert database.count() == 1
        database.cursor.execute(
            "SELECT symbol, reason, trade_id FROM trades WHERE id = 1"
        )
        assert database.cursor.fetchone() == ("EURUSD", "LEGACY", None)
        legacy_trade = database.load_trades()[0]
        assert legacy_trade[1] == "EURUSD"
        assert legacy_trade[9] == 1.0
        assert legacy_trade[12] == "old-open"
        assert legacy_trade[13] == "old-close"
        columns = {
            row[1] for row in database.cursor.execute("PRAGMA table_info(trades)")
        }
        assert {"initial_stop_loss", "size", "regime", "trade_id"} <= columns

        assert database.save_trade(closed_trade("new-legacy-db-id")) is True
        assert database.save_trade(closed_trade("new-legacy-db-id")) is False
        assert database.count() == 2
    finally:
        database.close()


def test_v8_trade_id_column_preserves_legacy_select_and_insert_contract(tmp_path):
    database = DatabaseManager(str(tmp_path / "rollback-compatible.sqlite"))
    trade = closed_trade()
    legacy_columns = (
        "symbol, side, entry, exit, stop_loss, initial_stop_loss, take_profit, "
        "size, pnl, status, reason, open_time, close_time, duration, result, "
        "risk_reward, regime"
    )
    legacy_values = (
        trade["symbol"], trade["side"], trade["entry"], trade["exit"],
        trade["stop_loss"], trade.get("initial_stop_loss", trade["stop_loss"]),
        trade["take_profit"],
        trade["size"], trade["pnl"], trade["status"], trade["reason"],
        trade["open_time"], trade["close_time"], trade["duration"],
        trade["result"], trade["risk_reward"], None,
    )
    try:
        # This is the explicit INSERT column list used before the trade_id
        # migration. An older binary leaves the new nullable field unset.
        database.cursor.execute(
            f"INSERT INTO trades ({legacy_columns}) VALUES ({','.join('?' for _ in legacy_values)})",
            legacy_values,
        )
        database.connection.commit()

        legacy_row = database.cursor.execute(
            "SELECT * FROM trades ORDER BY id DESC LIMIT 1"
        ).fetchone()

        assert len(legacy_row) == 19
        assert legacy_row[1:18] == legacy_values
        assert legacy_row[18] is None
        assert database.count() == 1
    finally:
        database.close()
