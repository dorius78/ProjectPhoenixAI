"""
========================================
PROJECT PHOENIX AI
Strategy Discovery
E75
========================================
"""

import math
from itertools import product

from Logs.logger import Logger
from Config import settings


class StrategyDiscovery:

    # Strategy search may tune signal and trade-construction parameters only.
    # Runtime mode, execution gates, risk caps, validation policy, account
    # capital, costs, and database paths are intentionally not tunable.
    TUNABLE_PARAMETERS = frozenset({
        "EMA_PERIOD", "EMA_FAST", "EMA_SLOW", "SMA_PERIOD", "RSI_PERIOD",
        "ATR_PERIOD", "ADX_PERIOD", "MACD_FAST", "MACD_SLOW",
        "MACD_SIGNAL", "BOLLINGER_PERIOD", "BOLLINGER_STD",
        "STOP_LOSS_ATR", "TAKE_PROFIT_ATR", "MIN_CONFIDENCE",
        "PHOENIX_WEIGHT_TREND", "PHOENIX_WEIGHT_EMA",
        "PHOENIX_WEIGHT_MACD", "PHOENIX_WEIGHT_RSI",
        "PHOENIX_WEIGHT_ADX", "PHOENIX_WEIGHT_VOLUME",
        "PHOENIX_WEIGHT_BOS", "PHOENIX_WEIGHT_CHOCH",
        "PHOENIX_WEIGHT_FVG", "PHOENIX_WEIGHT_ORDER_BLOCK",
        "PHOENIX_WEIGHT_LIQUIDITY", "PHOENIX_CONFLICT_THRESHOLD",
        "PHOENIX_MIN_ADVANTAGE", "PHOENIX_MIN_CONFIDENCE",
        "PHOENIX_STRONG_ADVANTAGE", "PHOENIX_STRONG_CONFIDENCE",
        "PHOENIX_CONFIDENCE_NO_CONFLICT_BONUS",
        "PHOENIX_CONFIDENCE_CONFLICT_PENALTY",
        "PHOENIX_CONFIDENCE_RISK_MEDIUM_PENALTY",
        "PHOENIX_CONFIDENCE_RISK_HIGH_PENALTY",
    })

    def __init__(self):

        self.candidates = []

        Logger.success(
            "Strategy Discovery V1 inizializzato."
        )

    # =====================================
    # GENERAZIONE STRATEGIE
    # =====================================

    def generate_candidates(self, parameter_space):

        self.candidates = []

        if not parameter_space:
            return []

        keys = list(parameter_space.keys())

        values = [
            parameter_space[key]
            for key in keys
        ]

        for combination in product(*values):

            candidate = dict(
                zip(keys, combination)
            )

            self.candidates.append(
                candidate
            )

        Logger.info(
            f"Strategie candidate generate: "
            f"{len(self.candidates)}"
        )

        return self.candidates

    # =====================================
    # VALUTAZIONE
    # =====================================

    def evaluate_candidate(
        self,
        candidate,
        backtest_function
    ):

        if not callable(backtest_function):
            raise ValueError(
                "backtest_function non valida."
            )

        result = backtest_function(
            candidate
        )

        if not isinstance(result, dict):
            result = {
                "result": result
            }

        return {
            "strategy": candidate,
            "result": result
        }

    # =====================================
    # RANKING
    # =====================================

    def rank_candidates(
        self,
        results,
        metric="profit"
    ):

        if not results:
            return []

        scored = []
        for item in results:
            if not isinstance(item, dict):
                continue
            result = item.get("result")
            if not isinstance(result, dict):
                continue
            value = result.get(metric)
            if isinstance(value, bool):
                continue
            try:
                numeric_value = float(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(numeric_value):
                continue
            scored.append((numeric_value, item))

        return [
            item
            for _, item in sorted(
                scored,
                key=lambda entry: entry[0],
                reverse=True,
            )
        ]

    # =====================================
    # MIGLIORE STRATEGIA
    # =====================================

    def get_best(
        self,
        results,
        metric="profit"
    ):

        ranked = self.rank_candidates(
            results,
            metric
        )

        if not ranked:
            return None

        return ranked[0]

    # =====================================
    # PARAMETRI PHOENIX
    # =====================================

    def apply_parameters(self, parameters):

        validated = self._validate_parameter_updates(parameters)
        for key, value in validated.items():
            setattr(settings, key, value)

    def restore_parameters(self, original_parameters):

        validated = self._validate_parameter_updates(
            original_parameters,
            error_label="original_parameters",
        )
        for key, value in validated.items():
            setattr(settings, key, value)

    @classmethod
    def _validate_parameter_updates(
        cls,
        parameters,
        error_label="parameters",
        validate_period_combinations=True,
    ):
        if not isinstance(parameters, dict):
            raise ValueError(f"{error_label} deve essere un dizionario.")

        validated = {}
        for key, value in parameters.items():
            if key not in cls.TUNABLE_PARAMETERS or not hasattr(settings, key):
                raise ValueError(f"Parametro non autorizzato per Strategy Discovery: {key}")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"Valore numerico richiesto per {key}.")
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"Valore non valido per {key}.")

            current = getattr(settings, key)
            if key == "BOLLINGER_STD":
                pass
            elif isinstance(current, int) and not isinstance(current, bool):
                if not isinstance(value, int):
                    raise ValueError(f"Valore intero richiesto per {key}.")
            elif not isinstance(current, float):
                raise ValueError(f"Tipo di configurazione non supportato per {key}.")

            if (
                key.endswith("_PERIOD")
                or key in {
                    "EMA_FAST",
                    "EMA_SLOW",
                    "MACD_FAST",
                    "MACD_SLOW",
                    "MACD_SIGNAL",
                    "STOP_LOSS_ATR",
                    "TAKE_PROFIT_ATR",
                    "BOLLINGER_STD",
                }
            ) and value <= 0:
                raise ValueError(f"Valore deve essere positivo per {key}.")
            if key in {"MIN_CONFIDENCE", "PHOENIX_MIN_CONFIDENCE", "PHOENIX_STRONG_CONFIDENCE"} and value > 100:
                raise ValueError(f"Confidence fuori intervallo per {key}.")
            validated[key] = value

        if validate_period_combinations:
            ema_fast = validated.get("EMA_FAST", settings.EMA_FAST)
            ema_slow = validated.get("EMA_SLOW", settings.EMA_SLOW)
            if ema_fast >= ema_slow:
                raise ValueError("EMA_FAST deve essere inferiore a EMA_SLOW.")

            macd_fast = validated.get("MACD_FAST", settings.MACD_FAST)
            macd_slow = validated.get("MACD_SLOW", settings.MACD_SLOW)
            if macd_fast >= macd_slow:
                raise ValueError("MACD_FAST deve essere inferiore a MACD_SLOW.")

        return validated

    @classmethod
    def validate_parameter_space(cls, parameter_space):
        if not isinstance(parameter_space, dict):
            raise ValueError("parameter_space deve essere un dizionario.")

        for key, values in parameter_space.items():
            if not isinstance(values, (list, tuple)) or not values:
                raise ValueError(f"Spazio parametri non valido per {key}.")
            for value in values:
                cls._validate_parameter_updates(
                    {key: value},
                    validate_period_combinations=False,
                )

        ema_fast_values = parameter_space.get(
            "EMA_FAST", [settings.EMA_FAST]
        )
        ema_slow_values = parameter_space.get(
            "EMA_SLOW", [settings.EMA_SLOW]
        )
        if any(fast >= slow for fast in ema_fast_values for slow in ema_slow_values):
            raise ValueError("Combinazione EMA_FAST/EMA_SLOW non valida.")

        macd_fast_values = parameter_space.get(
            "MACD_FAST", [settings.MACD_FAST]
        )
        macd_slow_values = parameter_space.get(
            "MACD_SLOW", [settings.MACD_SLOW]
        )
        if any(fast >= slow for fast in macd_fast_values for slow in macd_slow_values):
            raise ValueError("Combinazione MACD_FAST/MACD_SLOW non valida.")
    # =====================================
    # RESET
    # =====================================

    def reset(self):

        self.candidates.clear()

        Logger.info(
            "Strategy Discovery azzerato."
        )
