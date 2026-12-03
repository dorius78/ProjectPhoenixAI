import json
import math
import multiprocessing
import os
import subprocess
import sys
from pathlib import Path


BRAIN_PARAMETERS = frozenset({
    "PHOENIX_WEIGHT_TREND",
    "PHOENIX_WEIGHT_EMA",
    "PHOENIX_WEIGHT_MACD",
    "PHOENIX_WEIGHT_RSI",
    "PHOENIX_WEIGHT_ADX",
    "PHOENIX_WEIGHT_VOLUME",
    "PHOENIX_WEIGHT_BOS",
    "PHOENIX_WEIGHT_CHOCH",
    "PHOENIX_WEIGHT_FVG",
    "PHOENIX_WEIGHT_ORDER_BLOCK",
    "PHOENIX_WEIGHT_LIQUIDITY",
})

INDICATOR_PARAMETERS = frozenset({
    "EMA_FAST",
    "EMA_SLOW",
    "SMA_PERIOD",
    "RSI_PERIOD",
    "ATR_PERIOD",
    "ADX_PERIOD",
    "MACD_FAST",
    "MACD_SLOW",
    "MACD_SIGNAL",
    "BOLLINGER_PERIOD",
    "BOLLINGER_STD",
})

SUPPORTED_PARAMETERS = BRAIN_PARAMETERS | INDICATOR_PARAMETERS
INTEGER_PARAMETERS = INDICATOR_PARAMETERS - {"BOLLINGER_STD"}


def validate_research_parameters(parameters):
    if not isinstance(parameters, dict) or not parameters:
        raise ValueError("INVALID_PARAMETERS")

    for key, value in parameters.items():
        if key not in SUPPORTED_PARAMETERS:
            raise ValueError("UNSUPPORTED_PARAMETER")

        if type(value) not in (int, float):
            raise ValueError("INVALID_PARAMETER_VALUE")

        if not math.isfinite(value) or value < 0:
            raise ValueError("INVALID_PARAMETER_VALUE")

        if key in INTEGER_PARAMETERS and (
            type(value) is not int or value <= 0
        ):
            raise ValueError("INVALID_PARAMETER_VALUE")

        if key == "BOLLINGER_STD" and value <= 0:
            raise ValueError("INVALID_PARAMETER_VALUE")

    if "EMA_FAST" in parameters or "EMA_SLOW" in parameters:
        from Config import settings

        ema_fast = parameters.get("EMA_FAST", settings.EMA_FAST)
        ema_slow = parameters.get("EMA_SLOW", settings.EMA_SLOW)
        if ema_fast >= ema_slow:
            raise ValueError("INVALID_PARAMETER_COMBINATION")

    if "MACD_FAST" in parameters or "MACD_SLOW" in parameters:
        from Config import settings

        macd_fast = parameters.get("MACD_FAST", settings.MACD_FAST)
        macd_slow = parameters.get("MACD_SLOW", settings.MACD_SLOW)
        if macd_fast >= macd_slow:
            raise ValueError("INVALID_PARAMETER_COMBINATION")

    return dict(parameters)


def validate_brain_research_parameters(parameters):
    parameters = validate_research_parameters(parameters)
    if not set(parameters).issubset(BRAIN_PARAMETERS):
        raise ValueError("UNSUPPORTED_PARAMETER")
    return parameters


def evaluate_brain_isolated(*, parameters, analysis, risk):
    parameters = validate_brain_research_parameters(parameters)

    if not isinstance(analysis, dict) or not isinstance(risk, dict):
        raise ValueError("INVALID_ANALYSIS_INPUT")

    payload = json.dumps({
        "parameters": parameters,
        "analysis": analysis,
        "risk": risk,
    }, allow_nan=False)

    completed = subprocess.run(
        [sys.executable, "-m", "Core.strategy_research_worker"],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    lines = [
        line[7:] for line in completed.stdout.splitlines()
        if line.startswith("RESULT:")
    ]

    if len(lines) != 1:
        raise RuntimeError("INVALID_WORKER_RESPONSE")

    result = json.loads(lines[0])

    if result.get("parameters") != parameters:
        raise RuntimeError("PARAMETER_BINDING_FAILED")

    if result.get("execution_authorized") is not False:
        raise RuntimeError("INVALID_EXECUTION_FLAG")

    if result.get("promotion_authorized") is not False:
        raise RuntimeError("INVALID_PROMOTION_FLAG")

    return result


def main():
    from Config import settings

    if settings.MODE != "DEMO":
        raise RuntimeError("INVALID_RESEARCH_MODE")

    if settings.MT5_DEMO_TRADING_ENABLED is not False:
        raise RuntimeError("TRADING_ENABLED")

    if settings.STRATEGY_VALIDATION_POLICY is not None:
        raise RuntimeError("UNEXPECTED_VALIDATION_POLICY")

    payload = json.load(sys.stdin)

    parameters = validate_brain_research_parameters(
        payload["parameters"]
    )

    for key, value in parameters.items():
        if not hasattr(settings, key):
            raise ValueError("MISSING_SETTING")

        setattr(settings, key, value)

    from Core.phoenix_brain_logic import PhoenixBrainLogic

    decision = PhoenixBrainLogic().calculate(
        payload["analysis"],
        payload["risk"],
    )

    result = {
        "parameters": {
            key: getattr(settings, key)
            for key in parameters
        },
        "decision": decision,
        "research_only": True,
        "execution_authorized": False,
        "promotion_authorized": False,
    }

    print("RESULT:" + json.dumps(result, allow_nan=False))




def run_research_session(
    *,
    parameters,
    data,
    symbol,
    initial_capital,
    account_currency,
    sizing_provider,
    economic_inputs_provider,
    analysis_engine=None,
    worker_pid=None,
    parent_pid=None,
):
    from Config import settings

    parameters = validate_research_parameters(parameters)

    if settings.MODE != "DEMO":
        raise RuntimeError("INVALID_RESEARCH_MODE")

    if settings.MT5_DEMO_TRADING_ENABLED is not False:
        raise RuntimeError("TRADING_ENABLED")

    if settings.STRATEGY_VALIDATION_POLICY is not None:
        raise RuntimeError("UNEXPECTED_VALIDATION_POLICY")

    current_process = multiprocessing.current_process()
    parent_process = multiprocessing.parent_process()
    if (
        current_process.name == "MainProcess"
        or current_process.daemon is not True
        or worker_pid != os.getpid()
        or parent_pid != os.getppid()
        or parent_process is None
        or parent_process.pid != parent_pid
    ):
        raise RuntimeError("DEDICATED_WORKER_REQUIRED")

    for key in parameters:
        if not hasattr(settings, key):
            raise ValueError("MISSING_SETTING")

    original = {
        key: getattr(settings, key)
        for key in parameters
    }

    try:
        for key, value in parameters.items():
            setattr(settings, key, value)

        from Core.backtest_engine import BacktestEngine
        from Core.strategy_validator import StrategyValidator

        if analysis_engine is None:
            from Core.analysis_engine import AnalysisEngine

            analysis = AnalysisEngine()
        else:
            if not callable(getattr(analysis_engine, "analyze", None)):
                raise ValueError("INVALID_ANALYSIS_ENGINE")
            analysis = analysis_engine

        engine = BacktestEngine()

        result = engine.run_quantitative_backtest(
            data=data,
            symbol=symbol,
            analysis=analysis,
            initial_capital=initial_capital,
            account_currency=account_currency,
            sizing_provider=sizing_provider,
            economic_inputs_provider=economic_inputs_provider,
        )

        applied = {
            key: getattr(settings, key)
            for key in parameters
        }

        if applied != parameters:
            raise RuntimeError("PARAMETER_BINDING_FAILED")

        integrity = StrategyValidator().verify_quantitative_integrity(
            result
        )

        return {
            "parameters": applied,
            "result": result,
            "integrity_valid": integrity["valid"],
            "research_only": True,
            "execution_authorized": False,
            "promotion_authorized": False,
        }

    finally:
        for key, value in original.items():
            setattr(settings, key, value)





def run_research_walk_forward(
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
):
    from Config import settings

    if __name__ != "__main__":
        raise RuntimeError("DEDICATED_WORKER_REQUIRED")

    if settings.MODE != "DEMO":
        raise RuntimeError("INVALID_RESEARCH_MODE")

    if settings.MT5_DEMO_TRADING_ENABLED is not False:
        raise RuntimeError("TRADING_ENABLED")

    if settings.STRATEGY_VALIDATION_POLICY is not None:
        raise RuntimeError("UNEXPECTED_VALIDATION_POLICY")

    original = {
        key: getattr(settings, key)
        for key in SUPPORTED_PARAMETERS
    }

    def select_parameters(selection):
        for key, value in original.items():
            setattr(settings, key, value)

        return validate_research_parameters(
            strategy_selector(selection)
        )

    def analysis_factory(parameters):
        parameters = validate_research_parameters(parameters)

        for key, value in original.items():
            setattr(settings, key, value)

        for key, value in parameters.items():
            setattr(settings, key, value)

        from Core.analysis_engine import AnalysisEngine

        return AnalysisEngine()

    try:
        from Core.strategy_evaluation_protocol import (
            run_walk_forward,
            aggregate_walk_forward,
            assess_walk_forward_robustness,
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

    finally:
        for key, value in original.items():
            setattr(settings, key, value)



if __name__ == "__main__":
    main()
