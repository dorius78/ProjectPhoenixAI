import builtins
from types import SimpleNamespace

from Config.settings import MT5_DEMO_SERVER, SUPPORTED_MT5_SYMBOLS
from Execution import mt5_broker


def test_existing_terminal_mode_connects_without_loading_credentials(monkeypatch):
    calls = []
    demo_mode = 7
    fake_mt5 = SimpleNamespace(
        ACCOUNT_TRADE_MODE_DEMO=demo_mode,
        initialize=lambda **kwargs: calls.append(("initialize", kwargs)) or True,
        account_info=lambda: SimpleNamespace(
            server=MT5_DEMO_SERVER,
            trade_mode=demo_mode,
        ),
        shutdown=lambda: calls.append(("shutdown", {})),
    )
    monkeypatch.setattr(mt5_broker, "MT5_DISPONIBILE", True)
    monkeypatch.setattr(mt5_broker, "mt5", fake_mt5)

    original_import = builtins.__import__

    def reject_credentials_import(name, *args, **kwargs):
        if name == "Config.mt5_credentials":
            raise AssertionError("credential module must not be imported")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", reject_credentials_import)

    broker = mt5_broker.MT5Broker(use_existing_terminal=True)

    assert broker.connect() is True
    assert broker.connected is True
    assert broker.symbol_map == {}
    assert calls == [
        ("initialize", {"timeout": mt5_broker.MT5_INITIALIZE_TIMEOUT_MS})
    ]
    broker.disconnect()
    assert calls[-1] == ("shutdown", {})


def test_existing_terminal_connect_fails_closed_on_ipc_timeout(monkeypatch):
    calls = []
    fake_mt5 = SimpleNamespace(
        initialize=lambda **kwargs: calls.append(("initialize", kwargs)) or False,
        last_error=lambda: (-10005, "IPC timeout"),
        shutdown=lambda: calls.append(("shutdown", {})),
    )
    monkeypatch.setattr(mt5_broker, "MT5_DISPONIBILE", True)
    monkeypatch.setattr(mt5_broker, "mt5", fake_mt5)

    broker = mt5_broker.MT5Broker(use_existing_terminal=True)

    assert broker.connect() is False
    assert broker.connected is False
    assert calls == [
        ("initialize", {"timeout": mt5_broker.MT5_INITIALIZE_TIMEOUT_MS})
    ]


def test_existing_terminal_connect_fails_closed_on_initialize_exception(monkeypatch):
    def raise_timeout(**kwargs):
        raise TimeoutError("terminal unavailable")

    fake_mt5 = SimpleNamespace(initialize=raise_timeout)
    monkeypatch.setattr(mt5_broker, "MT5_DISPONIBILE", True)
    monkeypatch.setattr(mt5_broker, "mt5", fake_mt5)

    broker = mt5_broker.MT5Broker(use_existing_terminal=True)

    assert broker.connect() is False
    assert broker.connected is False


def test_demo_core_selects_symbol_only_after_attaching_terminal(monkeypatch):
    from Core import core_system

    state = {"connected": False, "selected": None, "started": None}
    demo_mode = 9
    fake_mt5 = SimpleNamespace(ACCOUNT_TRADE_MODE_DEMO=demo_mode)

    class FakeBroker:
        def __init__(self, use_existing_terminal=False):
            assert use_existing_terminal is True
            self.connected = False

        def connect(self):
            self.connected = True
            state["connected"] = True
            return True

        def get_account_info(self):
            return SimpleNamespace(
                server=MT5_DEMO_SERVER,
                trade_mode=demo_mode,
            )

        def disconnect(self):
            self.connected = False
            state["connected"] = False

    class FakeEngine:
        def __init__(self, *args, **kwargs):
            state["symbol_selector"] = kwargs.get("symbol_selector")

        def start(self, **kwargs):
            state["started"] = kwargs

    class FakeMarketProvider:
        def __init__(self, use_mt5=False):
            assert use_mt5 is True

        def connect(self):
            return True

    monkeypatch.setattr(mt5_broker, "MT5Broker", FakeBroker)
    monkeypatch.setattr(core_system, "LiveTradingEngine", FakeEngine)
    monkeypatch.setattr(core_system, "MarketProvider", FakeMarketProvider)
    monkeypatch.setitem(__import__("sys").modules, "MetaTrader5", fake_mt5)

    core = core_system.CoreSystem.__new__(core_system.CoreSystem)
    core.market = SimpleNamespace(load_markets=lambda: None)
    core.candles = SimpleNamespace(provider=None)
    core.analysis = object()
    core.position_controller = object()
    core.portfolio = object()
    core.backtest = object()
    core.database = object()

    def select_after_connect():
        assert state["connected"] is True
        state["selected"] = list(SUPPORTED_MT5_SYMBOLS)[0]
        return state["selected"]

    core.select_best_market = select_after_connect
    core._run_demo_trading_broker(None)

    assert state["started"] == {
        "symbol": list(SUPPORTED_MT5_SYMBOLS)[0],
        "interval": core_system.INTERVAL,
        "delay": 30,
    }
    assert state["connected"] is False
    assert callable(state["symbol_selector"])
    assert isinstance(core.candles.provider, FakeMarketProvider)
    assert isinstance(core.market.provider, FakeMarketProvider)


def test_mt5_current_price_uses_closing_side_quote(monkeypatch):
    tick = SimpleNamespace(bid=1.1, ask=1.2)
    monkeypatch.setattr(mt5_broker, "mt5", SimpleNamespace(
        symbol_info_tick=lambda symbol: tick,
    ))
    broker = mt5_broker.MT5Broker.__new__(mt5_broker.MT5Broker)
    broker.connected = True
    broker.symbol_map = {}

    assert broker.get_current_price("EURUSD", side="BUY") == 1.1
    assert broker.get_current_price("EURUSD", side="SELL") == 1.2
    assert broker.get_current_price("EURUSD") == 1.15


def test_live_engine_uses_mt5_quote_and_fails_closed_without_fallback():
    from Core.live_trading_engine import LiveTradingEngine

    calls = []
    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.execution = SimpleNamespace(
        get_current_price=lambda symbol, side=None: calls.append((symbol, side)) or None
    )
    engine.candles = SimpleNamespace(
        get_current_price=lambda symbol: (_ for _ in ()).throw(
            AssertionError("must not fall back to Yahoo for MT5 position pricing")
        )
    )

    assert engine._get_current_price("EURUSD", data=None, side="BUY") is None
    assert calls == [("EURUSD", "BUY")]


def test_live_engine_reads_positions_from_direct_mt5_broker():
    from Core.live_trading_engine import LiveTradingEngine

    calls = []
    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.execution = SimpleNamespace(
        get_phoenix_positions=lambda: calls.append("positions") or []
    )
    engine.position_controller = SimpleNamespace(has_position=lambda: False)

    assert engine._sync_mt5_position() is False
    assert calls == ["positions"]


def test_live_engine_analyzes_once_per_fully_closed_candle():
    import pandas as pd
    from Core.live_trading_engine import LiveTradingEngine

    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine._last_entry_candle = None
    candles = pd.DataFrame(
        {"Close": [100.0, 101.0, 102.0]},
        index=pd.date_range("2026-11-05", periods=3, freq="4h", tz="UTC"),
    )

    assert engine._is_new_closed_candle(candles) is True
    assert engine._is_new_closed_candle(candles) is False
    next_candle = pd.concat([
        candles,
        pd.DataFrame(
            {"Close": [103.0]},
            index=[candles.index[-1] + pd.Timedelta(hours=4)],
        ),
    ])
    assert engine._is_new_closed_candle(next_candle) is True


def test_demo_market_selection_uses_canonical_symbols_without_credentials(monkeypatch):
    import builtins
    import pandas as pd
    from Core import core_system

    class Scanner:
        def __init__(self):
            self.symbols = list(SUPPORTED_MT5_SYMBOLS)
            self.results = []

        def reset(self):
            self.results.clear()

        def get_symbols(self):
            return list(self.symbols)

        def add_result(self, symbol, action, score, confidence):
            self.results.append({
                "symbol": symbol,
                "action": action,
                "score": score,
                "confidence": confidence,
            })

        def get_best_opportunity(self):
            return self.results[0] if self.results else None

    requested = []
    core = core_system.CoreSystem.__new__(core_system.CoreSystem)
    core.scanner = Scanner()
    core.candles = SimpleNamespace(
        get_candles=lambda symbol, period, interval: (
            requested.append((symbol, period, interval))
            or pd.DataFrame({"Close": [100.0]}, index=[0])
        )
    )
    core.analysis = SimpleNamespace(
        analyze=lambda *args, **kwargs: {
            "decision": {"action": "BUY", "score": 70, "confidence": 75}
        }
    )
    core.portfolio = SimpleNamespace(get_balance=lambda: 10000.0)

    original_import = builtins.__import__

    def reject_credentials_import(name, *args, **kwargs):
        if name == "Config.mt5_credentials":
            raise AssertionError("auto-selection must not import credentials")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", reject_credentials_import)

    assert core.select_best_market() == list(SUPPORTED_MT5_SYMBOLS)[0]
    assert len(requested) == len(SUPPORTED_MT5_SYMBOLS)
    assert {period for _, period, _ in requested} == {"3mo"}
