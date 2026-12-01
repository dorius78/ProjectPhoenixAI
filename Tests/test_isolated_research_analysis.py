import pandas as pd
import pytest

from Config import settings
from Core.isolated_research_analysis import IsolatedResearchAnalysis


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
    from datetime import timedelta
    from decimal import Decimal

    import multiprocessing

    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence,
        InstrumentTerms,
        TradeCosts,
        PriceObservation,
        MoneyObservation,
    )
    from Core.isolated_research_analysis import run_isolated_walk_forward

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

    selected_cutoffs = []
    received_parameters = []
    worker_pids = []

    before = {
        child.pid
        for child in multiprocessing.active_children()
    }

    def selector(selection):
        selected_cutoffs.append(selection.index[-1])
        return {"PHOENIX_WEIGHT_TREND": 40}

    def sizing_provider(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": Decimal("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": Decimal("0.01"),
            "maximum_volume": Decimal("100"),
            "volume_step": Decimal("0.01"),
        }

    def economic_inputs_provider(trade):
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
            instrument=terms,
            costs=TradeCosts(
                spread_entry=price(opened, "synthetic-spread-entry"),
                spread_exit=price(closed, "synthetic-spread-exit"),
                slippage_entry=price(opened, "synthetic-slippage-entry"),
                slippage_exit=price(closed, "synthetic-slippage-exit"),
                commission_entry=money(opened, "synthetic-commission-entry", "2"),
                commission_exit=money(closed, "synthetic-commission-exit", "2"),
                financing=(money(closed, "synthetic-financing", "0"),),
            ),
            conversions={},
        )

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
