from types import SimpleNamespace

import pytest

import Execution.mt5_broker as broker_module
from Config.settings import SUPPORTED_MT5_SYMBOLS


class FakeMT5:
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1

    def __init__(self, estimated_pnl=-50.0, account=True):
        self.estimated_pnl = estimated_pnl
        self.account = SimpleNamespace(balance=10000.0, currency="USD") if account else None
        self.calculations = []

    def account_info(self):
        return self.account

    def order_calc_profit(self, order_type, symbol, volume, entry, stop_loss):
        self.calculations.append((order_type, symbol, volume, entry, stop_loss))
        return self.estimated_pnl


def make_broker(monkeypatch, estimated_pnl=-50.0, account=True):
    fake = FakeMT5(estimated_pnl, account)
    monkeypatch.setattr(broker_module, "mt5", fake)
    broker = broker_module.MT5Broker.__new__(broker_module.MT5Broker)
    broker.connected = True
    return broker, fake


@pytest.mark.parametrize("symbol", SUPPORTED_MT5_SYMBOLS)
def test_risk_is_calculated_for_each_approved_asset(monkeypatch, symbol):
    broker, fake = make_broker(monkeypatch, estimated_pnl=-50.0)

    allowed, message = broker._validate_order_risk(
        symbol, "BUY", 0.1, 100.0, 99.0
    )

    assert allowed is True
    assert "Rischio stimato 50.00" in message
    assert fake.calculations == [(fake.ORDER_TYPE_BUY, symbol, 0.1, 100.0, 99.0)]


def test_risk_limit_rejects_loss_above_one_percent(monkeypatch):
    broker, _ = make_broker(monkeypatch, estimated_pnl=-100.01)

    allowed, message = broker._validate_order_risk(
        "EURUSD", "BUY", 0.1, 100.0, 99.0
    )

    assert allowed is False
    assert "supera il limite 100.00" in message


@pytest.mark.parametrize("estimated_pnl", [None, float("nan"), float("inf")])
def test_risk_gate_fails_closed_when_loss_estimate_is_unknown(
    monkeypatch, estimated_pnl
):
    broker, _ = make_broker(monkeypatch, estimated_pnl=estimated_pnl)

    allowed, _ = broker._validate_order_risk(
        "BTCUSD", "BUY", 0.1, 100.0, 99.0
    )

    assert allowed is False


def test_risk_gate_fails_closed_when_account_is_unavailable(monkeypatch):
    broker, fake = make_broker(monkeypatch, account=False)

    allowed, _ = broker._validate_order_risk(
        "XAUUSD", "BUY", 0.1, 100.0, 99.0
    )

    assert allowed is False
    assert fake.calculations == []


def test_risk_sizing_uses_broker_account_currency_for_jpy_pair(monkeypatch):
    broker, fake = make_broker(monkeypatch)
    fake.symbol_info = lambda symbol: SimpleNamespace(
        visible=True,
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
    )
    def calculate_profit(order_type, symbol, volume, entry, stop_loss):
        fake.calculations.append((order_type, symbol, volume, entry, stop_loss))
        return -200.0 * volume

    fake.order_calc_profit = calculate_profit

    volume = broker._risk_to_volume("USDJPY", "BUY", 155.2, 154.9)

    assert volume == 0.5
    assert fake.calculations == [
        (fake.ORDER_TYPE_BUY, "USDJPY", 1.0, 155.2, 154.9),
        (fake.ORDER_TYPE_BUY, "USDJPY", 0.5, 155.2, 154.9),
    ]


@pytest.mark.parametrize("symbol", SUPPORTED_MT5_SYMBOLS)
@pytest.mark.parametrize(
    "balance, expected_volume",
    [(499.99, None), (500.0, 0.05), (799.99, 0.05), (1250.0, 0.10), (10000.0, None)],
)
def test_risk_sizing_respects_balance_and_instrument_volume_limits(
    monkeypatch, symbol, balance, expected_volume
):
    broker, fake = make_broker(monkeypatch)
    monkeypatch.setattr("Config.settings.MAX_RISK", 1.0)
    fake.account.balance = balance
    fake.account.currency = "EUR"
    fake.symbol_info = lambda _: SimpleNamespace(
        visible=True, volume_step=0.05, volume_min=0.05, volume_max=0.50,
    )
    fake.order_calc_profit = lambda order_type, name, volume, entry, stop: -100.0 * volume

    volume = broker._risk_to_volume(symbol, "BUY", 100.0, 99.0)

    assert volume == expected_volume
    if volume is not None:
        assert 100.0 * volume <= balance * 0.01


@pytest.mark.parametrize("response, submission", [
    ("done", "ACCEPTED"),
    ("invalid_ticket", "ACCEPTED"),
    ("no_response", "SUBMISSION_UNKNOWN"),
    ("exception", "SUBMISSION_UNKNOWN"),
    ("placed", "SUBMISSION_UNKNOWN"),
    ("partial", "SUBMISSION_UNKNOWN"),
    ("market_closed_incomplete", "SUBMISSION_UNKNOWN"),
    ("market_closed_with_order", "SUBMISSION_UNKNOWN"),
    ("market_closed", "DEFINITIVELY_REJECTED"),
])
def test_execute_sizes_from_current_executable_quote(monkeypatch, response, submission):
    broker, fake = make_broker(monkeypatch)
    fake.SYMBOL_TRADE_MODE_DISABLED = 4
    fake.TRADE_ACTION_DEAL = 1
    fake.ORDER_TIME_GTC = 0
    fake.ORDER_FILLING_IOC = 1
    fake.ORDER_TYPE_BUY = 0
    fake.TRADE_RETCODE_DONE = 10009
    fake.symbol_info = lambda symbol: SimpleNamespace(
        visible=True,
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
        trade_mode=0,
    )
    fake.symbol_info_tick = lambda symbol: SimpleNamespace(
        bid=155.19,
        ask=155.2,
    )
    fake.terminal_info = lambda: SimpleNamespace(
        connected=True,
        trade_allowed=True,
    )
    def calculate_profit(order_type, symbol, volume, entry, stop_loss):
        fake.calculations.append((order_type, symbol, volume, entry, stop_loss))
        return -200.0 * volume

    fake.order_calc_profit = calculate_profit
    requests = []
    def order_send(request):
        requests.append(request)
        if response == "exception":
            raise RuntimeError("fixture transport failure")
        if response == "no_response":
            return None
        if response == "market_closed_incomplete":
            return SimpleNamespace(retcode=10018)
        if response.startswith("market_closed"):
            return SimpleNamespace(
                retcode=10018, order=111 if response.endswith("with_order") else 0, deal=0
            )
        if response in ("placed", "partial"):
            return SimpleNamespace(
                retcode=10008 if response == "placed" else 10010, order=111, deal=0
            )
        return SimpleNamespace(
            retcode=fake.TRADE_RETCODE_DONE, price=request["price"],
            order=True if response == "invalid_ticket" else 111, deal=222,
        )

    # Exercise request sizing and post-dispatch classification independently
    # of the closed production boundary. Only this test supplies a transport.
    monkeypatch.setattr(broker_module, "dispatch_opening", lambda request, **_: order_send(request))
    broker.magic = 260813
    broker.symbol_map = {}
    if response == "done":
        broker._resolve_position_ticket = lambda order, deal, symbol: broker_module.PositionResolution(
            "RESOLVED",
            position_identifier=333,
            position_ticket=334,
            order_ticket=order,
            deal_ticket=deal,
        )
    monkeypatch.setattr(broker_module, "MODE", "DEMO")
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", True)

    result = broker.execute({
        "symbol": "USDJPY",
        "side": "BUY",
        "entry": 155.0,
        "stop_loss": 154.9,
        "take_profit": 155.8,
        "size": 333.0,
    })

    assert result["submission_status"] == submission
    assert result["success"] is (response == "done")
    assert result["executed"] is (submission == "ACCEPTED")
    if response == "done":
        assert result["mt5_volume"] == 0.5
        assert result["position_ticket"] == 334
        assert result["mt5_ticket"] == 334
        assert result["position_identifier"] == 333
        assert result["resolution_status"] == "RESOLVED"
    else:
        assert result["position_identifier"] is None
        assert result["resolution_status"] == "UNRESOLVED"
    if response == "invalid_ticket":
        assert result["order_ticket"] == 0
        assert result["position_ticket"] == 0
        assert result["resolution_reason"] == "INVALID_OR_MISSING_ORDER_TICKET"
    assert len(requests) == 1
    assert requests[0]["price"] == 155.2
    assert fake.calculations == [
        (fake.ORDER_TYPE_BUY, "USDJPY", 1.0, 155.2, 154.9),
        (fake.ORDER_TYPE_BUY, "USDJPY", 0.5, 155.2, 154.9),
        (fake.ORDER_TYPE_BUY, "USDJPY", 0.5, 155.2, 154.9),
    ]


def test_risk_sizing_fails_closed_when_minimum_lot_exceeds_budget(monkeypatch):
    broker, fake = make_broker(monkeypatch)
    fake.symbol_info = lambda symbol: SimpleNamespace(
        visible=True,
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
    )
    fake.order_calc_profit = lambda order_type, symbol, volume, entry, stop_loss: (
        -12000.0 * volume
    )

    assert broker._risk_to_volume("USDJPY", "BUY", 155.2, 154.9) is None


@pytest.mark.parametrize("estimated_pnl", [None, 0.0, 50.0, float("nan"), float("inf")])
def test_risk_sizing_fails_closed_when_broker_estimate_is_uncertain(
    monkeypatch, estimated_pnl
):
    broker, fake = make_broker(monkeypatch)
    fake.symbol_info = lambda symbol: SimpleNamespace(
        visible=True,
        volume_step=0.01,
        volume_min=0.01,
        volume_max=100.0,
    )
    fake.order_calc_profit = lambda *args: estimated_pnl

    assert broker._risk_to_volume("USDJPY", "BUY", 155.2, 154.9) is None


def test_current_position_risk_uses_broker_account_currency_estimate(monkeypatch):
    broker, fake = make_broker(monkeypatch, estimated_pnl=-17.25)
    broker._mt5_symbol = lambda symbol: symbol
    position = SimpleNamespace(
        symbol="EURUSD",
        type=fake.ORDER_TYPE_BUY,
        volume=0.1,
        price_current=1.105,
        sl=1.09,
    )

    risk = broker.get_position_risk(position)

    assert risk == 17.25
    assert fake.calculations == [
        (fake.ORDER_TYPE_BUY, "EURUSD", 0.1, 1.105, 1.09)
    ]


def test_current_position_risk_is_unavailable_without_stop_loss(monkeypatch):
    broker, fake = make_broker(monkeypatch)
    broker._mt5_symbol = lambda symbol: symbol
    position = SimpleNamespace(
        symbol="EURUSD",
        type=fake.ORDER_TYPE_BUY,
        volume=0.1,
        price_current=1.105,
        sl=0.0,
    )

    assert broker.get_position_risk(position) is None
    assert fake.calculations == []


def test_current_position_exposure_uses_contract_spec_and_currency_pair(monkeypatch):
    broker, fake = make_broker(monkeypatch)
    broker._mt5_symbol = lambda symbol: symbol
    fake.symbol_info = lambda symbol: SimpleNamespace(
        currency_base="USD",
        currency_profit="JPY",
        trade_contract_size=100000.0,
        trade_tick_size=0.001,
    )
    fake.order_calc_profit = lambda order_type, symbol, volume, entry, close: (
        (close - entry) * (10000.0 / 155.2)
    )
    position = SimpleNamespace(
        symbol="USDJPY",
        type=fake.ORDER_TYPE_BUY,
        volume=0.1,
        price_current=155.2,
    )

    exposure = broker.get_position_exposure(position)

    assert exposure == {
        "base_currency": "USD",
        "base_exposure": 10000.0,
        "quote_currency": "JPY",
        "quote_exposure": -1552000.0,
        "account_currency": "USD",
        "account_exposure": 10000.0,
    }


def test_current_position_exposure_is_unavailable_without_contract_metadata(monkeypatch):
    broker, fake = make_broker(monkeypatch)
    broker._mt5_symbol = lambda symbol: symbol
    fake.symbol_info = lambda symbol: None
    position = SimpleNamespace(
        symbol="EURUSD",
        type=fake.ORDER_TYPE_BUY,
        volume=0.1,
        price_current=1.1,
    )

    assert broker.get_position_exposure(position) is None
