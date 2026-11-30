"""Isolated Analysis Engine for offline strategy research."""

import multiprocessing
import math

from Core.strategy_research_worker import validate_research_parameters


def _worker(connection, parameters):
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

        connection.send(("READY", applied))

        while True:
            request = connection.recv()

            if request is None:
                break

            data, price, symbol, balance = request

            result = analysis.analyze(
                data,
                price,
                symbol,
                account_balance=balance,
            )

            connection.send(("RESULT", result))

    except EOFError:
        pass

    except Exception as error:
        try:
            connection.send(("ERROR", str(error)))
        except Exception:
            pass

    finally:
        connection.close()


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

    def _receive(self):
        if not self.connection.poll(self.timeout):
            raise TimeoutError("RESEARCH_WORKER_TIMEOUT")

        status, payload = self.connection.recv()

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
            args=(child, self.parameters),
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
        if self.process is None or not self.process.is_alive():
            raise RuntimeError("RESEARCH_WORKER_UNAVAILABLE")

        try:
            self.connection.send(
                (data, price, symbol, account_balance)
            )

            status, result = self._receive()

            if status != "RESULT" or not isinstance(result, dict):
                raise RuntimeError("INVALID_ANALYSIS_RESULT")

            return result

        except BaseException:
            self.close()
            raise

    def close(self):
        process = self.process
        connection = self.connection

        try:
            if connection is not None:
                try:
                    connection.send(None)
                except (OSError, EOFError):
                    pass
                finally:
                    connection.close()

            if process is not None and process.pid is not None:
                process.join(timeout=3)

                if process.is_alive():
                    process.terminate()
                    process.join(timeout=3)

                if process.is_alive():
                    process.kill()
                    process.join()

                process.close()

        finally:
            self.connection = None
            self.process = None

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
