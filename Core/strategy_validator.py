"""Validate strategy results against an approved, reproducible evaluation policy."""

import math
from datetime import date

from Config import settings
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
