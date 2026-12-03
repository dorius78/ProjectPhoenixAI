from dataclasses import dataclass
from datetime import date, datetime, timezone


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
    daily_risk_context=None,
):
    from Core.backtest_engine import BacktestEngine
    from Core.isolated_research_analysis import IsolatedResearchAnalysis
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

    parameter_application_verified = (
        isinstance(analysis, IsolatedResearchAnalysis)
        and analysis.parameters == parameters
        and analysis.process is not None
        and analysis.process.is_alive()
    )

    engine = BacktestEngine()

    result = engine.run_quantitative_backtest(
        data=partitions["evaluation_input"],
        symbol=symbol,
        analysis=analysis,
        initial_capital=initial_capital,
        account_currency=account_currency,
        sizing_provider=sizing_provider,
        economic_inputs_provider=economic_inputs_provider,
        daily_risk_context=daily_risk_context,
    )

    parameter_application_verified = (
        parameter_application_verified
        and analysis.parameters == parameters
        and analysis.process is not None
        and analysis.process.is_alive()
    )
    if (
        result.get("quantitative_status") == "COMPLETED"
        and (
            engine.daily_risk_start_context is None
            or engine.daily_risk_context is None
        )
    ):
        raise ValueError("DAILY_RISK_CONTEXT_UNAVAILABLE")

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
        "parameter_application_verified": parameter_application_verified,
        "daily_risk_start_context": engine.daily_risk_start_context,
        "daily_risk_context": engine.daily_risk_context,
        "historical_evidence_gate": result["historical_evidence_gate"],
        "operational_gate": result["operational_gate"],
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
    daily_risk_context = None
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
            daily_risk_context=daily_risk_context,
        )

        report["cycle"] = number
        report["initial_capital"] = capital

        reports.append(report)
        daily_risk_context = report["daily_risk_context"]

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
        "parameter_application_verified": bool(reports) and all(
            item.get("parameter_application_verified") is True
            for item in reports
        ),
        "daily_risk_context": daily_risk_context,
        "historical_evidence_gate": {
            "status": "BLOCKED",
            "reason": "AUTHENTICATED_HISTORICAL_SOURCE_NOT_CONFIGURED",
            "execution_authorized": False,
            "promotion_authorized": False,
        },
        "operational_gate": "BLOCKED",
        "execution_authorized": False,
        "promotion_authorized": False,
    }


def _reconcile_walk_forward_equity(windows, initial_capital):
    from decimal import Decimal

    peak = initial_capital
    drawdown = Decimal("0")
    observations = 0
    previous_time = None
    intratrade_drawdown_status = "NOT_APPLICABLE"

    try:
        for window in windows:
            result = window["result"]
            mark_report = result["mark_to_market"]
            curve = mark_report["equity_curve"]
            if (
                mark_report["status"] != "VALIDATED"
                or not isinstance(curve, list)
                or not curve
                or curve[0]["equity"] != window["initial_capital"]
                or curve[-1]["equity"] != result["monetary_balance"]
            ):
                return None

            for index, row in enumerate(curve):
                mark_time = datetime.fromisoformat(row["timestamp"])
                equity = row["equity"]
                if (
                    mark_time.utcoffset() is None
                    or not isinstance(equity, Decimal)
                    or not equity.is_finite()
                    or equity <= 0
                    or (
                        index == 0
                        and previous_time is not None
                        and mark_time <= previous_time
                    )
                    or (
                        index > 0
                        and previous_time is not None
                        and mark_time < previous_time
                    )
                ):
                    return None
                peak = max(peak, equity)
                drawdown = max(drawdown, peak - equity)
                observations += 1
                previous_time = mark_time

            if (
                mark_report["intratrade_drawdown"]["status"]
                == "NOT_VALIDATED"
            ):
                intratrade_drawdown_status = "NOT_VALIDATED"

        if observations == 0:
            return None

        return {
            "status": "VALIDATED",
            "peak_equity": peak,
            "max_observed_drawdown": drawdown,
            "observations": observations,
            "drawdown_basis": (
                "observed_bar_close_and_utc_day_open_across_windows"
            ),
            "intratrade_drawdown_status": intratrade_drawdown_status,
            "execution_authorized": False,
            "promotion_authorized": False,
        }
    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
        return None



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

        if report["operational_gate"] != "BLOCKED":
            return None

        if report["historical_evidence_gate"] != {
            "status": "BLOCKED",
            "reason": "AUTHENTICATED_HISTORICAL_SOURCE_NOT_CONFIGURED",
            "execution_authorized": False,
            "promotion_authorized": False,
        }:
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

        if report.get("daily_risk_context") != windows[-1].get(
            "daily_risk_context"
        ):
            return None

        application_verified = all(
            window.get("parameter_application_verified") is True
            for window in windows
        )
        if report.get("parameter_application_verified") is not application_verified:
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

        def valid_daily_context(context):
            if (
                not isinstance(context, dict)
                or set(context) != {"utc_day", "day_start_balance"}
                or type(context["utc_day"]) is not str
                or not isinstance(context["day_start_balance"], Decimal)
                or not context["day_start_balance"].is_finite()
                or context["day_start_balance"] <= 0
            ):
                return False
            try:
                context_day = date.fromisoformat(context["utc_day"])
            except ValueError:
                return False
            return context_day.isoformat() == context["utc_day"]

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

                daily_start = window["daily_risk_start_context"]
                daily_end = window["daily_risk_context"]
                if (
                    not valid_daily_context(daily_start)
                    or not valid_daily_context(daily_end)
                ):
                    return None

                start_day = start.astimezone(timezone.utc).date().isoformat()
                end_day = end.astimezone(timezone.utc).date().isoformat()
                if (
                    daily_start["utc_day"] != start_day
                    or daily_end["utc_day"] != end_day
                ):
                    return None

                if number == 1:
                    expected_day_start = initial
                else:
                    previous_daily_end = windows[number - 2][
                        "daily_risk_context"
                    ]
                    expected_day_start = (
                        previous_daily_end["day_start_balance"]
                        if previous_daily_end["utc_day"] == start_day
                        else balance
                    )
                if daily_start["day_start_balance"] != expected_day_start:
                    return None

                if (
                    start_day == end_day
                    and daily_end["day_start_balance"]
                    != daily_start["day_start_balance"]
                ):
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

        observed_equity = _reconcile_walk_forward_equity(
            windows, initial
        )
        if observed_equity is None:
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
                "average_net_win": (
                    profits / wins if wins else None
                ),
                "average_net_loss": (
                    losses / defeats if defeats else None
                ),
                "net_payoff_ratio": (
                    (profits / wins) / (losses / defeats)
                    if wins and defeats else None
                ),
                "net_expectancy_per_trade": net / total,
                "breakeven_win_rate_nonzero_percent": (
                    (losses / defeats) * 100
                    / ((profits / wins) + (losses / defeats))
                    if wins and defeats else None
                ),
                "profit_factor": profits / losses if losses else None,
                "roi": net * 100 / initial,
                "max_drawdown": observed_equity["max_observed_drawdown"],
                "max_drawdown_unit": "account_currency",
                "drawdown_basis": observed_equity["drawdown_basis"],
                "closed_trade_drawdown": drawdown,
                "mark_to_market": observed_equity,
                "historical_evidence_gate": (
                    report["historical_evidence_gate"]
                ),
                "operational_gate": "BLOCKED",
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
                drawdown = Decimal(str(
                    window["result"]["mark_to_market"][
                        "max_observed_drawdown"
                    ]
                ))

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


def assess_registered_scientific_result(archive, experiment, policy, report, *, source_authority_verifier=None):
    """Scientific delivery boundary: require a durable family and consumed holdout."""
    from Database.scientific_lifecycle import ScientificLifecycle

    if type(archive) is not ScientificLifecycle:
        raise ValueError("DURABLE_SCIENTIFIC_ARCHIVE_REQUIRED")
    return archive.assess(
        experiment, policy, report, source_authority_verifier=source_authority_verifier
    )
