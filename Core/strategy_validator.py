"""Validate strategy results against an approved, reproducible evaluation policy."""

import math
from datetime import date, datetime

from Config import settings
from Core.economic_model import EconomicModelV1
from Logs.logger import Logger


class StrategyValidator:
    REQUIRED_CHECKS = (
        ("min_net_profit", "net_profit", ">="),
        ("min_win_rate", "win_rate", ">="),
        ("min_profit_factor", "profit_factor", ">="),
        ("max_drawdown", "max_drawdown", "<="),
        ("min_trades", "total_trades", ">="),
    )
    REQUIRED_CONTEXT = (
        "evaluation_mode",
        "selection_cutoff",
        "evaluation_start",
        "evaluation_end",
        "costs_included",
        "cost_model",
        "slippage_included",
        "slippage_model",
        "baseline",
        "max_drawdown_unit",
    )

    def __init__(self, approved_policy=None):
        self.approved_policy = (
            settings.STRATEGY_VALIDATION_POLICY
            if approved_policy is None
            else approved_policy
        )
        Logger.success("Strategy Validator V3 inizializzato.")

    @staticmethod
    def _as_finite_number(value):
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
        if not math.isfinite(number):
            raise ValueError
        return number

    def _validate_approved_policy(self, result, criteria, reasons):
        policy = self.approved_policy
        if not isinstance(policy, dict):
            reasons.append("Politica OOS economica non approvata; promozione bloccata.")
            return

        approved_criteria = policy.get("criteria")
        approved_context = policy.get("context")
        if not isinstance(approved_criteria, dict) or not isinstance(approved_context, dict):
            reasons.append("Politica di validazione incompleta.")
            return

        for key, _, _ in self.REQUIRED_CHECKS:
            if key not in approved_criteria:
                reasons.append(f"Soglia non approvata nella policy: {key}.")
                continue
            if key not in criteria:
                continue
            try:
                requested = self._as_finite_number(criteria[key])
                approved = self._as_finite_number(approved_criteria[key])
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isclose(requested, approved, rel_tol=0.0, abs_tol=1e-12):
                reasons.append(f"Soglia {key} diversa dalla policy approvata.")

        for key in self.REQUIRED_CONTEXT:
            if key not in approved_context:
                reasons.append(f"Contesto non approvato nella policy: {key}.")

        context = result.get("validation_context")
        if not isinstance(context, dict):
            reasons.append("Contesto di validazione OOS mancante nel risultato.")
            return

        for key in self.REQUIRED_CONTEXT:
            if key in approved_context and context.get(key) != approved_context[key]:
                reasons.append(f"Contesto OOS non corrispondente alla policy: {key}.")

        mode = approved_context.get("evaluation_mode")
        if mode not in {"OUT_OF_SAMPLE", "WALK_FORWARD"}:
            reasons.append("evaluation_mode deve essere OUT_OF_SAMPLE o WALK_FORWARD.")

        try:
            cutoff = date.fromisoformat(approved_context["selection_cutoff"])
            start = date.fromisoformat(approved_context["evaluation_start"])
            end = date.fromisoformat(approved_context["evaluation_end"])
            if not cutoff < start <= end:
                reasons.append("Date di selezione e valutazione non sono ordinate.")
        except (KeyError, TypeError, ValueError):
            reasons.append("Date ISO non valide nel protocollo approvato.")

        if approved_context.get("costs_included") is not True:
            reasons.append("Il protocollo deve includere costi di transazione.")
        if approved_context.get("slippage_included") is not True:
            reasons.append("Il protocollo deve includere lo slippage.")
        if approved_context.get("max_drawdown_unit") != "account_currency":
            reasons.append("max_drawdown_unit deve essere account_currency.")
        if result.get("max_drawdown_unit") != approved_context.get("max_drawdown_unit"):
            reasons.append("Unità max_drawdown del risultato assente o diversa dalla policy.")

        # Context declarations alone do not prove that the backtest applied
        # those costs. Require a per-trade ledger and reconcile its net PnL to
        # the metric being evaluated. The current BacktestEngine deliberately
        # reports NOT_VALIDATED until it can produce this evidence.
        economics = result.get("economic_validation")
        if not isinstance(economics, dict):
            reasons.append("Prova di applicazione economica assente dal risultato.")
        else:
            if economics.get("status") != "VALIDATED":
                reasons.append("Risultato economico non validato dopo i costi.")
            if economics.get("pnl_basis") != "net_after_costs_and_slippage":
                reasons.append("Base PnL non netta di costi e slippage.")
            if economics.get("costs_applied") is not True:
                reasons.append("Il risultato non prova l'applicazione dei costi.")
            if economics.get("slippage_applied") is not True:
                reasons.append("Il risultato non prova l'applicazione dello slippage.")

            ledger = economics.get("cost_ledger")
            if not isinstance(ledger, list) or not ledger:
                reasons.append("Registro costi per trade assente o vuoto.")
            else:
                try:
                    if len(ledger) != int(result["total_trades"]):
                        raise ValueError
                    total_net = 0.0
                    total_gross = 0.0
                    cost_fields = (
                        "spread_cost", "commission_cost", "slippage_cost",
                        "financing_cost",
                    )
                    for row in ledger:
                        if not isinstance(row, dict):
                            raise ValueError
                        if row.get("status") != "VALIDATED":
                            raise ValueError
                        gross = self._as_finite_number(row["gross_pnl"])
                        net = self._as_finite_number(row["net_pnl"])
                        costs = {
                            key: self._as_finite_number(row[key])
                            for key in cost_fields
                        }
                        if any(
                            costs[key] < 0
                            for key in (
                                "spread_cost", "commission_cost", "slippage_cost"
                            )
                        ):
                            raise ValueError
                        provenance = row.get("provenance")
                        if not isinstance(provenance, dict):
                            raise ValueError
                        EconomicModelV1.financing_components(row)
                        financing_evidence = [
                            evidence
                            for key, evidence in provenance.items()
                            if isinstance(key, str)
                            and key.startswith("financing_")
                            and key[len("financing_"):].isdigit()
                        ]
                        required_evidence = [
                            provenance.get(key)
                            for key in (
                                "spread_entry", "spread_exit",
                                "commission_0", "commission_1",
                                "slippage_entry", "slippage_exit",
                            )
                        ]
                        if not financing_evidence:
                            raise ValueError
                        required_evidence.extend(financing_evidence)
                        if any(
                            not isinstance(evidence, dict)
                            or evidence.get("verified") is not True
                            or not isinstance(evidence.get("source"), str)
                            or not evidence["source"].strip()
                            or not isinstance(evidence.get("reference"), str)
                            or not evidence["reference"].strip()
                            for evidence in required_evidence
                        ):
                            raise ValueError
                        if not math.isclose(
                            net, gross - sum(costs.values()),
                            rel_tol=1e-9, abs_tol=1e-8
                        ):
                            raise ValueError
                        total_gross += gross
                        total_net += net
                    reported_net = self._as_finite_number(result["net_profit"])
                    gross_profit = self._as_finite_number(result["gross_profit"])
                    gross_loss = self._as_finite_number(result["gross_loss"])
                    if gross_profit < 0 or gross_loss < 0 or not math.isclose(
                        total_gross,
                        gross_profit - gross_loss,
                        rel_tol=1e-9,
                        abs_tol=1e-8,
                    ):
                        raise ValueError
                    if not math.isclose(
                        total_net, reported_net, rel_tol=1e-9, abs_tol=1e-8
                    ):
                        raise ValueError
                except (KeyError, TypeError, ValueError, OverflowError):
                    reasons.append("Registro costi non valido o non riconciliato con net_profit.")

            for key in ("cost_model", "slippage_model"):
                if economics.get(key) != approved_context.get(key):
                    reasons.append(f"Modello economico applicato diverso dalla policy: {key}.")

        for key in ("cost_model", "slippage_model", "baseline"):
            if not isinstance(approved_context.get(key), str) or not approved_context[key].strip():
                reasons.append(f"{key} deve essere specificato nella policy.")


    @staticmethod
    def reconcile_quantitative_metrics(result):
        """Recompute closed-trade monetary metrics independently."""
        from decimal import Decimal, localcontext, Inexact

        def number(value):
            if isinstance(value, bool):
                raise ValueError
            value = Decimal(str(value))
            if not value.is_finite():
                raise ValueError
            return value

        try:
            if result.get("quantitative_status") != "COMPLETED":
                return None

            economics = result["economic_validation"]
            metrics = result["net_metrics"]

            if (
                economics["status"] != "VALIDATED"
                or economics["net_pnl_verified"] is not True
                or economics["costs_applied"] is not True
                or economics["slippage_applied"] is not True
                or economics["pnl_basis"] != "net_after_costs_and_slippage"
            ):
                return None

            currency = economics["account_currency"]

            if (
                not isinstance(currency, str)
                or len(currency) != 3
                or not currency.isascii()
                or not currency.isalpha()
                or currency != currency.upper()
                or metrics["account_currency"] != currency
            ):
                return None

            ledger = economics["cost_ledger"]

            if not isinstance(ledger, list) or not ledger:
                return None

            total = len(ledger)

            if (
                type(result["total_trades"]) is not int
                or result["total_trades"] != total
            ):
                return None

            initial = number(metrics["initial_capital"])

            if initial <= 0:
                return None

            balance = initial
            peak = initial
            drawdown = Decimal("0")
            profits = Decimal("0")
            losses = Decimal("0")
            wins = defeats = breakeven = 0

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True

                for index, row in enumerate(ledger):
                    if (
                        row["status"] != "VALIDATED"
                        or row["account_currency"] != currency
                        or type(row["trade_index"]) is not int
                        or row["trade_index"] != index
                    ):
                        return None

                    gross = number(row["gross_pnl"])
                    net = number(row["net_pnl"])

                    spread = number(row["spread_cost"])
                    commission = number(row["commission_cost"])
                    slippage = number(row["slippage_cost"])
                    EconomicModelV1.financing_components(row)
                    financing = number(row["financing_cost"])

                    if min(spread, commission, slippage) < 0:
                        return None

                    if net != gross-spread-commission-slippage-financing:
                        return None

                    if net > 0:
                        wins += 1
                        profits += net
                    elif net < 0:
                        defeats += 1
                        losses -= net
                    else:
                        breakeven += 1

                    balance += net

                    if balance <= 0:
                        return None

                    peak = max(peak, balance)
                    drawdown = max(drawdown, peak-balance)

                net_profit = profits-losses

                if (
                    net_profit != number(economics["net_pnl"])
                    or balance != number(result["monetary_balance"])
                ):
                    return None

            with localcontext() as ctx:
                ctx.prec = 28
                ctx.traps[Inexact] = False

                return {
                    "account_currency": currency,
                    "initial_capital": initial,
                    "capital": balance,
                    "net_profit": net_profit,
                    "winning_trade_pnl": profits,
                    "losing_trade_pnl": losses,
                    "wins": wins,
                    "losses": defeats,
                    "breakeven": breakeven,
                    "total_trades": total,
                    "win_rate": Decimal(wins)*100/total,
                    "profit_factor": profits/losses if losses else None,
                    "roi": net_profit*100/initial,
                    "max_drawdown": drawdown,
                    "max_drawdown_unit": "account_currency",
                    "drawdown_basis": "closed_trade_balance",
                    "promotion_authorized": False,
                }

        except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
            return None


    def verify_quantitative_integrity(self, result):
        """Verify reported metrics without authorizing promotion."""
        from decimal import Decimal

        def rejected(reason):
            return {
                "valid": False,
                "reason": reason,
                "metrics": None,
                "promotion_authorized": False,
            }

        try:
            calculated = self.reconcile_quantitative_metrics(result)

            if calculated is None:
                return rejected("ECONOMIC_RECONCILIATION_FAILED")

            if self.reconcile_mark_to_market(result) is None:
                return rejected("MARK_TO_MARKET_RECONCILIATION_FAILED")

            reported = result["net_metrics"]

            if not isinstance(reported, dict):
                return rejected("METRICS_UNAVAILABLE")

            if set(reported) != set(calculated):
                return rejected("METRIC_SCHEMA_MISMATCH")

            for key, expected in calculated.items():
                actual = reported[key]

                if isinstance(expected, Decimal):
                    if isinstance(actual, bool):
                        return rejected("METRIC_MISMATCH:" + key)

                    actual = Decimal(str(actual))

                    if not actual.is_finite() or actual != expected:
                        return rejected("METRIC_MISMATCH:" + key)

                elif type(actual) is not type(expected) or actual != expected:
                    return rejected("METRIC_MISMATCH:" + key)

            if (
                result.get("execution_authorized") is not False
                or result.get("promotion_authorized") is not False
            ):
                return rejected("UNEXPECTED_AUTHORIZATION")

            return {
                "valid": True,
                "reason": "QUANTITATIVE_INTEGRITY_PASSED",
                "metrics": calculated,
                "promotion_authorized": False,
            }

        except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
            return rejected("INVALID_QUANTITATIVE_RESULT")

    @staticmethod
    def reconcile_mark_to_market(result):
        """Recompute observed equity peaks and drawdown without intrabar guesses."""
        from decimal import Decimal

        try:
            report = result["mark_to_market"]
            metrics = result["net_metrics"]
            economics = result["economic_validation"]
            curve = report["equity_curve"]

            if (
                not isinstance(report, dict)
                or set(report) != {
                    "status",
                    "reason",
                    "account_currency",
                    "equity_curve",
                    "peak_equity",
                    "max_observed_drawdown",
                    "drawdown_basis",
                    "open_position_observations",
                    "intratrade_drawdown",
                    "execution_authorized",
                    "promotion_authorized",
                }
                or report["status"] != "VALIDATED"
                or report["reason"] is not None
                or report["execution_authorized"] is not False
                or report["promotion_authorized"] is not False
                or report["drawdown_basis"]
                != "observed_bar_close_and_utc_day_open"
                or report["account_currency"]
                != economics["account_currency"]
                or not isinstance(curve, list)
                or not curve
            ):
                return None

            def decimal_value(value):
                if not isinstance(value, Decimal) or not value.is_finite():
                    raise ValueError
                return value

            initial = decimal_value(metrics["initial_capital"])
            if initial <= 0:
                return None

            required_row = {
                "sequence",
                "timestamp",
                "observation",
                "closed_trade_count",
                "realized_balance",
                "unrealized_net_pnl",
                "equity",
            }
            valid_observations = {
                "BACKTEST_START",
                "WINDOW_START",
                "UTC_DAY_OPEN",
                "POSITION_OPEN",
                "BAR_CLOSE",
                "TRADE_CLOSE",
            }
            previous_time = None
            peak = initial
            drawdown = Decimal("0")
            realized_balance = initial
            closed_trade_count = 0
            cost_ledger = economics["cost_ledger"]
            if not isinstance(cost_ledger, list):
                return None

            for index, row in enumerate(curve):
                if (
                    not isinstance(row, dict)
                    or set(row) != required_row
                    or type(row["sequence"]) is not int
                    or row["sequence"] != index
                    or type(row["timestamp"]) is not str
                    or row["observation"] not in valid_observations
                    or type(row["closed_trade_count"]) is not int
                ):
                    return None

                observed_at = datetime.fromisoformat(row["timestamp"])
                if (
                    observed_at.tzinfo is None
                    or observed_at.utcoffset() is None
                    or (
                        previous_time is not None
                        and observed_at < previous_time
                    )
                ):
                    return None
                previous_time = observed_at

                realized = decimal_value(row["realized_balance"])
                unrealized = decimal_value(row["unrealized_net_pnl"])
                equity = decimal_value(row["equity"])

                if row["observation"] == "TRADE_CLOSE":
                    if (
                        row["closed_trade_count"]
                        != closed_trade_count + 1
                        or closed_trade_count >= len(cost_ledger)
                    ):
                        return None
                    trade_row = cost_ledger[closed_trade_count]
                    if (
                        trade_row["trade_index"] != closed_trade_count
                        or trade_row["status"] != "VALIDATED"
                    ):
                        return None
                    realized_balance += Decimal(str(trade_row["net_pnl"]))
                    closed_trade_count += 1
                elif row["closed_trade_count"] != closed_trade_count:
                    return None

                if (
                    realized <= 0
                    or equity <= 0
                    or equity != realized + unrealized
                    or realized != realized_balance
                ):
                    return None

                if index == 0 and (
                    row["observation"] != "BACKTEST_START"
                    or realized != initial
                    or unrealized != 0
                    or equity != initial
                ):
                    return None

                peak = max(peak, equity)
                drawdown = max(drawdown, peak - equity)

            if (
                decimal_value(report["peak_equity"]) != peak
                or decimal_value(report["max_observed_drawdown"])
                != drawdown
                or curve[-1]["equity"] != result["monetary_balance"]
                or closed_trade_count != len(cost_ledger)
                or realized_balance != result["monetary_balance"]
            ):
                return None

            open_observations = report["open_position_observations"]
            intratrade = report["intratrade_drawdown"]
            if (
                type(open_observations) is not int
                or open_observations < 0
                or not isinstance(intratrade, dict)
                or set(intratrade)
                != {"status", "max_drawdown", "reason"}
            ):
                return None

            position_opened = any(
                row["observation"] == "POSITION_OPEN"
                for row in curve
            )
            if open_observations:
                if (
                    not position_opened
                    or intratrade["status"] != "NOT_VALIDATED"
                    or intratrade["max_drawdown"] is not None
                    or intratrade["reason"]
                    != "OHLC_INTRABAR_SEQUENCE_UNAVAILABLE"
                ):
                    return None
            elif (
                position_opened
                or intratrade["status"] != "NOT_APPLICABLE"
                or intratrade["max_drawdown"] is not None
                or intratrade["reason"] is not None
            ):
                return None

            return {
                "account_currency": report["account_currency"],
                "peak_equity": peak,
                "max_observed_drawdown": drawdown,
                "observations": len(curve),
                "intratrade_drawdown_status": intratrade["status"],
            }
        except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
            return None

    def validate(self, result, criteria):
        if not isinstance(result, dict):
            return {
                "valid": False,
                "decision": "INVALID",
                "reasons": ["Risultato backtest non valido."]
            }
        if not isinstance(criteria, dict):
            return {
                "valid": False,
                "decision": "INVALID",
                "reasons": ["Criteri di validazione mancanti o non validi."]
            }

        quantitative_fields = {
            "quantitative_status",
            "quantitative_reason",
            "monetary_balance",
            "daily_boundary",
        }

        if quantitative_fields.intersection(result):
            integrity = self.verify_quantitative_integrity(result)

            reasons = []

            if not integrity["valid"]:
                reasons.append(integrity["reason"])

            reasons.append(
                "QUANTITATIVE_PROMOTION_NOT_AUTHORIZED"
            )

            return {
                "valid": False,
                "decision": "INVALID",
                "reasons": reasons,
                "integrity_valid": integrity["valid"],
                "net_metrics": integrity["metrics"],
                "promotion_authorized": False,
                "policy_id": (
                    self.approved_policy.get("policy_id")
                    if isinstance(self.approved_policy, dict)
                    else None
                ),
            }

        reasons = []
        self._validate_approved_policy(result, criteria, reasons)

        for criterion, metric, operator in self.REQUIRED_CHECKS:
            if criterion not in criteria:
                reasons.append(f"Criterio obbligatorio mancante: {criterion}.")
                continue
            try:
                expected = self._as_finite_number(criteria[criterion])
                actual = self._as_finite_number(result[metric])
            except (KeyError, TypeError, ValueError, OverflowError):
                reasons.append(f"Valore mancante o non valido per {metric}.")
                continue

            if criterion == "min_win_rate" and not (0 <= expected <= 100 and 0 <= actual <= 100):
                reasons.append("win_rate deve essere espresso in percentuale tra 0 e 100.")
                continue
            if criterion == "min_profit_factor" and (expected < 0 or actual < 0):
                reasons.append("profit_factor non può essere negativo.")
                continue
            if criterion == "max_drawdown" and (expected < 0 or actual < 0):
                reasons.append("max_drawdown non può essere negativo.")
                continue
            if criterion == "min_trades" and (
                expected < 1 or actual < 0 or not expected.is_integer()
                or not actual.is_integer()
            ):
                reasons.append("min_trades e total_trades devono essere interi validi.")
                continue

            if operator == ">=" and actual < expected:
                reasons.append(f"{metric} insufficiente: {actual} < {expected}")
            elif operator == "<=" and actual > expected:
                reasons.append(f"{metric} troppo alto: {actual} > {expected}")

        valid = not reasons
        return {
            "valid": valid,
            "decision": "VALID" if valid else "INVALID",
            "reasons": reasons,
            "policy_id": self.approved_policy.get("policy_id") if isinstance(self.approved_policy, dict) else None,
        }
