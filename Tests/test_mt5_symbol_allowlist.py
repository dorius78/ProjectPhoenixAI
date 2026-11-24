from types import SimpleNamespace

import pytest

import Execution.mt5_broker as broker_module
from Config.settings import SUPPORTED_MT5_SYMBOLS


class FakeMT5:
    def __init__(self, symbol_infos=None):
        self.calls = []
        self.symbol_infos = symbol_infos or {}

    def symbol_info(self, symbol):
        self.calls.append(("symbol_info", symbol))
        return self.symbol_infos.get(symbol)

    def symbol_select(self, symbol, visible):
        self.calls.append(("symbol_select", symbol, visible))
        return True

    def positions_get(self, **kwargs):
        self.calls.append(("positions_get", kwargs))
        return []

def make_broker(monkeypatch, mode="DEMO", symbol_infos=None):
    fake = FakeMT5(symbol_infos)
    monkeypatch.setattr(broker_module, "mt5", fake)
    monkeypatch.setattr(broker_module, "MODE", mode)
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", True)
    broker = broker_module.MT5Broker.__new__(broker_module.MT5Broker)
    broker.connected = True
    broker.magic = 260813
    broker.symbol_map = {
        "BTC-USD": "BTCUSD",
        "EURUSD=X": "EURUSD",
        "ETH-USD": "ETHUSD",
    }
    return broker, fake


def test_only_approved_canonical_symbols_and_aliases_resolve(monkeypatch):
    broker, _ = make_broker(monkeypatch)

    assert set(SUPPORTED_MT5_SYMBOLS) == {
        "EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "BTCUSD"
    }
    assert broker._mt5_symbol("eurusd") == "EURUSD"
    assert broker._mt5_symbol("btc-usd") == "BTCUSD"
    assert broker._mt5_symbol("EURUSD=X") == "EURUSD"
    assert broker._mt5_symbol("ETH-USD") is None
    assert broker._mt5_symbol("^GSPC") is None
    assert broker._mt5_symbol("") is None
    assert broker._mt5_symbol(None) is None


def test_execute_rejects_unsupported_symbol_before_mt5_api(monkeypatch):
    broker, fake = make_broker(monkeypatch)

    result = broker.execute({"symbol": "ETH-USD", "size": 1})

    assert result["success"] is False
    assert result["executed"] is False
    assert result["reason"] == "Simbolo non supportato dal profilo MT5 1.0"
    assert fake.calls == []


def test_close_rejects_unapproved_symbol_and_alias_override(monkeypatch):
    broker, fake = make_broker(monkeypatch)

    unsupported = broker.close({"symbol": "ETH-USD"})
    override = broker.close({
        "symbol": "EURUSD",
        "mt5_symbol": "EURUSD.ecn",
    })

    assert unsupported["success"] is False
    assert override["success"] is False
    assert fake.calls == []


def test_position_query_refuses_unknown_symbol_without_unfiltered_read(monkeypatch):
    broker, fake = make_broker(monkeypatch)

    result = broker.get_phoenix_positions("ETH-USD")

    assert result is None
    assert fake.calls == []


@pytest.mark.parametrize(
    "symbol,contract_size",
    [
        ("EURUSD", 100000),
        ("GBPUSD", 100000),
        ("USDJPY", 100000),
        ("XAUUSD", 100),
        ("BTCUSD", 1),
    ],
)
def test_volume_sizing_rounds_down_by_observed_contract_and_step(
    monkeypatch, symbol, contract_size
):
    info = SimpleNamespace(
        trade_contract_size=contract_size,
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        visible=True,
    )
    broker, _ = make_broker(monkeypatch, symbol_infos={symbol: info})

    assert broker._to_volume(symbol, contract_size * 0.129) == 0.12


def test_volume_sizing_rejects_below_minimum_without_rounding_up(monkeypatch):
    info = SimpleNamespace(
        trade_contract_size=100000,
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        visible=True,
    )
    broker, _ = make_broker(monkeypatch, symbol_infos={"EURUSD": info})

    assert broker._to_volume("EURUSD", 100000 * 0.005) is None
