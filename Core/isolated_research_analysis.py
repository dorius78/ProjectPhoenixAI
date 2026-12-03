"""Isolated Analysis Engine for offline strategy research."""

import multiprocessing
import math
import os
import pickle
import threading
import time

from multiprocessing.reduction import ForkingPickler

from Core.strategy_research_worker import validate_research_parameters


_IPC_THREADS = {}
_IPC_THREADS_LOCK = threading.Lock()
_NO_IPC_RESULT = object()
_ALL_IPC_CONNECTIONS = object()


def _active_ipc_threads(connection=_ALL_IPC_CONNECTIONS):
    with _IPC_THREADS_LOCK:
        return tuple(
            (thread, operation)
            for thread, (active_connection, operation) in _IPC_THREADS.items()
            if (
                connection is _ALL_IPC_CONNECTIONS
                or active_connection is connection
            )
        )


def _run_ipc_with_timeout(connection, operation, action, timeout, timeout_code):
    result = []
    error = []
    thread_holder = {}

    def run():
        try:
            result.append(action())
        except BaseException as caught:
            error.append(caught)
        finally:
            with _IPC_THREADS_LOCK:
                _IPC_THREADS.pop(thread_holder["thread"], None)

    thread = threading.Thread(
        target=run,
        daemon=True,
        name="PhoenixResearchIPC-" + operation,
    )
    thread_holder["thread"] = thread
    with _IPC_THREADS_LOCK:
        _IPC_THREADS[thread] = (connection, operation)

    try:
        thread.start()
    except BaseException:
        with _IPC_THREADS_LOCK:
            _IPC_THREADS.pop(thread, None)
        raise

    thread.join(timeout)

    if thread.is_alive():
        raise TimeoutError(
            "{}: {}".format(timeout_code, thread.name)
        )

    if error:
        raise error[0]

    return result[0] if result else _NO_IPC_RESULT


def _send_with_timeout(connection, payload, timeout):
    _run_ipc_with_timeout(
        connection,
        "send",
        lambda: connection.send(payload),
        timeout,
        "RESEARCH_WORKER_SEND_TIMEOUT",
    )


def _receive_with_timeout(connection, timeout):
    result = _run_ipc_with_timeout(
        connection,
        "recv",
        connection.recv,
        timeout,
        "RESEARCH_WORKER_RECV_TIMEOUT",
    )

    if result is _NO_IPC_RESULT:
        raise EOFError

    return result


def _close_with_timeout(connection, timeout):
    if connection is None:
        return

    active_close = [
        thread.name
        for thread, operation in _active_ipc_threads(connection)
        if operation == "close"
    ]
    if active_close:
        raise TimeoutError(
            "RESEARCH_WORKER_CLOSE_THREAD_ACTIVE: "
            + ", ".join(active_close)
        )

    _run_ipc_with_timeout(
        connection,
        "close",
        connection.close,
        timeout,
        "RESEARCH_WORKER_CLOSE_TIMEOUT",
    )


def _worker(connection, parameters, timeout):
    try:
        from Config import settings

        if (
            settings.MODE != "DEMO"
            or settings.MT5_DEMO_TRADING_ENABLED is not False
            or settings.STRATEGY_VALIDATION_POLICY is not None
        ):
            raise RuntimeError("RESEARCH_SAFETY_GATE")

        parameters = validate_research_parameters(parameters)

        for key, value in parameters.items():
            setattr(settings, key, value)

        from Core.analysis_engine import AnalysisEngine

        analysis = AnalysisEngine()

        applied = {
            key: getattr(settings, key)
            for key in parameters
        }

        _send_with_timeout(connection, ("READY", applied), timeout)

        while True:
            if not connection.poll(timeout):
                raise TimeoutError("RESEARCH_WORKER_RECEIVE_TIMEOUT")

            request = _receive_with_timeout(connection, timeout)

            if request is None:
                break

            if (
                isinstance(request, tuple)
                and len(request) == 2
                and request[0] == "RESEARCH_SESSION"
            ):
                from Core.strategy_research_worker import (
                    run_research_session,
                )

                result = run_research_session(
                    parameters=parameters,
                    analysis_engine=analysis,
                    **request[1],
                )
                _send_with_timeout(
                    connection,
                    ("SESSION_RESULT", result),
                    timeout,
                )
                continue

            data, price, symbol, balance = request

            result = analysis.analyze(
                data,
                price,
                symbol,
                account_balance=balance,
            )

            _send_with_timeout(connection, ("RESULT", result), timeout)

    except EOFError:
        pass

    except Exception as error:
        try:
            _send_with_timeout(connection, ("ERROR", str(error)), timeout)
        except Exception:
            pass

    finally:
        _close_with_timeout(connection, timeout)


class IsolatedResearchAnalysis:

    def __init__(self, parameters, timeout=60):
        self.parameters = validate_research_parameters(parameters)

        if (
            type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("INVALID_TIMEOUT")

        self.timeout = timeout
        self.connection = None
        self.process = None
        self._unusable = False

    def _receive(self):
        if not self.connection.poll(self.timeout):
            raise TimeoutError("RESEARCH_WORKER_TIMEOUT")

        status, payload = _receive_with_timeout(
            self.connection,
            self.timeout,
        )

        if status == "ERROR":
            raise RuntimeError(payload)

        return status, payload

    def __enter__(self):
        if self.process is not None:
            raise RuntimeError("WORKER_ALREADY_STARTED")

        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()

        self.connection = parent
        self.process = context.Process(
            target=_worker,
            args=(child, self.parameters, self.timeout),
            daemon=True,
        )

        try:
            self.process.start()
            child.close()

            status, applied = self._receive()

            if status != "READY" or applied != self.parameters:
                raise RuntimeError("PARAMETER_BINDING_FAILED")

            return self

        except BaseException:
            child.close()
            self.close()
            raise

    def analyze(self, data, price, symbol, account_balance):
        if (
            self._unusable
            or self.process is None
            or not self.process.is_alive()
        ):
            raise RuntimeError("RESEARCH_WORKER_UNAVAILABLE")

        try:
            _send_with_timeout(
                self.connection,
                (data, price, symbol, account_balance),
                self.timeout,
            )

            status, result = self._receive()

            if status != "RESULT" or not isinstance(result, dict):
                raise RuntimeError("INVALID_ANALYSIS_RESULT")

            return result

        except BaseException as operation_error:
            self._unusable = True
            try:
                self.close()
            except Exception as cleanup_error:
                raise cleanup_error from operation_error
            raise

    def run_research_session(
        self,
        *,
        data,
        symbol,
        initial_capital,
        account_currency,
        sizing_provider,
        economic_inputs_provider,
    ):
        """Run a quantitative backtest using this isolated worker process."""
        if (
            self._unusable
            or self.process is None
            or not self.process.is_alive()
        ):
            raise RuntimeError("RESEARCH_WORKER_UNAVAILABLE")

        if (
            not callable(sizing_provider)
            or not callable(economic_inputs_provider)
        ):
            raise ValueError("INVALID_RESEARCH_PROVIDER")

        request = (
            "RESEARCH_SESSION",
            {
                "data": data,
                "symbol": symbol,
                "initial_capital": initial_capital,
                "account_currency": account_currency,
                "sizing_provider": sizing_provider,
                "economic_inputs_provider": economic_inputs_provider,
                "worker_pid": self.process.pid,
                "parent_pid": os.getpid(),
            },
        )

        try:
            ForkingPickler.dumps(request)
        except (AttributeError, TypeError, pickle.PickleError) as error:
            raise ValueError(
                "UNSERIALIZABLE_RESEARCH_SESSION_INPUT"
            ) from error

        try:
            _send_with_timeout(
                self.connection,
                request,
                self.timeout,
            )

            status, result = self._receive()

            if status != "SESSION_RESULT" or not isinstance(result, dict):
                raise RuntimeError("INVALID_RESEARCH_SESSION_RESULT")

            if result.get("parameters") != self.parameters:
                raise RuntimeError("PARAMETER_BINDING_FAILED")

            if (
                result.get("research_only") is not True
                or result.get("execution_authorized") is not False
                or result.get("promotion_authorized") is not False
            ):
                raise RuntimeError("INVALID_RESEARCH_SESSION_AUTHORIZATION")

            return result

        except BaseException as operation_error:
            self._unusable = True
            try:
                self.close()
            except Exception as cleanup_error:
                raise cleanup_error from operation_error
            raise

    def close(self):
        process = self.process
        connection = self.connection
        self._unusable = True
        errors = []
        connection_closed = connection is None
        process_closed = process is None
        process_survived = False

        try:
            if connection is not None:
                try:
                    _close_with_timeout(
                        connection,
                        min(self.timeout, 1.0),
                    )
                    connection_closed = True
                except Exception as error:
                    errors.append(str(error))

            if process is not None:
                if process.pid is None:
                    process.close()
                    process_closed = True
                else:
                    process.join(timeout=3)

                    if process.is_alive():
                        process.terminate()
                        process.join(timeout=3)

                    if process.is_alive():
                        process.kill()
                        process.join(timeout=3)

                    if process.is_alive():
                        process_survived = True
                        errors.append("RESEARCH_WORKER_SURVIVED_KILL")
                    else:
                        process.close()
                        process_closed = True

        finally:
            active_threads = _active_ipc_threads(connection)
            if active_threads:
                errors.append(
                    "RESEARCH_WORKER_IPC_THREADS_ACTIVE: "
                    + ", ".join(
                        "{} ({})".format(thread.name, operation)
                        for thread, operation in active_threads
                    )
                )

            if process_survived or (process is not None and not process_closed):
                self.process = process
            else:
                self.process = None

            if (
                connection is not None
                and (not connection_closed or active_threads)
            ):
                self.connection = connection
            else:
                self.connection = None

        if errors:
            raise RuntimeError(
                "RESEARCH_WORKER_CLEANUP_FAILED: "
                + "; ".join(dict.fromkeys(errors))
            )

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

def run_isolated_walk_forward(
    *,
    data,
    symbol,
    selection_bars,
    evaluation_bars,
    strategy_selector,
    initial_capital,
    account_currency,
    sizing_provider,
    economic_inputs_provider,
    timeout=60,
):
    from contextlib import ExitStack
    from Config import settings

    from Core.strategy_evaluation_protocol import (
        run_walk_forward,
        aggregate_walk_forward,
        assess_walk_forward_robustness,
    )

    if (
        settings.MODE != "DEMO"
        or settings.MT5_DEMO_TRADING_ENABLED is not False
        or settings.STRATEGY_VALIDATION_POLICY is not None
    ):
        raise RuntimeError("RESEARCH_SAFETY_GATE")

    if not callable(strategy_selector):
        raise ValueError("INVALID_STRATEGY_SELECTOR")

    def select_parameters(selection):
        return validate_research_parameters(
            strategy_selector(selection)
        )

    with ExitStack() as stack:
        def analysis_factory(parameters):
            stack.close()

            return stack.enter_context(
                IsolatedResearchAnalysis(
                    parameters,
                    timeout=timeout,
                )
            )

        report = run_walk_forward(
            data=data,
            symbol=symbol,
            selection_bars=selection_bars,
            evaluation_bars=evaluation_bars,
            strategy_selector=select_parameters,
            analysis_factory=analysis_factory,
            initial_capital=initial_capital,
            account_currency=account_currency,
            sizing_provider=sizing_provider,
            economic_inputs_provider=economic_inputs_provider,
        )

        return {
            "report": report,
            "aggregate": aggregate_walk_forward(report),
            "robustness": assess_walk_forward_robustness(report),
            "research_only": True,
            "execution_authorized": False,
            "promotion_authorized": False,
        }
