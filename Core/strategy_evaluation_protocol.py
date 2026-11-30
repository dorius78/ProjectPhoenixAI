from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True, slots=True, kw_only=True)
class EvaluationWindow:
    selection_start: datetime
    selection_cutoff: datetime
    evaluation_start: datetime
    evaluation_end: datetime

    def __post_init__(self):
        fields = (
            "selection_start",
            "selection_cutoff",
            "evaluation_start",
            "evaluation_end",
        )

        for field in fields:
            value = getattr(self, field)

            if (
                not isinstance(value, datetime)
                or value.tzinfo is None
                or value.utcoffset() is None
            ):
                raise ValueError("INVALID_WINDOW_TIMESTAMP")

            object.__setattr__(
                self, field, value.astimezone(timezone.utc)
            )

        if not (
            self.selection_start
            <= self.selection_cutoff
            < self.evaluation_start
            <= self.evaluation_end
        ):
            raise ValueError("INVALID_TEMPORAL_ORDER")


def split_evaluation_data(data, window, *, warmup_bars=100):
    import pandas as pd

    if not isinstance(window, EvaluationWindow):
        raise ValueError("INVALID_EVALUATION_WINDOW")

    if type(warmup_bars) is not int or warmup_bars < 100:
        raise ValueError("INVALID_WARMUP")

    if not isinstance(data, pd.DataFrame):
        raise ValueError("INVALID_DATASET")

    index = data.index

    if (
        not isinstance(index, pd.DatetimeIndex)
        or index.tz is None
        or index.hasnans
        or not index.is_unique
        or not index.is_monotonic_increasing
    ):
        raise ValueError("INVALID_DATASET_TIMELINE")

    normalized = data.copy(deep=True)
    normalized.index = index.tz_convert("UTC")

    selection = normalized.loc[
        window.selection_start:window.selection_cutoff
    ].copy(deep=True)

    evaluation = normalized.loc[
        window.evaluation_start:window.evaluation_end
    ].copy(deep=True)

    warmup = normalized.loc[
        normalized.index < window.evaluation_start
    ].tail(warmup_bars).copy(deep=True)

    if len(selection) <= warmup_bars:
        raise ValueError("INSUFFICIENT_SELECTION_DATA")

    if evaluation.empty:
        raise ValueError("MISSING_EVALUATION_DATA")

    if len(warmup) != warmup_bars:
        raise ValueError("INSUFFICIENT_WARMUP_DATA")

    if selection.index[-1] >= evaluation.index[0]:
        raise ValueError("TEMPORAL_OVERLAP")

    if warmup.index[-1] >= evaluation.index[0]:
        raise ValueError("FUTURE_WARMUP_DATA")

    return {
        "selection_data": selection,
        "evaluation_data": evaluation,
        "warmup_data": warmup,
        "evaluation_input": pd.concat(
            [warmup, evaluation]
        ).copy(deep=True),
        "warmup_bars": warmup_bars,
        "window": window,
        "promotion_authorized": False,
    }



@dataclass(frozen=True, slots=True, kw_only=True)
class FrozenStrategy:
    window: EvaluationWindow
    parameters: tuple
    digest: str


def freeze_strategy(parameters, window):
    import hashlib
    import json

    from Core.strategy_discovery import StrategyDiscovery

    if not isinstance(window, EvaluationWindow):
        raise ValueError("INVALID_EVALUATION_WINDOW")

    validated = StrategyDiscovery._validate_parameter_updates(
        parameters
    )

    if not validated:
        raise ValueError("EMPTY_STRATEGY_PARAMETERS")

    frozen = tuple(sorted(validated.items()))

    payload = {
        "schema_version": 1,
        "parameters": dict(frozen),
        "window": {
            name: getattr(window, name).isoformat()
            for name in (
                "selection_start",
                "selection_cutoff",
                "evaluation_start",
                "evaluation_end",
            )
        },
    }

    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")

    return FrozenStrategy(
        window=window,
        parameters=frozen,
        digest=hashlib.sha256(encoded).hexdigest(),
    )


def verify_frozen_strategy(strategy):
    try:
        if not isinstance(strategy, FrozenStrategy):
            return False

        rebuilt = freeze_strategy(
            dict(strategy.parameters),
            strategy.window,
        )

        return rebuilt == strategy

    except (TypeError, ValueError, AttributeError, ArithmeticError):
        return False



def run_out_of_sample(
    *,
    data,
    strategy,
    symbol,
    analysis_factory,
    initial_capital,
    account_currency,
    sizing_provider,
    economic_inputs_provider,
):
    from Core.backtest_engine import BacktestEngine
    from Core.strategy_validator import StrategyValidator

    if not verify_frozen_strategy(strategy):
        raise ValueError("INVALID_FROZEN_STRATEGY")

    if not callable(analysis_factory):
        raise ValueError("INVALID_ANALYSIS_FACTORY")

    partitions = split_evaluation_data(
        data, strategy.window, warmup_bars=100
    )

    parameters = dict(strategy.parameters)
    analysis = analysis_factory(parameters.copy())

    if not callable(getattr(analysis, "analyze", None)):
        raise ValueError("INVALID_ANALYSIS_ENGINE")

    engine = BacktestEngine()

    result = engine.run_quantitative_backtest(
        data=partitions["evaluation_input"],
        symbol=symbol,
        analysis=analysis,
        initial_capital=initial_capital,
        account_currency=account_currency,
        sizing_provider=sizing_provider,
        economic_inputs_provider=economic_inputs_provider,
    )

    window = strategy.window

    for trade in engine.history:
        opened = trade["open_time"]
        closed = trade["close_time"]

        if not (
            window.evaluation_start
            <= opened
            <= closed
            <= window.evaluation_end
        ):
            raise ValueError("TRADE_OUTSIDE_EVALUATION_WINDOW")

    integrity = StrategyValidator().verify_quantitative_integrity(
        result
    )

    return {
        "evaluation_mode": "OUT_OF_SAMPLE",
        "strategy_digest": strategy.digest,
        "parameters": parameters,
        "selection_cutoff": window.selection_cutoff.isoformat(),
        "evaluation_start": window.evaluation_start.isoformat(),
        "evaluation_end": window.evaluation_end.isoformat(),
        "selection_bars": len(partitions["selection_data"]),
        "evaluation_bars": len(partitions["evaluation_data"]),
        "warmup_bars": partitions["warmup_bars"],
        "integrity_valid": integrity["valid"],
        "result": result,
        "parameter_application_verified": False,
        "execution_authorized": False,
        "promotion_authorized": False,
    }



def build_walk_forward_windows(
    data,
    *,
    selection_bars,
    evaluation_bars,
    step_bars=None,
):
    import pandas as pd

    if step_bars is None:
        step_bars = evaluation_bars

    for value in (
        selection_bars,
        evaluation_bars,
        step_bars,
    ):
        if type(value) is not int or value <= 0:
            raise ValueError("INVALID_WINDOW_SIZE")

    if selection_bars <= 100:
        raise ValueError("INSUFFICIENT_SELECTION_WINDOW")

    if step_bars != evaluation_bars:
        raise ValueError("NON_CONTIGUOUS_EVALUATION_WINDOWS")

    if not isinstance(data, pd.DataFrame):
        raise ValueError("INVALID_DATASET")

    index = data.index

    if (
        not isinstance(index, pd.DatetimeIndex)
        or index.tz is None
        or index.hasnans
        or not index.is_unique
        or not index.is_monotonic_increasing
    ):
        raise ValueError("INVALID_DATASET_TIMELINE")

    index = index.tz_convert("UTC")
    windows = []
    offset = 0

    while offset + selection_bars + evaluation_bars <= len(index):
        cutoff = offset + selection_bars - 1
        start = cutoff + 1
        end = start + evaluation_bars - 1

        window = EvaluationWindow(
            selection_start=index[offset],
            selection_cutoff=index[cutoff],
            evaluation_start=index[start],
            evaluation_end=index[end],
        )

        if windows:
            if windows[-1].evaluation_end >= window.evaluation_start:
                raise ValueError("OVERLAPPING_EVALUATION_WINDOWS")

        windows.append(window)
        offset += step_bars

    if len(windows) < 2:
        raise ValueError("INSUFFICIENT_WALK_FORWARD_WINDOWS")

    return tuple(windows)



def run_walk_forward(
    *,
    data,
    symbol,
    selection_bars,
    evaluation_bars,
    strategy_selector,
    analysis_factory,
    initial_capital,
    account_currency,
    sizing_provider,
    economic_inputs_provider,
):
    from decimal import Decimal

    if (
        not isinstance(initial_capital, Decimal)
        or not initial_capital.is_finite()
        or initial_capital <= 0
    ):
        raise ValueError("INVALID_INITIAL_CAPITAL")

    if not callable(strategy_selector):
        raise ValueError("INVALID_STRATEGY_SELECTOR")

    windows = build_walk_forward_windows(
        data,
        selection_bars=selection_bars,
        evaluation_bars=evaluation_bars,
    )

    reports = []
    capital = initial_capital
    status = "COMPLETED"
    reason = "ALL_WINDOWS_COMPLETED"

    for number, window in enumerate(windows, start=1):
        parts = split_evaluation_data(data, window)

        parameters = strategy_selector(
            parts["selection_data"].copy(deep=True)
        )

        strategy = freeze_strategy(parameters, window)

        report = run_out_of_sample(
            data=data,
            strategy=strategy,
            symbol=symbol,
            analysis_factory=analysis_factory,
            initial_capital=capital,
            account_currency=account_currency,
            sizing_provider=sizing_provider,
            economic_inputs_provider=economic_inputs_provider,
        )

        report["cycle"] = number
        report["initial_capital"] = capital

        reports.append(report)

        result = report["result"]

        if (
            result.get("quantitative_status") != "COMPLETED"
            or report.get("integrity_valid") is not True
        ):
            status = "NOT_VALIDATED"
            reason = "WINDOW_VALIDATION_FAILED"
            break

        balance = result.get("monetary_balance")

        if (
            not isinstance(balance, Decimal)
            or not balance.is_finite()
            or balance <= 0
        ):
            status = "NOT_VALIDATED"
            reason = "INVALID_WINDOW_BALANCE"
            break

        capital = balance

    return {
        "evaluation_mode": "WALK_FORWARD",
        "status": status,
        "reason": reason,
        "symbol": symbol,
        "account_currency": account_currency,
        "initial_capital": initial_capital,
        "final_capital": (
            capital if status == "COMPLETED" else None
        ),
        "planned_windows": len(windows),
        "processed_windows": len(reports),
        "windows": reports,
        "parameter_application_verified": False,
        "execution_authorized": False,
        "promotion_authorized": False,
    }



def aggregate_walk_forward(report):
    from decimal import Decimal, localcontext, Inexact
    from Core.strategy_validator import StrategyValidator

    try:
        if report["evaluation_mode"] != "WALK_FORWARD":
            return None

        if report["status"] != "COMPLETED":
            return None

        if report["promotion_authorized"] is not False:
            return None

        if report["execution_authorized"] is not False:
            return None

        windows = report["windows"]
        planned = report["planned_windows"]
        processed = report["processed_windows"]

        if type(planned) is not int or type(processed) is not int:
            return None

        if not isinstance(windows, list):
            return None

        if not (planned == processed == len(windows) >= 2):
            return None

        initial = report["initial_capital"]
        currency = report["account_currency"]

        if (
            not isinstance(initial, Decimal)
            or not initial.is_finite()
            or initial <= 0
        ):
            return None

        balance = initial
        peak = initial
        drawdown = Decimal("0")
        profits = Decimal("0")
        losses = Decimal("0")
        wins = defeats = breakeven = 0
        previous_end = None

        validator = StrategyValidator()

        with localcontext() as ctx:
            ctx.prec = 64
            ctx.traps[Inexact] = True

            for number, window in enumerate(windows, start=1):
                if type(window["cycle"]) is not int:
                    return None

                if window["cycle"] != number:
                    return None

                if window["initial_capital"] != balance:
                    return None

                if window["integrity_valid"] is not True:
                    return None

                if window["promotion_authorized"] is not False:
                    return None

                if window["execution_authorized"] is not False:
                    return None

                cutoff = datetime.fromisoformat(
                    window["selection_cutoff"]
                )
                start = datetime.fromisoformat(
                    window["evaluation_start"]
                )
                end = datetime.fromisoformat(
                    window["evaluation_end"]
                )

                if any(
                    value.utcoffset() is None
                    for value in (cutoff, start, end)
                ):
                    return None

                if not cutoff < start <= end:
                    return None

                if previous_end is not None and previous_end >= start:
                    return None

                previous_end = end

                result = window["result"]
                integrity = validator.verify_quantitative_integrity(
                    result
                )

                if integrity["valid"] is not True:
                    return None

                metrics = integrity["metrics"]

                if metrics["account_currency"] != currency:
                    return None

                if metrics["initial_capital"] != balance:
                    return None

                ledger = result["economic_validation"]["cost_ledger"]

                for trade in ledger:
                    pnl = Decimal(str(trade["net_pnl"]))

                    if not pnl.is_finite():
                        return None

                    balance += pnl

                    if balance <= 0:
                        return None

                    peak = max(peak, balance)
                    drawdown = max(drawdown, peak - balance)

                    if pnl > 0:
                        wins += 1
                        profits += pnl
                    elif pnl < 0:
                        defeats += 1
                        losses -= pnl
                    else:
                        breakeven += 1

                if balance != result["monetary_balance"]:
                    return None

            if balance != report["final_capital"]:
                return None

            net = balance - initial

            if net != profits - losses:
                return None

        total = wins + defeats + breakeven

        if total == 0:
            return None

        with localcontext() as ctx:
            ctx.prec = 28
            ctx.traps[Inexact] = False

            return {
                "account_currency": currency,
                "initial_capital": initial,
                "capital": balance,
                "net_profit": net,
                "winning_trade_pnl": profits,
                "losing_trade_pnl": losses,
                "total_trades": total,
                "wins": wins,
                "losses": defeats,
                "breakeven": breakeven,
                "win_rate": Decimal(wins) * 100 / total,
                "profit_factor": profits / losses if losses else None,
                "roi": net * 100 / initial,
                "max_drawdown": drawdown,
                "max_drawdown_unit": "account_currency",
                "drawdown_basis": "closed_trade_balance",
                "validated_windows": len(windows),
                "execution_authorized": False,
                "promotion_authorized": False,
            }

    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
        return None



def assess_walk_forward_robustness(report):
    from decimal import Decimal, localcontext

    aggregate = aggregate_walk_forward(report)

    if aggregate is None:
        return None

    try:
        profits = []
        returns = []
        drawdowns = []
        trade_counts = []

        with localcontext() as ctx:
            ctx.prec = 28

            for window in report["windows"]:
                metrics = window["result"]["net_metrics"]

                initial = Decimal(str(metrics["initial_capital"]))
                net = Decimal(str(metrics["net_profit"]))
                drawdown = Decimal(str(metrics["max_drawdown"]))

                profits.append(net)
                returns.append(net * 100 / initial)
                drawdowns.append(drawdown)
                trade_counts.append(metrics["total_trades"])

            count = len(profits)

            positive = sum(value > 0 for value in profits)
            negative = sum(value < 0 for value in profits)
            neutral = count - positive - negative

            positive_profit = sum(
                (value for value in profits if value > 0),
                Decimal("0"),
            )

            concentration = (
                max(profits) * 100 / positive_profit
                if positive_profit > 0 else None
            )

            average_return = sum(returns) / count

            variance = sum(
                (value - average_return) ** 2
                for value in returns
            ) / count

            return {
                "aggregate_metrics": aggregate,
                "total_windows": count,
                "profitable_windows": positive,
                "losing_windows": negative,
                "breakeven_windows": neutral,
                "profitable_windows_percent":
                    Decimal(positive) * 100 / count,
                "best_window_net_profit": max(profits),
                "worst_window_net_profit": min(profits),
                "best_window_return_percent": max(returns),
                "worst_window_return_percent": min(returns),
                "average_window_return_percent": average_return,
                "window_return_stddev_percent": variance.sqrt(),
                "profit_concentration_percent": concentration,
                "worst_window_drawdown": max(drawdowns),
                "minimum_window_trades": min(trade_counts),
                "net_profit_without_best_window":
                    aggregate["net_profit"] - max(profits),
                "robustness_status": "MEASURED_NOT_APPROVED",
                "execution_authorized": False,
                "promotion_authorized": False,
            }

    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
        return None
