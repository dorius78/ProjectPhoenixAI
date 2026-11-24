from Config.settings import MODE
from Execution import execution_engine
from Execution import mt5_broker


def test_demo_mode_forces_dry_run_without_loading_credentials(monkeypatch):
    fake_broker = object()
    monkeypatch.setattr(
        execution_engine,
        "MT5Broker",
        lambda: fake_broker,
    )

    engine = execution_engine.ExecutionEngine(
        symbol="BTCUSD",
        mt5_enabled=True,
        mt5_dry_run=False,
    )

    assert str(MODE).upper() == "DEMO"
    assert engine.mt5_dry_run is True
    assert engine.mt5 is fake_broker


def test_mt5_broker_gate_closed_rejects_before_any_mt5_call(monkeypatch):
    calls = []

    class NoMT5CallsAllowed:
        def __getattr__(self, name):
            calls.append(name)
            raise AssertionError(f"MT5 API must not be called: {name}")

    monkeypatch.setattr(mt5_broker, "MODE", "DEMO")
    monkeypatch.setattr(mt5_broker, "MT5_DEMO_TRADING_ENABLED", False)
    monkeypatch.setattr(mt5_broker, "mt5", NoMT5CallsAllowed())

    broker = mt5_broker.MT5Broker.__new__(mt5_broker.MT5Broker)
    broker.connected = False
    result = broker.execute({
        "symbol": "USDJPY",
        "side": "BUY",
        "entry": 150.0,
        "stop_loss": 149.0,
        "take_profit": 152.0,
        "size": 0.01,
    })

    assert result["executed"] is False
    assert result["reason"] == "PHOENIX DEMO SAFETY GATE"
    assert calls == []
