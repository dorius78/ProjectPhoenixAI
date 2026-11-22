from datetime import datetime, timezone
from types import SimpleNamespace

from Core.live_trading_engine import LiveTradingEngine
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
