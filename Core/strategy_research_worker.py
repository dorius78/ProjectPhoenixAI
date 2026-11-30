import json
import math
import subprocess
import sys
from pathlib import Path


SUPPORTED_PARAMETERS = frozenset({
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

    return dict(parameters)


def evaluate_brain_isolated(*, parameters, analysis, risk):
    parameters = validate_research_parameters(parameters)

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

    parameters = validate_research_parameters(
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
):
    from Config import settings

    parameters = validate_research_parameters(parameters)

    if settings.MODE != "DEMO":
        raise RuntimeError("INVALID_RESEARCH_MODE")

    if settings.MT5_DEMO_TRADING_ENABLED is not False:
        raise RuntimeError("TRADING_ENABLED")

    if settings.STRATEGY_VALIDATION_POLICY is not None:
        raise RuntimeError("UNEXPECTED_VALIDATION_POLICY")

    if __name__ != "__main__":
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

        from Core.analysis_engine import AnalysisEngine
        from Core.backtest_engine import BacktestEngine
        from Core.strategy_validator import StrategyValidator

        analysis = AnalysisEngine()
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
