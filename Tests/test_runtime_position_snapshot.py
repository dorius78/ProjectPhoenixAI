from datetime import datetime, timedelta, timezone
import sqlite3
from types import SimpleNamespace

from Core.live_trading_engine import LiveTradingEngine
from Dashboard.data_service import load_runtime_positions
from Database.database_manager import DatabaseManager


def _position(**overrides):
    values = {
        "ticket": 71,
        "symbol": "EURUSD",
        "type": 0,
        "price_open": 1.1,
        "sl": 1.09,
        "tp": 1.12,
        "volume": 0.1,
        "price_current": 1.105,
        "profit": 5.0,
        "magic": 260813,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_snapshot_replace_is_atomic_and_uncertain_read_keeps_last_positions(tmp_path):
    database = DatabaseManager(tmp_path / "runtime.sqlite")
    observed_at = datetime.now(timezone.utc).isoformat()
    payload = [{
        "ticket": 71,
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "volume": 0.1,
        "current_price": 1.105,
        "profit": 5.0,
        "current_risk": 15.0,
        "magic": 260813,
    }]

    assert database.save_mt5_position_snapshot(payload, observed_at=observed_at)
    database.save_mt5_position_snapshot(None, status="uncertain", observed_at=observed_at)
    snapshot = database.load_mt5_position_snapshot()

    assert snapshot["status"] == "uncertain"
    assert len(snapshot["positions"]) == 1
    assert snapshot["positions"][0]["current_risk"] == 15.0
    database.close()


def test_invalid_snapshot_does_not_replace_last_confirmed_snapshot(tmp_path):
    database = DatabaseManager(tmp_path / "runtime.sqlite")
    valid = [{
        "ticket": 71,
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "volume": 0.1,
        "current_price": 1.105,
        "profit": 5.0,
        "magic": 260813,
    }]
    database.save_mt5_position_snapshot(valid)

    invalid = [dict(valid[0], current_price=float("nan"))]
    try:
        database.save_mt5_position_snapshot(invalid)
    except ValueError:
        pass
    else:
        raise AssertionError("Non-finite broker data must be rejected")

    snapshot = database.load_mt5_position_snapshot()
    assert snapshot["status"] == "fresh"
    assert len(snapshot["positions"]) == 1
    database.close()


def test_dashboard_reads_only_fresh_persisted_snapshot_and_risk(tmp_path):
    path = tmp_path / "runtime.sqlite"
    database = DatabaseManager(path)
    now = datetime.now(timezone.utc)
    database.save_mt5_position_snapshot([{
        "ticket": 71,
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "volume": 0.1,
        "current_price": 1.105,
        "profit": 5.0,
        "current_risk": 15.0,
        "base_currency": "EUR",
        "base_exposure": 10000.0,
        "quote_currency": "USD",
        "quote_exposure": -11000.0,
        "account_currency": "USD",
        "account_exposure": 11000.0,
        "magic": 260813,
    }, {
        "ticket": 72,
        "symbol": "USDJPY",
        "side": "SELL",
        "entry": 155.0,
        "stop_loss": 154.0,
        "take_profit": 157.0,
        "volume": 0.1,
        "current_price": 155.2,
        "profit": 20.0,
        "current_risk": 20.0,
        "base_currency": "USD",
        "base_exposure": -10000.0,
        "quote_currency": "JPY",
        "quote_exposure": 1552000.0,
        "account_currency": "USD",
        "account_exposure": -10000.0,
        "magic": 260813,
    }], observed_at=now.isoformat())
    database.close()

    snapshot = load_runtime_positions(path, now=now + timedelta(seconds=5))

    assert snapshot["status"] == "fresh"
    assert len(snapshot["positions"]) == 2
    assert snapshot["current_risk"] == 35.0
    assert snapshot["exposure_by_currency"] == {
        "EUR": {"gross": 10000.0, "net": 10000.0},
        "JPY": {"gross": 1552000.0, "net": 1552000.0},
        "USD": {"gross": 21000.0, "net": -21000.0},
    }
    assert snapshot["current_exposure"] == {
        "currency": "USD",
        "gross": 21000.0,
        "net": 1000.0,
    }

    stale = load_runtime_positions(path, now=now + timedelta(seconds=121))
    assert stale["status"] == "stale"
    assert stale["current_risk"] is None


def test_fresh_empty_snapshot_is_distinct_from_unavailable_state(tmp_path):
    path = tmp_path / "flat-runtime.sqlite"
    database = DatabaseManager(path)
    observed_at = datetime.now(timezone.utc)
    database.save_mt5_position_snapshot([], observed_at=observed_at.isoformat())
    database.close()

    snapshot = load_runtime_positions(path, now=observed_at + timedelta(seconds=1))

    assert snapshot["status"] == "fresh"
    assert snapshot["positions"] == []
    assert snapshot["current_risk"] == 0
    assert snapshot["exposure_by_currency"] == {}
    assert snapshot["current_exposure"] == {
        "currency": None,
        "gross": 0.0,
        "net": 0.0,
    }


def test_dashboard_withholds_currency_aggregate_for_incomplete_position_data(tmp_path):
    path = tmp_path / "partial-runtime.sqlite"
    database = DatabaseManager(path)
    observed_at = datetime.now(timezone.utc)
    database.save_mt5_position_snapshot([{
        "ticket": 73,
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "volume": 0.1,
        "current_price": 1.105,
        "profit": 5.0,
        "magic": 260813,
    }], observed_at=observed_at.isoformat())
    database.close()

    snapshot = load_runtime_positions(path, now=observed_at + timedelta(seconds=1))

    assert snapshot["status"] == "fresh"
    assert len(snapshot["positions"]) == 1
    assert snapshot["current_risk"] is None
    assert snapshot["exposure_by_currency"] is None
    assert snapshot["current_exposure"] is None


def test_dashboard_withholds_non_finite_account_exposure(tmp_path):
    path = tmp_path / "invalid-account-exposure.sqlite"
    database = DatabaseManager(path)
    observed_at = datetime.now(timezone.utc)
    database.save_mt5_position_snapshot([{
        "ticket": 74,
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "volume": 0.1,
        "current_price": 1.105,
        "profit": 5.0,
        "account_currency": "USD",
        "account_exposure": 10000.0,
        "magic": 260813,
    }], observed_at=observed_at.isoformat())
    database.close()
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE runtime_positions SET account_exposure=? WHERE ticket=74",
            (float("inf"),),
        )

    snapshot = load_runtime_positions(path, now=observed_at + timedelta(seconds=1))

    assert snapshot["status"] == "fresh"
    assert snapshot["current_exposure"] is None


def test_live_engine_persists_verified_phoenix_broker_snapshot(tmp_path):
    database = DatabaseManager(tmp_path / "runtime.sqlite")

    class PositionController:
        position = None

        def has_position(self):
            return self.position is not None

        def open_position(self, **values):
            self.position = values
            return True

        def get_position(self):
            return self.position

    position = _position()
    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.database = database
    engine.execution = SimpleNamespace(
        get_phoenix_positions=lambda: [position],
        get_position_risk=lambda item: 15.0,
        get_position_exposure=lambda item: {
            "base_currency": "EUR",
            "base_exposure": 10000.0,
            "quote_currency": "USD",
            "quote_exposure": -11050.0,
        },
        magic=260813,
    )
    engine.position_controller = PositionController()

    assert engine._sync_mt5_position() is None
    assert engine.position_controller.position is None
    snapshot = database.load_mt5_position_snapshot()
    assert snapshot["status"] == "fresh"
    assert snapshot["positions"][0]["ticket"] == 71
    assert snapshot["positions"][0]["current_risk"] == 15.0
    assert snapshot["positions"][0]["base_currency"] == "EUR"
    database.close()


def test_dashboard_reads_pre_exposure_runtime_schema_as_partial_snapshot(tmp_path):
    path = tmp_path / "older-runtime.sqlite"
    observed_at = datetime.now(timezone.utc)
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE runtime_position_state (
            id INTEGER PRIMARY KEY, status TEXT NOT NULL, observed_at TEXT NOT NULL
        )""")
        connection.execute("""CREATE TABLE runtime_positions (
            ticket INTEGER PRIMARY KEY, symbol TEXT NOT NULL, side TEXT NOT NULL,
            entry REAL NOT NULL, stop_loss REAL, take_profit REAL,
            volume REAL NOT NULL, current_price REAL NOT NULL, profit REAL NOT NULL,
            current_risk REAL, magic INTEGER NOT NULL, observed_at TEXT NOT NULL
        )""")
        connection.execute(
            "INSERT INTO runtime_position_state VALUES (1, 'fresh', ?)",
            (observed_at.isoformat(),),
        )
        connection.execute(
            """INSERT INTO runtime_positions VALUES
               (71, 'EURUSD', 'BUY', 1.1, 1.09, 1.12, 0.1, 1.105,
                5.0, 15.0, 260813, ?)""",
            (observed_at.isoformat(),),
        )

    snapshot = load_runtime_positions(path, now=observed_at + timedelta(seconds=2))

    assert snapshot["status"] == "fresh"
    assert len(snapshot["positions"]) == 1
    assert snapshot["current_risk"] == 15.0
    assert snapshot["exposure_by_currency"] is None
