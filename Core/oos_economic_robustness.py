"""Fail-closed accounting stress for authenticated OOS walk-forward reports."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import re
from typing import Any

from Config import settings
from Core.economic_model import EconomicModelV1
from Core.ftmo_2_step_risk import FTMOPhase, assess_ftmo_2_step_loss
from Core.scientific_validation_policy import (
    EVIDENCE_ORIGINS,
    ScientificValidationPolicy,
)
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


PROTOCOL_ID = "PHX_OOS_ACCOUNTING_COST_STRESS_V2"
SCENARIOS = {
    "BASELINE": (Decimal("1"), Decimal("1")),
    "COSTS_1_5X": (Decimal("1.5"), Decimal("1")),
    "SLIPPAGE_2X": (Decimal("1"), Decimal("2")),
    "COMBINED": (Decimal("1.5"), Decimal("2")),
}
_DECIMAL_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_STRESS_FIELDS = {
    "schema_version",
    "protocol_id",
    "status",
    "evidence_origin",
    "source_authority_verified",
    "profile_id",
    "policy_fingerprint",
    "base_walk_forward_fingerprint",
    "cost_multiplier",
    "slippage_multiplier",
    "financing_credit_treatment",
    "financing_credit_treatment_approved",
    "base_costs_reconciled",
    "stress_costs_applied",
    "execution_simulation_performed",
    "promotion_authorized",
    "scenarios",
    "stress_profit_factor",
    "risk_assessment",
    "fingerprint",
}


class EconomicRobustnessError(ValueError):
    """Raised when a source report cannot support accounting stress."""


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, bool):
        raise EconomicRobustnessError(f"{field} is not a finite Decimal")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, str) and _DECIMAL_RE.fullmatch(value):
        number = Decimal(value)
    else:
        raise EconomicRobustnessError(f"{field} is not a canonical Decimal")
    if not number.is_finite():
        raise EconomicRobustnessError(f"{field} is not finite")
    return number


def _decimal_text(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise EconomicRobustnessError("cannot serialize a non-finite Decimal")
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _normalize(value: Any) -> Any:
    if isinstance(value, Decimal):
        return _decimal_text(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise EconomicRobustnessError("naive timestamp in fingerprint input")
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise EconomicRobustnessError("fingerprint mapping keys must be strings")
        return {key: _normalize(value[key]) for key in sorted(value)}
    if isinstance(value, (tuple, list)):
        return [_normalize(item) for item in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise EconomicRobustnessError(
        f"unsupported fingerprint value type: {type(value).__name__}"
    )


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(
        _normalize(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _base_binding(walk_forward_report: dict) -> dict:
    windows = walk_forward_report.get("windows")
    if not isinstance(windows, list) or not windows:
        raise EconomicRobustnessError("walk-forward windows are missing")
    binding_windows = []
    for window in windows:
        if not isinstance(window, dict) or not isinstance(window.get("result"), dict):
            raise EconomicRobustnessError("walk-forward window result is missing")
        result = window["result"]
        economics = result.get("economic_validation")
        mark = result.get("mark_to_market")
        if not isinstance(economics, dict) or not isinstance(mark, dict):
            raise EconomicRobustnessError("economic or mark-to-market report is missing")
        ledger = economics.get("cost_ledger")
        curve = mark.get("equity_curve")
        if not isinstance(ledger, list) or not isinstance(curve, list):
            raise EconomicRobustnessError("validated ledger or equity curve is missing")
        binding_windows.append({
            "cycle": window.get("cycle"),
            "selection_cutoff": window.get("selection_cutoff"),
            "evaluation_start": window.get("evaluation_start"),
            "evaluation_end": window.get("evaluation_end"),
            "initial_capital": window.get("initial_capital"),
            "quantitative_status": result.get("quantitative_status"),
            "account_currency": economics.get("account_currency"),
            "model_version": economics.get("model_version"),
            "ledger": ledger,
            "mark_to_market": {
                "status": mark.get("status"),
                "drawdown_basis": mark.get("drawdown_basis"),
                "equity_curve": curve,
            },
        })
    return {
        "evaluation_mode": walk_forward_report.get("evaluation_mode"),
        "status": walk_forward_report.get("status"),
        "symbol": walk_forward_report.get("symbol"),
        "account_currency": walk_forward_report.get("account_currency"),
        "initial_capital": walk_forward_report.get("initial_capital"),
        "windows": binding_windows,
    }


def _close_events(result: dict, ledger: list[dict]) -> list[tuple[str, dict]]:
    mark = result.get("mark_to_market")
    curve = mark.get("equity_curve") if isinstance(mark, dict) else None
    if not isinstance(curve, list):
        raise EconomicRobustnessError("mark-to-market equity curve is missing")
    events = []
    closed_count = 0
    previous_time = None
    for row in curve:
        if not isinstance(row, dict):
            raise EconomicRobustnessError("invalid mark-to-market observation")
        try:
            at = datetime.fromisoformat(row["timestamp"])
            count = row["closed_trade_count"]
            observation = row["observation"]
        except (KeyError, TypeError, ValueError) as error:
            raise EconomicRobustnessError("invalid mark-to-market observation") from error
        if at.tzinfo is None or at.utcoffset() is None:
            raise EconomicRobustnessError("mark-to-market timestamps must be timezone-aware")
        at = at.astimezone(timezone.utc)
        if previous_time is not None and at < previous_time:
            raise EconomicRobustnessError("mark-to-market timestamps are not ordered")
        previous_time = at
        if observation != "TRADE_CLOSE":
            if type(count) is not int or count != closed_count:
                raise EconomicRobustnessError("trade count differs from close events")
            continue
        if (
            type(count) is not int
            or count != closed_count + 1
            or closed_count >= len(ledger)
        ):
            raise EconomicRobustnessError("close events do not match economic ledger")
        events.append((at.isoformat(), ledger[closed_count]))
        closed_count += 1
    if closed_count != len(ledger):
        raise EconomicRobustnessError("economic ledger has unmatched close events")
    return events


def _scenario_metrics(
    *,
    policy: ScientificValidationPolicy,
    windows: list[dict],
    scenario_id: str,
    cost_multiplier: Decimal,
    slippage_multiplier: Decimal,
    initial_capital: Decimal,
    account_currency: str,
) -> dict:
    model = EconomicModelV1()
    balance = initial_capital
    peak = initial_capital
    max_drawdown = Decimal("0")
    profits = Decimal("0")
    losses = Decimal("0")
    max_trade_loss_percent = Decimal("0")
    max_daily_loss_percent = Decimal("0")
    consecutive_losses = 0
    max_consecutive_losses = 0
    total_trades = 0
    window_metrics = []
    trade_evidence = []
    current_day = None
    day_start_balance = initial_capital
    day_min_balance = initial_capital
    daily_complete = True
    risk_breaches = []
    risk_gaps = []
    ftmo_daily_usage_percent = Decimal("0")
    ftmo_total_usage_percent = Decimal("0")
    current_ftmo_day = None
    ftmo_day_start_balance = initial_capital
    ftmo_zone = None
    ftmo_buffer_percent = policy.ftmo_risk_limit_buffer * 100
    if policy.profile.account_type == "FTMO_2_STEP":
        try:
            ftmo_zone = ZoneInfo("Europe/Prague")
        except ZoneInfoNotFoundError:
            risk_gaps.append("FTMO_CALENDAR_TIMEZONE_UNAVAILABLE")

    phoenix_max_daily = Decimal(str(settings.MAX_DAILY_LOSS_PERCENT))
    phoenix_max_streak = settings.MAX_CONSECUTIVE_LOSSES

    for window in windows:
        result = window["result"]
        economics = result["economic_validation"]
        ledger = economics["cost_ledger"]
        close_events = _close_events(result, ledger)
        window_start = balance
        window_profits = Decimal("0")
        window_losses = Decimal("0")
        window_count = 0
        for timestamp, row in close_events:
            if (
                row.get("status") != "VALIDATED"
                or type(row.get("trade_index")) is not int
                or row["trade_index"] != window_count
                or row.get("account_currency") != account_currency
            ):
                raise EconomicRobustnessError("economic ledger row is not validated")
            gross = _decimal(row.get("gross_pnl"), "gross_pnl")
            spread = _decimal(row.get("spread_cost"), "spread_cost")
            commission = _decimal(row.get("commission_cost"), "commission_cost")
            slippage = _decimal(row.get("slippage_cost"), "slippage_cost")
            financing = _decimal(row.get("financing_cost"), "financing_cost")
            base_net = _decimal(row.get("net_pnl"), "net_pnl")
            if gross - spread - commission - slippage - financing != base_net:
                raise EconomicRobustnessError("base ledger does not reconcile")
            try:
                debits, credits = model.financing_components(row)
            except ValueError as exc:
                raise EconomicRobustnessError("invalid financing components") from exc
            values = model.reprice_accounting_costs(
                gross_pnl=gross,
                spread_cost=spread,
                commission_cost=commission,
                slippage_cost=slippage,
                financing_debits=debits,
                financing_credits=credits,
                cost_multiplier=cost_multiplier,
                slippage_multiplier=slippage_multiplier,
            )
            pnl = values["net_pnl"]
            at = datetime.fromisoformat(timestamp)
            utc_day = at.date().isoformat()
            if current_day != utc_day:
                if current_day is not None:
                    loss = max(Decimal("0"), day_start_balance - day_min_balance)
                    if day_start_balance > 0:
                        max_daily_loss_percent = max(
                            max_daily_loss_percent,
                            loss * 100 / day_start_balance,
                        )
                    else:
                        daily_complete = False
                current_day = utc_day
                day_start_balance = balance
                day_min_balance = balance
            ftmo_day = (
                at.astimezone(ftmo_zone).date().isoformat()
                if ftmo_zone is not None else None
            )
            if policy.profile.account_type == "FTMO_2_STEP" and ftmo_day is not None:
                if current_ftmo_day != ftmo_day:
                    current_ftmo_day = ftmo_day
                    ftmo_day_start_balance = balance
            before_trade = balance
            balance += pnl
            if balance <= 0:
                risk_breaches.append("STRESSED_ACCOUNT_EQUITY_DEPLETED")
            peak = max(peak, balance)
            max_drawdown = max(max_drawdown, peak - balance)
            day_min_balance = min(day_min_balance, balance)
            if (
                policy.profile.account_type == "FTMO_2_STEP"
                and ftmo_day is not None
            ):
                assessment = assess_ftmo_2_step_loss(
                    initial_capital=initial_capital,
                    day_start_balance=ftmo_day_start_balance,
                    equity=balance,
                )
                if assessment is None:
                    risk_gaps.append("FTMO_LOSS_ASSESSMENT_UNAVAILABLE")
                else:
                    daily_limit = (
                        ftmo_day_start_balance - assessment.daily_floor
                    )
                    total_limit = initial_capital - assessment.total_floor
                    daily_loss = max(
                        Decimal("0"), ftmo_day_start_balance - balance
                    )
                    total_loss = max(
                        Decimal("0"), initial_capital - balance
                    )
                    if daily_limit > 0:
                        ftmo_daily_usage_percent = max(
                            ftmo_daily_usage_percent,
                            daily_loss * 100 / daily_limit,
                        )
                    if total_limit > 0:
                        ftmo_total_usage_percent = max(
                            ftmo_total_usage_percent,
                            total_loss * 100 / total_limit,
                        )
                    if assessment.daily_breached:
                        risk_breaches.append("FTMO_DAILY_LOSS_LIMIT_EXCEEDED")
                    if assessment.total_breached:
                        risk_breaches.append("FTMO_TOTAL_LOSS_LIMIT_EXCEEDED")
                    if (
                        ftmo_daily_usage_percent > ftmo_buffer_percent
                        or ftmo_total_usage_percent > ftmo_buffer_percent
                    ):
                        risk_breaches.append("FTMO_80_PERCENT_BUFFER_EXCEEDED")
            if pnl > 0:
                profits += pnl
                window_profits += pnl
                consecutive_losses = 0
            elif pnl < 0:
                losses -= pnl
                window_losses -= pnl
                consecutive_losses += 1
                max_consecutive_losses = max(
                    max_consecutive_losses, consecutive_losses
                )
                if before_trade > 0:
                    max_trade_loss_percent = max(
                        max_trade_loss_percent, -pnl * 100 / before_trade
                    )
                else:
                    daily_complete = False
            else:
                consecutive_losses = 0
            window_count += 1
            total_trades += 1
            trade_evidence.append({
                "window_cycle": window["cycle"],
                "trade_index": row["trade_index"],
                "closed_at_utc": timestamp,
                "base_economic_row_fingerprint": _fingerprint(row),
                "base_net_pnl": _decimal_text(base_net),
                "stressed_gross_pnl": _decimal_text(values["gross_pnl"]),
                "stressed_spread_cost": _decimal_text(values["spread_cost"]),
                "stressed_commission_cost": _decimal_text(values["commission_cost"]),
                "stressed_slippage_cost": _decimal_text(values["slippage_cost"]),
                "stressed_financing_debits": _decimal_text(values["financing_debits"]),
                "stressed_financing_credits": _decimal_text(values["financing_credits"]),
                "stressed_financing_cost": _decimal_text(values["financing_cost"]),
                "stressed_net_pnl": _decimal_text(pnl),
                "execution_simulation_performed": False,
            })

        if window_losses:
            window_pf = window_profits / window_losses
        else:
            window_pf = None
        window_metrics.append({
            "cycle": window["cycle"],
            "trade_count": window_count,
            "starting_capital": _decimal_text(window_start),
            "ending_capital": _decimal_text(balance),
            "net_pnl": _decimal_text(balance - window_start),
            "profit_factor": _decimal_text(window_pf) if window_pf is not None else None,
            "promotion_authorized": False,
        })

    if current_day is not None:
        loss = max(Decimal("0"), day_start_balance - day_min_balance)
        if day_start_balance > 0:
            max_daily_loss_percent = max(
                max_daily_loss_percent, loss * 100 / day_start_balance
            )
        else:
            daily_complete = False
    else:
        daily_complete = False

    profit_factor = profits / losses if losses else None
    max_drawdown_percent = (
        max_drawdown * 100 / initial_capital if initial_capital > 0 else None
    )
    if max_daily_loss_percent >= phoenix_max_daily:
        risk_breaches.append("PHOENIX_MAX_DAILY_LOSS_EXCEEDED")
    if max_consecutive_losses >= phoenix_max_streak:
        risk_breaches.append("PHOENIX_MAX_CONSECUTIVE_LOSSES_EXCEEDED")

    if policy.profile.account_type == "ORDINARY":
        if (
            max_drawdown_percent is not None
            and max_drawdown_percent > policy.ordinary_max_drawdown_percent
        ):
            risk_breaches.append("ORDINARY_MAX_DRAWDOWN_EXCEEDED")
    else:
        if ftmo_zone is not None:
            try:
                FTMOPhase[policy.profile.ftmo_phase]
            except KeyError:
                risk_gaps.append("FTMO_PHASE_NOT_SUPPORTED_BY_RISK_MODEL")
        risk_gaps.append("FTMO_FLOATING_AND_EXECUTION_RISK_NOT_SIMULATED")
    risk_gaps.append("PHOENIX_PER_TRADE_STOP_RISK_NOT_RECALCULATED")

    risk_status = "REJECTED" if risk_breaches else "INSUFFICIENT"
    risk_reasons = list(dict.fromkeys(risk_breaches))
    risk_reasons.extend(risk_gaps)
    if not risk_breaches:
        risk_reasons.append("FULL_EXECUTION_AND_INTRATRADE_RISK_NOT_SIMULATED")
    if not daily_complete:
        risk_reasons.append("CLOSED_TRADE_DAILY_RISK_INCOMPLETE")

    return {
        "scenario_id": scenario_id,
        "cost_multiplier": _decimal_text(cost_multiplier),
        "slippage_multiplier": _decimal_text(slippage_multiplier),
        "account_currency": account_currency,
        "initial_capital": _decimal_text(initial_capital),
        "final_capital": _decimal_text(balance),
        "net_pnl": _decimal_text(balance - initial_capital),
        "gross_winning_pnl": _decimal_text(profits),
        "gross_losing_pnl": _decimal_text(losses),
        "profit_factor": (
            _decimal_text(profit_factor) if profit_factor is not None else None
        ),
        "trade_count": total_trades,
        "max_closed_trade_drawdown": _decimal_text(max_drawdown),
        "max_closed_trade_drawdown_percent": (
            _decimal_text(max_drawdown_percent)
            if max_drawdown_percent is not None else None
        ),
        "max_realized_trade_loss_percent": _decimal_text(max_trade_loss_percent),
        "max_closed_trade_daily_loss_percent": _decimal_text(max_daily_loss_percent),
        "max_consecutive_losses": max_consecutive_losses,
        "window_metrics": window_metrics,
        "trade_evidence": trade_evidence,
        "risk_assessment": {
            "status": risk_status,
            "observation_scope": "CLOSED_TRADE_ACCOUNTING_ONLY",
            "phoenix_closed_trade_guards_recalculated": True,
            "phoenix_per_trade_risk_recalculated": False,
            "ordinary_drawdown_limit_recalculated": (
                policy.profile.account_type == "ORDINARY"
            ),
            "ftmo_buffer_recalculated": (
                policy.profile.account_type == "FTMO_2_STEP"
                and ftmo_zone is not None
            ),
            "ftmo_daily_limit_utilization_percent": (
                _decimal_text(ftmo_daily_usage_percent)
                if policy.profile.account_type == "FTMO_2_STEP" else None
            ),
            "ftmo_total_limit_utilization_percent": (
                _decimal_text(ftmo_total_usage_percent)
                if policy.profile.account_type == "FTMO_2_STEP" else None
            ),
            "ftmo_buffer_percent": (
                _decimal_text(ftmo_buffer_percent)
                if policy.profile.account_type == "FTMO_2_STEP" else None
            ),
            "execution_simulation_performed": False,
            "reasons": list(dict.fromkeys(risk_reasons)),
            "promotion_authorized": False,
        },
        "promotion_authorized": False,
    }


def calculate_oos_economic_robustness(
    policy: ScientificValidationPolicy,
    walk_forward_report: dict,
    *,
    evidence_origin: str,
    source_authority_verified: bool,
) -> dict:
    """Recalculate validated trade accounting under four non-execution scenarios."""
    from Core.strategy_evaluation_protocol import assess_walk_forward_robustness
    from Core.strategy_validator import StrategyValidator

    if not isinstance(policy, ScientificValidationPolicy):
        raise EconomicRobustnessError("policy must be a ScientificValidationPolicy")
    if not isinstance(walk_forward_report, dict):
        raise EconomicRobustnessError("walk-forward report must be a mapping")
    if not isinstance(evidence_origin, str) or evidence_origin not in EVIDENCE_ORIGINS:
        raise EconomicRobustnessError("unsupported evidence origin")
    if type(source_authority_verified) is not bool:
        raise EconomicRobustnessError("source authority status must be explicit")
    if walk_forward_report.get("symbol") != policy.profile.symbol:
        raise EconomicRobustnessError("walk-forward symbol differs from policy profile")
    if walk_forward_report.get("account_currency") != policy.profile.account_currency:
        raise EconomicRobustnessError("walk-forward account currency differs from profile")
    robustness = assess_walk_forward_robustness(walk_forward_report)
    if not isinstance(robustness, dict):
        raise EconomicRobustnessError("walk-forward report failed integrity assessment")
    windows = walk_forward_report.get("windows")
    if not isinstance(windows, list) or len(windows) != robustness["total_windows"]:
        raise EconomicRobustnessError("walk-forward window count mismatch")
    for index, window in enumerate(windows, start=1):
        if (
            not isinstance(window, dict)
            or type(window.get("cycle")) is not int
            or window.get("cycle") != index
            or window.get("integrity_valid") is not True
            or not isinstance(window.get("result"), dict)
        ):
            raise EconomicRobustnessError("walk-forward window is not integrity-validated")
        integrity = StrategyValidator(approved_policy=None).verify_quantitative_integrity(
            window["result"]
        )
        if integrity.get("valid") is not True:
            raise EconomicRobustnessError("backtest economic ledger failed reconciliation")
        economics = window["result"].get("economic_validation")
        if (
            not isinstance(economics, dict)
            or economics.get("status") != "VALIDATED"
            or economics.get("account_currency") != policy.profile.account_currency
        ):
            raise EconomicRobustnessError("base economic result is not validated")

    initial_capital = _decimal(
        walk_forward_report.get("initial_capital"), "initial_capital"
    )
    if initial_capital <= 0:
        raise EconomicRobustnessError("initial capital must be positive")
    base_fingerprint = _fingerprint(_base_binding(walk_forward_report))
    scenarios = {}
    for scenario_id, (cost_multiplier, slippage_multiplier) in SCENARIOS.items():
        scenarios[scenario_id] = _scenario_metrics(
            policy=policy,
            windows=windows,
            scenario_id=scenario_id,
            cost_multiplier=cost_multiplier,
            slippage_multiplier=slippage_multiplier,
            initial_capital=initial_capital,
            account_currency=policy.profile.account_currency,
        )

    combined_pf = scenarios["COMBINED"]["profit_factor"]
    status = (
        "ACCOUNTING_STRESS_RECALCULATED"
        if all(
            scenario["trade_count"] > 0
            for scenario in scenarios.values()
        )
        else "INSUFFICIENT"
    )
    result = {
        "schema_version": 2,
        "protocol_id": PROTOCOL_ID,
        "status": status,
        "evidence_origin": evidence_origin,
        "source_authority_verified": source_authority_verified,
        "profile_id": policy.profile_id,
        "policy_fingerprint": policy.fingerprint,
        "base_walk_forward_fingerprint": base_fingerprint,
        "cost_multiplier": _decimal_text(policy.cost_stress_multiplier),
        "slippage_multiplier": _decimal_text(policy.slippage_stress_multiplier),
        "financing_credit_treatment": "ZERO_CREDITS_UNDER_COST_STRESS",
        "financing_credit_treatment_approved": True,
        "base_costs_reconciled": True,
        "stress_costs_applied": status == "ACCOUNTING_STRESS_RECALCULATED",
        "execution_simulation_performed": False,
        "promotion_authorized": False,
        "scenarios": scenarios,
        "stress_profit_factor": combined_pf,
        "risk_assessment": scenarios["COMBINED"]["risk_assessment"],
    }
    result["fingerprint"] = _fingerprint(result)
    return result


def verify_oos_economic_robustness(
    policy: ScientificValidationPolicy,
    walk_forward_report: dict,
    evidence: Any,
    *,
    source_authority_verified: bool,
) -> str | None:
    if not isinstance(evidence, dict) or set(evidence) != _STRESS_FIELDS:
        return "COST_STRESS_EVIDENCE_SCHEMA_INVALID"
    if evidence.get("protocol_id") != PROTOCOL_ID or type(evidence.get("schema_version")) is not int or evidence["schema_version"] != 2:
        return "COST_STRESS_PROTOCOL_MISMATCH"
    if evidence.get("policy_fingerprint") != policy.fingerprint:
        return "COST_STRESS_POLICY_FINGERPRINT_MISMATCH"
    if evidence.get("profile_id") != policy.profile_id:
        return "COST_STRESS_PROFILE_MISMATCH"
    if evidence.get("source_authority_verified") is not source_authority_verified:
        return "COST_STRESS_SOURCE_AUTHORITY_MISMATCH"
    supplied_fingerprint = evidence.get("fingerprint")
    if (
        not isinstance(supplied_fingerprint, str)
        or not re.fullmatch(r"[0-9a-f]{64}", supplied_fingerprint)
        or not hmac.compare_digest(
            supplied_fingerprint,
            _fingerprint({key: value for key, value in evidence.items() if key != "fingerprint"}),
        )
    ):
        return "COST_STRESS_FINGERPRINT_MISMATCH"
    try:
        expected = calculate_oos_economic_robustness(
            policy,
            walk_forward_report,
            evidence_origin=evidence["evidence_origin"],
            source_authority_verified=source_authority_verified,
        )
    except EconomicRobustnessError:
        return "COST_STRESS_BASE_REPORT_INVALID"
    if expected != evidence:
        return "COST_STRESS_RECALCULATION_MISMATCH"
    if (
        evidence.get("protocol_id") != PROTOCOL_ID
        or evidence.get("status") != "ACCOUNTING_STRESS_RECALCULATED"
        or evidence.get("base_costs_reconciled") is not True
        or evidence.get("stress_costs_applied") is not True
        or evidence.get("execution_simulation_performed") is not False
        or evidence.get("promotion_authorized") is not False
    ):
        return "COST_STRESS_PROTOCOL_MISMATCH"
    return None
