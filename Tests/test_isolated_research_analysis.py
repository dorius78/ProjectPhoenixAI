import pandas as pd
import pytest

from Config import settings
from Core.isolated_research_analysis import IsolatedResearchAnalysis


class _F57BSizingProvider:
    def __init__(self, terms, proof):
        self.terms = terms
        self.proof = proof

    def __call__(self, trade, at):
        from decimal import Decimal

        return {
            "price_basis": "MID",
            "instrument": self.terms,
            "estimated_cost_per_lot": Decimal("10"),
            "cost_evidence": self.proof,
            "conversions": {},
            "minimum_volume": Decimal("0.01"),
            "maximum_volume": Decimal("100"),
            "volume_step": Decimal("0.01"),
        }


class _F57BEconomicInputsProvider:
    def __init__(self, terms):
        self.terms = terms

    def __call__(self, trade):
        from decimal import Decimal

        from Core.backtest_economic_adapter import BacktestEconomicInputs
        from Core.economic_model import (
            Evidence,
            MoneyObservation,
            PriceObservation,
            TradeCosts,
        )

        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, reference):
            return Evidence(
                source="synthetic test fixture",
                reference=reference,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, reference):
            return PriceObservation(
                value=Decimal("0"),
                observed_at=at,
                evidence=evidence(at, reference),
            )

        def money(at, reference, amount):
            return MoneyObservation(
                amount=Decimal(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, reference),
            )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=self.terms,
            costs=TradeCosts(
                spread_entry=price(opened, "synthetic-spread-entry"),
                spread_exit=price(closed, "synthetic-spread-exit"),
                slippage_entry=price(opened, "synthetic-slippage-entry"),
                slippage_exit=price(closed, "synthetic-slippage-exit"),
                commission_entry=money(
                    opened, "synthetic-commission-entry", "2"
                ),
                commission_exit=money(
                    closed, "synthetic-commission-exit", "2"
                ),
                financing=(money(closed, "synthetic-financing", "0"),),
            ),
            conversions={},
        )


class _SlowEconomicInputsProvider:
    def __init__(self, provider, delay):
        self.provider = provider
        self.delay = delay

    def __call__(self, trade):
        import time

        time.sleep(self.delay)
        return self.provider(trade)


def _f57b_monetary_providers(index):
    from datetime import timedelta
    from decimal import Decimal

    from Core.economic_model import Evidence, InstrumentTerms

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-F57B",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1] + timedelta(minutes=1),
    )
    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=Decimal("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )
    return (
        _F57BSizingProvider(terms, proof),
        _F57BEconomicInputsProvider(terms),
    )


@pytest.mark.parametrize("weight", [10, 40])
def test_isolated_analysis_engine(weight):
    original = settings.PHOENIX_WEIGHT_TREND

    index = pd.date_range(
        "2026-01-01",
        periods=120,
        freq="min",
        tz="UTC",
    )

    prices = [100 + i * 0.02 for i in range(120)]

    data = pd.DataFrame({
        "Open": prices,
        "High": [p + 0.05 for p in prices],
        "Low": [p - 0.05 for p in prices],
        "Close": prices,
        "Volume": [1000] * 120,
    }, index=index)

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": weight}
    )

    with worker:
        assert worker.process.is_alive()
        pid = worker.process.pid

        result = worker.analyze(
            data, prices[-1], "TESTUSD", 10000.0
        )

        assert isinstance(result, dict)
        assert "decision" in result
        assert "risk" in result
        assert "trade" in result

        second = worker.analyze(
            data, prices[-1], "TESTUSD", 10000.0
        )

        assert isinstance(second, dict)
        assert worker.process.pid == pid
        assert settings.PHOENIX_WEIGHT_TREND == original

    assert worker.process is None
    assert worker.connection is None
    assert settings.PHOENIX_WEIGHT_TREND == original


def test_isolated_analysis_engine_binds_indicator_parameters():
    from Core.risk_manager import RiskManager
    from Data.Indicators.adx import ADX
    from Data.Indicators.atr import ATR
    from Data.Indicators.bollinger import Bollinger
    from Data.Indicators.ema import EMA
    from Data.Indicators.indicator_manager import IndicatorManager
    from Data.Indicators.macd import MACD
    from Data.Indicators.rsi import RSI
    from Data.Indicators.sma import SMA

    parameters = {
        "EMA_FAST": 7,
        "EMA_SLOW": 13,
        "SMA_PERIOD": 9,
        "RSI_PERIOD": 6,
        "ATR_PERIOD": 5,
        "ADX_PERIOD": 6,
        "MACD_FAST": 5,
        "MACD_SLOW": 12,
        "MACD_SIGNAL": 4,
        "BOLLINGER_PERIOD": 11,
        "BOLLINGER_STD": 1.25,
    }
    original = {
        key: getattr(settings, key)
        for key in parameters
    }
    index = pd.date_range(
        "2026-01-01",
        periods=260,
        freq="min",
        tz="UTC",
    )
    prices = [
        100 + i * 0.03 + ((i % 9) - 4) * 0.07 + ((i % 5) - 2) * 0.02
        for i in range(len(index))
    ]
    data = pd.DataFrame({
        "Open": prices,
        "High": [
            price + 0.15 + (i % 4) * 0.01
            for i, price in enumerate(prices)
        ],
        "Low": [
            price - 0.13 - (i % 6) * 0.015
            for i, price in enumerate(prices)
        ],
        "Close": prices,
        "Volume": [900 + (i % 11) * 30 for i in range(len(index))],
    }, index=index)

    ema = EMA()
    sma = SMA()
    rsi = RSI()
    macd = MACD()
    atr = ATR()
    adx = ADX()
    bollinger = Bollinger()
    expected = {
        "ema20": ema.calculate(data, parameters["EMA_FAST"]).iloc[-1],
        "ema50": ema.calculate(data, parameters["EMA_SLOW"]).iloc[-1],
        "sma20": sma.calculate(data, parameters["SMA_PERIOD"]).iloc[-1],
        "rsi": rsi.calculate(data, parameters["RSI_PERIOD"]).iloc[-1],
        "atr": atr.calculate(data, parameters["ATR_PERIOD"]).iloc[-1],
        "adx": adx.calculate(data, parameters["ADX_PERIOD"]).iloc[-1],
    }
    expected_macd = macd.calculate(
        data,
        parameters["MACD_FAST"],
        parameters["MACD_SLOW"],
        parameters["MACD_SIGNAL"],
    )
    expected.update({
        "macd": expected_macd[0].iloc[-1],
        "macd_signal": expected_macd[1].iloc[-1],
        "macd_histogram": expected_macd[2].iloc[-1],
    })
    expected_bollinger = bollinger.calculate(
        data,
        parameters["BOLLINGER_PERIOD"],
        parameters["BOLLINGER_STD"],
    )
    expected.update({
        "bb_upper": expected_bollinger[0].iloc[-1],
        "bb_middle": expected_bollinger[1].iloc[-1],
        "bb_lower": expected_bollinger[2].iloc[-1],
    })

    old_defaults = {
        "EMA_FAST": 20,
        "EMA_SLOW": 50,
        "SMA_PERIOD": 20,
        "RSI_PERIOD": 14,
        "ATR_PERIOD": 14,
        "ADX_PERIOD": 14,
        "MACD_FAST": 12,
        "MACD_SLOW": 26,
        "MACD_SIGNAL": 9,
        "BOLLINGER_PERIOD": 20,
        "BOLLINGER_STD": 2,
    }
    assert {
        key: getattr(settings, key)
        for key in old_defaults
    } == old_defaults

    defaults = {
        "ema20": ema.calculate(data, 20).iloc[-1],
        "ema50": ema.calculate(data, 50).iloc[-1],
        "sma20": sma.calculate(data, 20).iloc[-1],
        "rsi": rsi.calculate(data, 14).iloc[-1],
        "atr": atr.calculate(data, 14).iloc[-1],
        "adx": adx.calculate(data, 14).iloc[-1],
    }
    default_macd = macd.calculate(data, 12, 26, 9)
    defaults.update({
        "macd": default_macd[0].iloc[-1],
        "macd_signal": default_macd[1].iloc[-1],
        "macd_histogram": default_macd[2].iloc[-1],
    })
    default_bollinger = bollinger.calculate(data, 20, 2)
    defaults.update({
        "bb_upper": default_bollinger[0].iloc[-1],
        "bb_middle": default_bollinger[1].iloc[-1],
        "bb_lower": default_bollinger[2].iloc[-1],
    })
    default_manager_output = IndicatorManager().get_indicators(data)
    for key, value in defaults.items():
        assert default_manager_output[key] == pytest.approx(float(value))

    worker = IsolatedResearchAnalysis(parameters)
    with worker:
        result = worker.analyze(
            data, prices[-1], "TESTUSD", 10000.0
        )

    indicators = result["indicators"]
    for key, value in expected.items():
        assert indicators[key] == pytest.approx(float(value))
        assert indicators[key] != pytest.approx(float(defaults[key]))
    assert {
        key: getattr(settings, key)
        for key in parameters
    } == original

    trade = RiskManager().build_trade(
        symbol="TESTUSD",
        signal="BUY",
        current_price=prices[-1],
        atr=indicators["atr"],
        account_balance=10000.0,
    )
    assert trade is not None
    assert trade["stop_loss"] == pytest.approx(
        round(prices[-1] - indicators["atr"], 6)
    )
    assert trade["take_profit"] == pytest.approx(
        round(prices[-1] + indicators["atr"] * 2, 6)
    )


def test_isolated_research_session_runs_backtest_in_worker():
    from decimal import Decimal
    import multiprocessing
    import os

    index = pd.date_range(
        "2026-11-30 10:00",
        periods=260,
        freq="min",
        tz="UTC",
    )
    prices = [100.0 + i * 0.02 for i in range(len(index))]
    data = pd.DataFrame({
        "Open": prices,
        "High": [price + 0.20 for price in prices],
        "Low": [price - 0.20 for price in prices],
        "Close": prices,
        "Volume": [1000.0] * len(prices),
    }, index=index)
    sizing_provider, economic_provider = (
        _f57b_monetary_providers(index)
    )
    original = settings.PHOENIX_WEIGHT_TREND
    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 40},
        timeout=60,
    )

    with worker:
        worker_pid = worker.process.pid
        assert worker_pid != os.getpid()
        result = worker.run_research_session(
            data=data,
            symbol="TESTUSD",
            initial_capital=Decimal("10000"),
            account_currency="USD",
            sizing_provider=sizing_provider,
            economic_inputs_provider=economic_provider,
        )

        assert worker.process.pid == worker_pid
        assert result["parameters"] == {
            "PHOENIX_WEIGHT_TREND": 40
        }
        assert isinstance(result["result"], dict)
        assert result["integrity_valid"] is True
        economics = result["result"]["economic_validation"]
        assert economics["status"] == "VALIDATED"
        assert economics["cost_ledger"]
        assert result["result"]["monetary_balance"] == (
            Decimal("10000") + economics["net_pnl"]
        )
        assert result["research_only"] is True
        assert result["execution_authorized"] is False
        assert result["promotion_authorized"] is False

    assert worker.process is None
    assert worker.connection is None
    assert settings.PHOENIX_WEIGHT_TREND == original
    after = {
        child.pid
        for child in multiprocessing.active_children()
    }
    assert after <= before


def test_research_session_rejects_invalid_and_unserializable_inputs():
    index = pd.date_range(
        "2026-11-30 10:00",
        periods=260,
        freq="min",
        tz="UTC",
    )
    prices = [100.0 + i * 0.02 for i in range(len(index))]
    data = pd.DataFrame({
        "Open": prices,
        "High": [price + 0.20 for price in prices],
        "Low": [price - 0.20 for price in prices],
        "Close": prices,
        "Volume": [1000.0] * len(prices),
    }, index=index)
    _, economic_provider = _f57b_monetary_providers(index)
    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 40},
        timeout=60,
    )

    with worker:
        with pytest.raises(ValueError, match="INVALID_RESEARCH_PROVIDER"):
            worker.run_research_session(
                data=data,
                symbol="TESTUSD",
                initial_capital=1,
                account_currency="USD",
                sizing_provider=None,
                economic_inputs_provider=economic_provider,
            )

        with pytest.raises(
            ValueError,
            match="UNSERIALIZABLE_RESEARCH_SESSION_INPUT",
        ):
            worker.run_research_session(
                data=data,
                symbol="TESTUSD",
                initial_capital=1,
                account_currency="USD",
                sizing_provider=lambda trade, at: None,
                economic_inputs_provider=economic_provider,
            )

        assert worker.process.is_alive()
        assert not worker._unusable
        analysis = worker.analyze(data, prices[-1], "TESTUSD", 10000)
        assert isinstance(analysis, dict)


def _call_unbound_research_session(connection):
    from Core.strategy_research_worker import run_research_session

    try:
        run_research_session(
            parameters={"PHOENIX_WEIGHT_TREND": 20},
            data=None,
            symbol="TESTUSD",
            initial_capital=None,
            account_currency="USD",
            sizing_provider=None,
            economic_inputs_provider=None,
        )
    except RuntimeError as error:
        connection.send(str(error))
    finally:
        connection.close()


def test_research_session_requires_worker_identity_not_process_name():
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(
        target=_call_unbound_research_session,
        args=(child,),
        name="NotMainProcess",
        daemon=True,
    )
    process.start()
    child.close()

    try:
        assert parent.poll(5)
        assert parent.recv() == "DEDICATED_WORKER_REQUIRED"
    finally:
        parent.close()
        process.join(timeout=3)
        if process.is_alive():
            process.terminate()
            process.join(timeout=3)
        assert not process.is_alive()
        process.close()


def test_research_session_timeout_terminates_worker():
    from decimal import Decimal
    import multiprocessing
    import time

    from Core.isolated_research_analysis import _active_ipc_threads

    index = pd.date_range(
        "2026-11-30 10:00",
        periods=260,
        freq="min",
        tz="UTC",
    )
    prices = [100.0 + i * 0.02 for i in range(len(index))]
    data = pd.DataFrame({
        "Open": prices,
        "High": [price + 0.20 for price in prices],
        "Low": [price - 0.20 for price in prices],
        "Close": prices,
        "Volume": [1000.0] * len(prices),
    }, index=index)
    sizing_provider, economic_provider = (
        _f57b_monetary_providers(index)
    )
    before_processes = {
        child.pid
        for child in multiprocessing.active_children()
    }

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 40},
        timeout=60,
    )

    with worker:
        worker.timeout = 1
        with pytest.raises(TimeoutError, match="RESEARCH_WORKER_TIMEOUT"):
            worker.run_research_session(
                data=data,
                symbol="TESTUSD",
                initial_capital=Decimal("10000"),
                account_currency="USD",
                sizing_provider=sizing_provider,
                economic_inputs_provider=_SlowEconomicInputsProvider(
                    economic_provider,
                    delay=3,
                ),
            )

        assert worker._unusable
        assert worker.process is None
        assert worker.connection is None

    deadline = time.monotonic() + 1
    while time.monotonic() < deadline and _active_ipc_threads():
        time.sleep(0.01)

    after_processes = {
        child.pid
        for child in multiprocessing.active_children()
    }
    assert after_processes <= before_processes
    assert not _active_ipc_threads()


def test_research_session_rejects_parent_process_execution():
    from Core.strategy_research_worker import run_research_session

    with pytest.raises(
        RuntimeError,
        match="DEDICATED_WORKER_REQUIRED",
    ):
        run_research_session(
            parameters={"PHOENIX_WEIGHT_TREND": 20},
            data=None,
            symbol="TESTUSD",
            initial_capital=None,
            account_currency="USD",
            sizing_provider=None,
            economic_inputs_provider=None,
        )


@pytest.mark.parametrize("parameters", [
    {"MODE": "LIVE"},
    {"MAX_RISK": 100},
    {"MT5_DEMO_TRADING_ENABLED": True},
    {"PHOENIX_WEIGHT_TREND": -1},
])
def test_isolated_analysis_rejects_parameters(parameters):
    with pytest.raises(ValueError):
        IsolatedResearchAnalysis(parameters)


def test_analysis_requires_started_worker():
    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20}
    )

    with pytest.raises(RuntimeError):
        worker.analyze(None, 100, "TESTUSD", 10000)

def test_isolated_walk_forward_fail_closed():
    from decimal import Decimal
    import multiprocessing

    from Core.isolated_research_analysis import (
        run_isolated_walk_forward,
    )

    original = settings.PHOENIX_WEIGHT_TREND

    index = pd.date_range(
        "2026-01-01",
        periods=240,
        freq="min",
        tz="UTC",
    )

    prices = [100 + i * 0.02 for i in range(240)]

    data = pd.DataFrame({
        "Open": prices,
        "High": [p + 0.05 for p in prices],
        "Low": [p - 0.05 for p in prices],
        "Close": prices,
        "Volume": [1000] * 240,
    }, index=index)

    selections = []
    provider_calls = []

    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    def selector(selection):
        selections.append(selection.index[-1])
        return {"PHOENIX_WEIGHT_TREND": 40}

    def sizing_provider(*args, **kwargs):
        provider_calls.append("SIZING")
        return None

    def economic_provider(*args, **kwargs):
        provider_calls.append("ECONOMIC")
        return None

    result = run_isolated_walk_forward(
        data=data,
        symbol="TESTUSD",
        selection_bars=200,
        evaluation_bars=20,
        strategy_selector=selector,
        initial_capital=Decimal("10000"),
        account_currency="USD",
        sizing_provider=sizing_provider,
        economic_inputs_provider=economic_provider,
    )

    report = result["report"]

    assert report["evaluation_mode"] == "WALK_FORWARD"
    assert report["planned_windows"] == 2
    assert report["processed_windows"] == 1
    assert report["status"] == "NOT_VALIDATED"
    assert report["final_capital"] is None

    assert selections == [index[199]]
    assert "SIZING" in provider_calls

    assert result["aggregate"] is None
    assert result["robustness"] is None
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False

    assert settings.PHOENIX_WEIGHT_TREND == original

    after = {
        child.pid
        for child in multiprocessing.active_children()
    }

    assert after <= before


def test_positive_integrated_isolated_walk_forward():
    from decimal import Decimal

    import multiprocessing

    from Core.isolated_research_analysis import run_isolated_walk_forward
    from Core.strategy_research_worker import SUPPORTED_PARAMETERS

    index = pd.date_range(
        "2026-11-30 10:00",
        periods=260,
        freq="min",
        tz="UTC",
    )

    prices = [100.0 + i * 0.02 for i in range(260)]
    data = pd.DataFrame({
        "Open": prices,
        "High": [price + 0.20 for price in prices],
        "Low": [price - 0.20 for price in prices],
        "Close": prices,
        "Volume": [1000.0] * 260,
    }, index=index)

    sizing_provider, economic_inputs_provider = (
        _f57b_monetary_providers(index)
    )

    selected_cutoffs = []
    received_parameters = []
    worker_pids = []

    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    parameters = {
        key: getattr(settings, key)
        for key in SUPPORTED_PARAMETERS
    }
    assert len(parameters) == 22
    parameters["PHOENIX_WEIGHT_TREND"] = 40
    parameters["BOLLINGER_STD"] = 1.5

    def selector(selection):
        selected_cutoffs.append(selection.index[-1])
        return parameters.copy()

    result = run_isolated_walk_forward(
        data=data,
        symbol="TESTUSD",
        selection_bars=200,
        evaluation_bars=20,
        strategy_selector=selector,
        initial_capital=Decimal("10000"),
        account_currency="USD",
        sizing_provider=sizing_provider,
        economic_inputs_provider=economic_inputs_provider,
    )

    report = result["report"]

    assert report["planned_windows"] == 3
    assert report["processed_windows"] == 3
    assert report["status"] == "COMPLETED"
    assert report["parameter_application_verified"] is True
    assert report["initial_capital"] == Decimal("10000")
    assert report["final_capital"] is not None

    assert len(selected_cutoffs) == 3
    assert selected_cutoffs[0] == index[199]
    assert selected_cutoffs[1] == index[219]
    assert selected_cutoffs[2] == index[239]

    initial_window_capital = report["windows"][0]["initial_capital"]
    second_window_capital = report["windows"][1]["initial_capital"]
    third_window_capital = report["windows"][2]["initial_capital"]
    first_balance = report["windows"][0]["result"]["monetary_balance"]
    second_balance = report["windows"][1]["result"]["monetary_balance"]

    assert initial_window_capital == Decimal("10000")
    assert second_window_capital == first_balance
    assert third_window_capital == second_balance

    operations = 0
    for window in report["windows"]:
        assert window["parameters"] == parameters
        assert window["parameter_application_verified"] is True
        assert window["integrity_valid"] is True
        assert window["result"]["quantitative_status"] == "COMPLETED"
        assert window["result"]["economic_validation"]["status"] == "VALIDATED"
        assert window["result"]["monetary_balance"] is not None
        operations += len(window["result"]["economic_validation"]["cost_ledger"])

    assert operations > 0
    assert result["aggregate"] is not None
    assert result["robustness"] is not None
    assert result["research_only"] is True
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False

    assert settings.PHOENIX_WEIGHT_TREND == 20
    assert settings.BOLLINGER_STD == 2

    after = {
        child.pid
        for child in multiprocessing.active_children()
    }
    assert after <= before

    print("WALK FORWARD WINDOWS COMPLETED:", report["processed_windows"])
    print("ECONOMIC OPERATIONS:", operations)
    print("INITIAL CAPITAL:", report["initial_capital"])
    print("FINAL CAPITAL:", report["final_capital"])
    print("AGGREGATE:", result["aggregate"])
    print("ROBUSTNESS:", result["robustness"])


def test_worker_start_timeout_closes_resources():
    import multiprocessing

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=0.000001,
    )

    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    with pytest.raises(TimeoutError, match="RESEARCH_WORKER_TIMEOUT"):
        worker.__enter__()

    assert worker.process is None
    assert worker.connection is None

    after = {
        child.pid
        for child in multiprocessing.active_children()
    }
    assert after <= before


def test_worker_analysis_error_closes_resources():
    import multiprocessing

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=5,
    )

    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    with worker:
        with pytest.raises(RuntimeError):
            worker.analyze(None, 100, "TESTUSD", 10000)

    assert worker.process is None
    assert worker.connection is None

    after = {
        child.pid
        for child in multiprocessing.active_children()
    }
    assert after <= before


def test_worker_abnormal_termination_is_rejected_and_closed():
    import multiprocessing

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=5,
    )

    with worker:
        process = worker.process
        process.terminate()
        process.join(timeout=3)
        terminated_pid = process.pid
        terminated_exitcode = process.exitcode

        with pytest.raises(RuntimeError, match="RESEARCH_WORKER_UNAVAILABLE"):
            worker.analyze(None, 100, "TESTUSD", 10000)

    assert worker.process is None
    assert worker.connection is None
    assert terminated_pid is not None
    assert terminated_exitcode is not None


def test_close_is_idempotent_after_context_exception():
    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=5,
    )

    with pytest.raises(RuntimeError, match="CONTEXT_TEST_EXCEPTION"):
        with worker:
            raise RuntimeError("CONTEXT_TEST_EXCEPTION")

    worker.close()

    assert worker.process is None
    assert worker.connection is None


def test_real_send_block_has_timeout_and_releases_thread():
    import threading
    import time

    from Core.isolated_research_analysis import (
        _active_ipc_threads,
        _send_with_timeout,
    )

    started = threading.Event()
    release = threading.Event()

    class BlockingConnection:
        def send(self, payload):
            started.set()
            if not release.wait(1):
                raise RuntimeError("send release missing")

    before = set(threading.enumerate())

    with pytest.raises(TimeoutError, match="RESEARCH_WORKER_SEND_TIMEOUT") as error:
        _send_with_timeout(BlockingConnection(), ("TEST",), 0.02)

    assert started.is_set()
    assert "PhoenixResearchIPC-send" in str(error.value)
    assert any(
        operation == "send"
        for _, operation in _active_ipc_threads()
    )
    release.set()

    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        residual = set(threading.enumerate()) - before
        if not residual:
            break
        time.sleep(0.01)

    assert not set(threading.enumerate()) - before


def test_real_recv_block_has_timeout_and_releases_thread():
    import threading
    import time

    from Core.isolated_research_analysis import (
        _active_ipc_threads,
        _receive_with_timeout,
    )

    started = threading.Event()
    release = threading.Event()

    class BlockingConnection:
        def recv(self):
            started.set()
            if not release.wait(1):
                raise RuntimeError("recv release missing")

    before = set(threading.enumerate())

    with pytest.raises(TimeoutError, match="RESEARCH_WORKER_RECV_TIMEOUT") as error:
        _receive_with_timeout(BlockingConnection(), 0.02)

    assert started.is_set()
    assert "PhoenixResearchIPC-recv" in str(error.value)
    assert any(
        operation == "recv"
        for _, operation in _active_ipc_threads()
    )
    release.set()

    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        residual = set(threading.enumerate()) - before
        if not residual:
            break
        time.sleep(0.01)

    assert not set(threading.enumerate()) - before


def test_real_close_block_has_timeout_and_releases_thread():
    import threading
    import time

    from Core.isolated_research_analysis import (
        _active_ipc_threads,
        _close_with_timeout,
    )

    started = threading.Event()
    release = threading.Event()

    class BlockingConnection:
        def close(self):
            started.set()
            release.wait(1)

    before = set(threading.enumerate())
    connection = BlockingConnection()

    with pytest.raises(TimeoutError, match="RESEARCH_WORKER_CLOSE_TIMEOUT") as error:
        _close_with_timeout(connection, 0.02)

    assert started.is_set()
    assert "PhoenixResearchIPC-close" in str(error.value)
    assert any(
        operation == "close"
        for _, operation in _active_ipc_threads(connection)
    )
    release.set()

    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        residual = set(threading.enumerate()) - before
        if not residual:
            break
        time.sleep(0.01)

    assert not set(threading.enumerate()) - before
    assert not _active_ipc_threads(connection)


def test_close_joins_after_kill_with_timeout():
    class FakeProcess:
        def __init__(self):
            self.pid = 1234
            self.join_calls = []
            self.terminated = False
            self.killed = False
            self.closed = False

        def join(self, timeout=None):
            self.join_calls.append(timeout)

        def is_alive(self):
            return not self.killed

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

        def close(self):
            self.closed = True

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=5,
    )
    process = FakeProcess()
    worker.process = process

    worker.close()

    assert process.terminated is True
    assert process.killed is True
    assert process.closed is True
    assert process.join_calls == [3, 3, 3]


def test_survivor_after_kill_is_reported_and_not_reused():
    class SurvivingProcess:
        pid = 1234

        def __init__(self):
            self.join_calls = []
            self.terminated = False
            self.killed = False
            self.closed = False

        def join(self, timeout=None):
            self.join_calls.append(timeout)

        def is_alive(self):
            return True

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

        def close(self):
            self.closed = True

    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=5,
    )
    process = SurvivingProcess()
    worker.process = process

    with pytest.raises(
        RuntimeError,
        match="RESEARCH_WORKER_SURVIVED_KILL",
    ):
        worker.close()

    assert process.terminated is True
    assert process.killed is True
    assert process.closed is False
    assert process.join_calls == [3, 3, 3]
    assert worker.process is process
    assert worker._unusable is True

    with pytest.raises(RuntimeError, match="RESEARCH_WORKER_UNAVAILABLE"):
        worker.analyze(None, 100, "TESTUSD", 10000)

    with pytest.raises(RuntimeError, match="WORKER_ALREADY_STARTED"):
        worker.__enter__()


def test_residual_send_thread_is_reported_retained_and_not_reused():
    import threading
    import time

    from Core.isolated_research_analysis import (
        _active_ipc_threads,
    )

    started = threading.Event()
    release = threading.Event()

    class BlockingConnection:
        def send(self, payload):
            started.set()
            release.wait(2)

        def close(self):
            return None

    class ProcessStoppedByTerminate:
        pid = 1234

        def __init__(self):
            self.alive = True

        def join(self, timeout=None):
            return None

        def is_alive(self):
            return self.alive

        def terminate(self):
            self.alive = False

        def kill(self):
            raise AssertionError("kill should not be needed")

        def close(self):
            return None

    connection = BlockingConnection()
    worker = IsolatedResearchAnalysis(
        {"PHOENIX_WEIGHT_TREND": 20},
        timeout=0.02,
    )
    worker.connection = connection
    worker.process = ProcessStoppedByTerminate()

    with pytest.raises(
        RuntimeError,
        match="RESEARCH_WORKER_IPC_THREADS_ACTIVE",
    ):
        worker.analyze(None, 100, "TESTUSD", 10000)

    assert started.is_set()
    assert worker._unusable is True
    assert worker.connection is connection
    assert any(
        operation == "send"
        for _, operation in _active_ipc_threads(connection)
    )

    with pytest.raises(RuntimeError, match="RESEARCH_WORKER_UNAVAILABLE"):
        worker.analyze(None, 100, "TESTUSD", 10000)

    release.set()
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        if not _active_ipc_threads(connection):
            break
        time.sleep(0.01)

    assert not _active_ipc_threads(connection)

    worker.close()
    assert worker.connection is None
