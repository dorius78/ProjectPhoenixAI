"""Versioned, fail-closed contract for scientific OOS policy profiles."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Callable

from Config import settings


SCHEMA_VERSION = 1
POLICY_ID = "PHX-OOS-SCI-001"
POLICY_VERSION = "0.4.0"
SUPPORTED_TIMEFRAMES = frozenset({"H1", "H4", "D1"})
ACCOUNT_TYPES = frozenset({"ORDINARY", "FTMO_2_STEP"})
FTMO_PHASES = frozenset({"CHALLENGE", "VERIFICATION", "ACCOUNT"})
EVIDENCE_ORIGINS = frozenset({"SYNTHETIC", "AUTHENTICATED_HISTORICAL"})
EVALUATION_STAGES = frozenset({"RESEARCH", "CANDIDATE_VALIDATION", "PREFERRED"})

APPROVED_DECISIONS = (
    "versioned_policy_per_profile",
    "minimum_200_trades",
    "minimum_5_windows",
    "minimum_30_trades_per_window",
    "profit_factor_tiers_1_10_1_25_1_50",
    "block_bootstrap_confidence_95_percent",
    "holm_familywise_alpha_5_percent",
    "cost_stress_1_5x",
    "financing_debits_stress_1_5x",
    "financing_credits_zero_under_cost_stress",
    "financing_preserved_without_cost_stress",
    "slippage_stress_2x",
    "timeframes_h1_h4_d1",
    "ordinary_max_drawdown_8_percent",
    "ftmo_risk_limit_buffer_80_percent",
    "chronological_independent_one_shot_holdout",
    "primary_baseline_cash_no_trade",
    "optional_preregistered_secondary_benchmark",
    "daily_net_return_endpoint",
    "holdout_final_20_percent_minimum_12_months",
    "minimum_80_percent_profitable_windows",
    "positive_net_excluding_best_window",
    "stress_minimum_profit_factor_1_00",
    "stress_nonnegative_net_result",
    "win_rate_evaluated_with_payoff_and_costs",
    "bootstrap_parameters_frozen_before_validation",
    "causal_market_regime_definitions",
    "independent_historical_source_authentication",
)

_DECIMAL_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_REPORT_DECIMAL_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_PROFILE_FIELDS = {
    "account_type",
    "ftmo_phase",
    "broker_id",
    "symbol",
    "timeframe",
    "account_currency",
}
_POLICY_FIELDS = {
    "schema_version",
    "policy_id",
    "policy_version",
    "profile",
    "approved_decisions",
    "parameters",
    "unresolved",
    "approval",
    "approval_status",
    "synthetic_evidence_promotable",
}
_PARAMETER_FIELDS = {
    "minimum_total_trades",
    "minimum_windows",
    "minimum_trades_per_window",
    "profit_factor_research",
    "profit_factor_candidate_validation",
    "profit_factor_preferred",
    "bootstrap_method",
    "bootstrap_confidence",
    "holm_alpha",
    "cost_stress_multiplier",
    "slippage_stress_multiplier",
    "ordinary_max_drawdown_percent",
    "ftmo_risk_limit_buffer",
    "holdout_mode",
    "bootstrap_block_length",
    "baseline_id",
    "holdout_start",
    "holdout_end",
    "regime_definition_id",
    "stress_min_profit_factor",
    "window_acceptance_rule",
    "source_authority_id",
}
_UNRESOLVED_FIELDS = {
    "bootstrap_configuration_freeze",
    "historical_coverage_and_holdout_split",
    "daily_net_return_evidence_binding",
    "scientific_acceptance_enforcement",
    "final_independent_attestation",
    "bootstrap_block_length",
    "baseline_id",
    "holdout_dates",
    "regime_definition_id",
    "stress_min_profit_factor",
    "window_acceptance_rule",
    "source_authority_id",
}
_APPROVAL_FIELDS = {"approved_by", "approved_at"}


class PolicyContractError(ValueError):
    """Raised when policy data does not satisfy its versioned schema."""


def _decimal(value, name):
    if not isinstance(value, str) or not _DECIMAL_RE.fullmatch(value):
        raise PolicyContractError(f"{name} must be a canonical decimal string")
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise PolicyContractError(f"{name} is not a valid decimal") from error
    if not number.is_finite():
        raise PolicyContractError(f"{name} must be finite")
    return number


def _decimal_text(value):
    if not isinstance(value, Decimal) or not value.is_finite():
        raise PolicyContractError("Policy decimal values must be finite Decimal values")
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _required_string(value, name):
    if not isinstance(value, str) or not value.strip():
        raise PolicyContractError(f"{name} must be a non-empty string")
    return value.strip()


def _iso_date(value, name):
    if not isinstance(value, str):
        raise PolicyContractError(f"{name} must be an ISO date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise PolicyContractError(f"{name} must be an ISO date") from error
    if parsed.isoformat() != value:
        raise PolicyContractError(f"{name} must use canonical ISO date format")
    return parsed


@dataclass(frozen=True, slots=True)
class PolicyProfile:
    account_type: str
    ftmo_phase: str | None
    broker_id: str
    symbol: str
    timeframe: str
    account_currency: str

    def __post_init__(self):
        if not isinstance(self.account_type, str) or self.account_type not in ACCOUNT_TYPES:
            raise PolicyContractError("Unsupported account_type")
        if self.account_type == "ORDINARY":
            if self.ftmo_phase is not None:
                raise PolicyContractError("Ordinary profiles cannot set an FTMO phase")
        elif not isinstance(self.ftmo_phase, str) or self.ftmo_phase not in FTMO_PHASES:
            raise PolicyContractError("FTMO profiles require a supported phase")
        if (
            not isinstance(self.broker_id, str)
            or not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,63}", self.broker_id)
        ):
            raise PolicyContractError("broker_id must be a canonical uppercase identifier")
        if not isinstance(self.symbol, str) or self.symbol not in settings.SUPPORTED_MT5_SYMBOLS:
            raise PolicyContractError("Unsupported market symbol")
        if not isinstance(self.timeframe, str) or self.timeframe not in SUPPORTED_TIMEFRAMES:
            raise PolicyContractError("Unsupported timeframe; use H1, H4 or D1")
        if (
            not isinstance(self.account_currency, str)
            or not re.fullmatch(r"[A-Z]{3}", self.account_currency)
        ):
            raise PolicyContractError("account_currency must be a three-letter uppercase code")

    @property
    def profile_id(self):
        phase = self.ftmo_phase or "NONE"
        return (
            f"{self.account_type}:{phase}:{self.broker_id}:{self.symbol}:"
            f"{self.timeframe}:{self.account_currency}"
        )

    def to_dict(self):
        return {
            "account_type": self.account_type,
            "ftmo_phase": self.ftmo_phase,
            "broker_id": self.broker_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "account_currency": self.account_currency,
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) != _PROFILE_FIELDS:
            raise PolicyContractError("Profile fields do not match schema")
        if any(not isinstance(data[key], str) for key in ("account_type", "broker_id", "symbol", "timeframe", "account_currency")):
            raise PolicyContractError("Profile string fields have invalid types")
        phase = data["ftmo_phase"]
        if phase is not None and not isinstance(phase, str):
            raise PolicyContractError("ftmo_phase must be a string or null")
        return cls(
            account_type=data["account_type"],
            ftmo_phase=phase,
            broker_id=data["broker_id"],
            symbol=data["symbol"],
            timeframe=data["timeframe"],
            account_currency=data["account_currency"],
        )


@dataclass(frozen=True, slots=True)
class ScientificValidationPolicy:
    profile: PolicyProfile
    minimum_total_trades: int = 200
    minimum_windows: int = 5
    minimum_trades_per_window: int = 30
    profit_factor_research: Decimal = Decimal("1.10")
    profit_factor_candidate_validation: Decimal = Decimal("1.25")
    profit_factor_preferred: Decimal = Decimal("1.50")
    bootstrap_method: str = "BLOCK_BOOTSTRAP"
    bootstrap_confidence: Decimal = Decimal("0.95")
    holm_alpha: Decimal = Decimal("0.05")
    cost_stress_multiplier: Decimal = Decimal("1.5")
    slippage_stress_multiplier: Decimal = Decimal("2.0")
    ordinary_max_drawdown_percent: Decimal = Decimal("8")
    ftmo_risk_limit_buffer: Decimal = Decimal("0.80")
    holdout_mode: str = "CHRONOLOGICAL_INDEPENDENT_ONE_SHOT"
    bootstrap_block_length: int | None = None
    baseline_id: str = "CASH_NO_TRADE"
    holdout_start: str | None = None
    holdout_end: str | None = None
    regime_definition_id: str | None = None
    stress_min_profit_factor: Decimal = Decimal("1.00")
    window_acceptance_rule: str = "MIN_80_PERCENT_POSITIVE_AND_LEAVE_BEST_OUT_POSITIVE"
    source_authority_id: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    schema_version: int = SCHEMA_VERSION
    policy_id: str = POLICY_ID
    policy_version: str = POLICY_VERSION

    def __post_init__(self):
        if not isinstance(self.profile, PolicyProfile):
            raise PolicyContractError("profile must be a PolicyProfile")
        if type(self.schema_version) is not int or self.schema_version != SCHEMA_VERSION:
            raise PolicyContractError("Unsupported schema_version")
        if self.policy_id != POLICY_ID or self.policy_version != POLICY_VERSION:
            raise PolicyContractError("Policy identity/version mismatch")
        for key, expected in (
            ("minimum_total_trades", 200),
            ("minimum_windows", 5),
            ("minimum_trades_per_window", 30),
        ):
            value = getattr(self, key)
            if type(value) is not int or value != expected:
                raise PolicyContractError(f"{key} must equal the explicitly approved value {expected}")
        expected_decimals = {
            "profit_factor_research": Decimal("1.10"),
            "profit_factor_candidate_validation": Decimal("1.25"),
            "profit_factor_preferred": Decimal("1.50"),
            "bootstrap_confidence": Decimal("0.95"),
            "holm_alpha": Decimal("0.05"),
            "cost_stress_multiplier": Decimal("1.5"),
            "slippage_stress_multiplier": Decimal("2.0"),
            "ordinary_max_drawdown_percent": Decimal("8"),
            "ftmo_risk_limit_buffer": Decimal("0.80"),
        }
        for key, expected in expected_decimals.items():
            value = getattr(self, key)
            if not isinstance(value, Decimal) or not value.is_finite() or value != expected:
                raise PolicyContractError(f"{key} differs from its explicitly approved value")
        if self.bootstrap_method != "BLOCK_BOOTSTRAP":
            raise PolicyContractError("Only BLOCK_BOOTSTRAP is approved")
        if self.holdout_mode != "CHRONOLOGICAL_INDEPENDENT_ONE_SHOT":
            raise PolicyContractError("Only the independent one-shot holdout is approved")
        if self.bootstrap_block_length is not None and (
            type(self.bootstrap_block_length) is not int
            or self.bootstrap_block_length < 1
        ):
            raise PolicyContractError("bootstrap_block_length must be a positive integer or unresolved")
        for key in ("baseline_id", "regime_definition_id", "source_authority_id", "window_acceptance_rule"):
            value = getattr(self, key)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise PolicyContractError(f"{key} must be a non-empty string or unresolved")
        if self.stress_min_profit_factor is not None and (
            not isinstance(self.stress_min_profit_factor, Decimal)
            or not self.stress_min_profit_factor.is_finite()
            or self.stress_min_profit_factor < 0
        ):
            raise PolicyContractError("stress_min_profit_factor must be non-negative or unresolved")
        if self.baseline_id != "CASH_NO_TRADE":
            raise PolicyContractError("Primary baseline must be CASH_NO_TRADE")
        if self.stress_min_profit_factor != Decimal("1.00"):
            raise PolicyContractError("Stress profit factor floor must equal 1.00")
        if self.window_acceptance_rule != "MIN_80_PERCENT_POSITIVE_AND_LEAVE_BEST_OUT_POSITIVE":
            raise PolicyContractError("Window acceptance rule differs from approved policy")
        if (self.holdout_start is None) != (self.holdout_end is None):
            raise PolicyContractError("Both holdout dates must be set together")
        if self.holdout_start is not None:
            start = _iso_date(self.holdout_start, "holdout_start")
            end = _iso_date(self.holdout_end, "holdout_end")
            if start > end:
                raise PolicyContractError("holdout_start must not follow holdout_end")
        if (self.approved_by is None) != (self.approved_at is None):
            raise PolicyContractError("Approval identity and timestamp must be set together")
        if self.approved_by is not None:
            _required_string(self.approved_by, "approved_by")
            _iso_date(self.approved_at, "approved_at")
            if self.pending_decisions:
                raise PolicyContractError("Cannot fully approve a policy with unresolved decisions")

    @property
    def profile_id(self):
        return self.profile.profile_id

    @property
    def approval_status(self):
        return "APPROVED" if self.approved_by is not None else "PARTIALLY_APPROVED"

    @property
    def pending_decisions(self):
        pending = []
        if self.baseline_id is None:
            pending.append("baseline_id")
        if self.bootstrap_block_length is None:
            pending.append("bootstrap_block_length")
        if self.holdout_start is None:
            pending.append("holdout_dates")
        if self.regime_definition_id is None:
            pending.append("regime_definition_id")
        if self.stress_min_profit_factor is None:
            pending.append("stress_min_profit_factor")
        if self.window_acceptance_rule is None:
            pending.append("window_acceptance_rule")
        if self.source_authority_id is None:
            pending.append("source_authority_id")
        pending.extend((
            "bootstrap_configuration_freeze",
            "historical_coverage_and_holdout_split",
            "daily_net_return_evidence_binding",
            "scientific_acceptance_enforcement",
            "final_independent_attestation",
        ))
        return tuple(pending)

    def _parameters_dict(self):
        return {
            "minimum_total_trades": self.minimum_total_trades,
            "minimum_windows": self.minimum_windows,
            "minimum_trades_per_window": self.minimum_trades_per_window,
            "profit_factor_research": _decimal_text(self.profit_factor_research),
            "profit_factor_candidate_validation": _decimal_text(self.profit_factor_candidate_validation),
            "profit_factor_preferred": _decimal_text(self.profit_factor_preferred),
            "bootstrap_method": self.bootstrap_method,
            "bootstrap_confidence": _decimal_text(self.bootstrap_confidence),
            "holm_alpha": _decimal_text(self.holm_alpha),
            "cost_stress_multiplier": _decimal_text(self.cost_stress_multiplier),
            "slippage_stress_multiplier": _decimal_text(self.slippage_stress_multiplier),
            "ordinary_max_drawdown_percent": _decimal_text(self.ordinary_max_drawdown_percent),
            "ftmo_risk_limit_buffer": _decimal_text(self.ftmo_risk_limit_buffer),
            "holdout_mode": self.holdout_mode,
            "bootstrap_block_length": self.bootstrap_block_length,
            "baseline_id": self.baseline_id,
            "holdout_start": self.holdout_start,
            "holdout_end": self.holdout_end,
            "regime_definition_id": self.regime_definition_id,
            "stress_min_profit_factor": (
                _decimal_text(self.stress_min_profit_factor)
                if self.stress_min_profit_factor is not None else None
            ),
            "window_acceptance_rule": self.window_acceptance_rule,
            "source_authority_id": self.source_authority_id,
        }

    def to_dict(self):
        payload = {
            "schema_version": self.schema_version,
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "profile": self.profile.to_dict(),
            "approved_decisions": list(APPROVED_DECISIONS),
            "parameters": self._parameters_dict(),
            "unresolved": list(self.pending_decisions),
            "approval": {
                "approved_by": self.approved_by,
                "approved_at": self.approved_at,
            },
            "approval_status": self.approval_status,
            "synthetic_evidence_promotable": False,
        }
        payload["fingerprint"] = self.fingerprint
        return payload

    @property
    def fingerprint(self):
        encoded = json.dumps(
            {
                "schema_version": self.schema_version,
                "policy_id": self.policy_id,
                "policy_version": self.policy_version,
                "profile": self.profile.to_dict(),
                "approved_decisions": list(APPROVED_DECISIONS),
                "parameters": self._parameters_dict(),
                "unresolved": list(self.pending_decisions),
                "approval": {
                    "approved_by": self.approved_by,
                    "approved_at": self.approved_at,
                },
                "approval_status": self.approval_status,
                "synthetic_evidence_promotable": False,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) != _POLICY_FIELDS | {"fingerprint"}:
            raise PolicyContractError("Policy fields do not match schema")
        if type(data["schema_version"]) is not int:
            raise PolicyContractError("schema_version must be an integer")
        if data["policy_id"] != POLICY_ID or data["policy_version"] != POLICY_VERSION:
            raise PolicyContractError("Unsupported policy identity/version")
        if data["approved_decisions"] != list(APPROVED_DECISIONS):
            raise PolicyContractError("Approved decision record does not match the recorded approval")
        if data["synthetic_evidence_promotable"] is not False:
            raise PolicyContractError("Synthetic evidence must never be promotable")
        profile = PolicyProfile.from_dict(data["profile"])
        parameters = data["parameters"]
        if not isinstance(parameters, dict) or set(parameters) != _PARAMETER_FIELDS:
            raise PolicyContractError("Parameter fields do not match schema")
        approval = data["approval"]
        if not isinstance(approval, dict) or set(approval) != _APPROVAL_FIELDS:
            raise PolicyContractError("Approval fields do not match schema")
        parsed = {
            "profile": profile,
            "schema_version": data["schema_version"],
            "policy_id": data["policy_id"],
            "policy_version": data["policy_version"],
            "minimum_total_trades": parameters["minimum_total_trades"],
            "minimum_windows": parameters["minimum_windows"],
            "minimum_trades_per_window": parameters["minimum_trades_per_window"],
            "profit_factor_research": _decimal(parameters["profit_factor_research"], "profit_factor_research"),
            "profit_factor_candidate_validation": _decimal(parameters["profit_factor_candidate_validation"], "profit_factor_candidate_validation"),
            "profit_factor_preferred": _decimal(parameters["profit_factor_preferred"], "profit_factor_preferred"),
            "bootstrap_method": parameters["bootstrap_method"],
            "bootstrap_confidence": _decimal(parameters["bootstrap_confidence"], "bootstrap_confidence"),
            "holm_alpha": _decimal(parameters["holm_alpha"], "holm_alpha"),
            "cost_stress_multiplier": _decimal(parameters["cost_stress_multiplier"], "cost_stress_multiplier"),
            "slippage_stress_multiplier": _decimal(parameters["slippage_stress_multiplier"], "slippage_stress_multiplier"),
            "ordinary_max_drawdown_percent": _decimal(parameters["ordinary_max_drawdown_percent"], "ordinary_max_drawdown_percent"),
            "ftmo_risk_limit_buffer": _decimal(parameters["ftmo_risk_limit_buffer"], "ftmo_risk_limit_buffer"),
            "holdout_mode": parameters["holdout_mode"],
            "bootstrap_block_length": parameters["bootstrap_block_length"],
            "baseline_id": parameters["baseline_id"],
            "holdout_start": parameters["holdout_start"],
            "holdout_end": parameters["holdout_end"],
            "regime_definition_id": parameters["regime_definition_id"],
            "stress_min_profit_factor": (
                _decimal(parameters["stress_min_profit_factor"], "stress_min_profit_factor")
                if parameters["stress_min_profit_factor"] is not None else None
            ),
            "window_acceptance_rule": parameters["window_acceptance_rule"],
            "source_authority_id": parameters["source_authority_id"],
            "approved_by": approval["approved_by"],
            "approved_at": approval["approved_at"],
        }
        policy = cls(**parsed)
        if data["approval_status"] != policy.approval_status:
            raise PolicyContractError("approval_status does not match resolved decisions")
        if data["unresolved"] != list(policy.pending_decisions):
            raise PolicyContractError("unresolved decisions do not match policy parameters")
        fingerprint = data["fingerprint"]
        if not isinstance(fingerprint, str) or not _FINGERPRINT_RE.fullmatch(fingerprint):
            raise PolicyContractError("fingerprint must be a lowercase SHA-256 digest")
        if fingerprint != policy.fingerprint:
            raise PolicyContractError("Policy fingerprint mismatch")
        return policy


def resolve_profile(policies, profile):
    if not isinstance(profile, PolicyProfile):
        raise PolicyContractError("profile must be a PolicyProfile")
    if not isinstance(policies, (tuple, list)):
        raise PolicyContractError("policies must be a tuple or list")
    matches = [
        policy for policy in policies
        if isinstance(policy, ScientificValidationPolicy)
        and policy.profile_id == profile.profile_id
    ]
    if len(matches) != 1:
        raise PolicyContractError("Profile resolution must return exactly one policy")
    return matches[0]


def _assessment(decision, policy, reasons):
    return {
        "decision": decision,
        "policy_id": policy.policy_id,
        "policy_version": policy.policy_version,
        "profile_id": policy.profile_id,
        "policy_fingerprint": policy.fingerprint,
        "reasons": list(reasons),
        "promotion_authorized": False,
    }


def _report_decimal(mapping, key):
    if not isinstance(mapping, dict) or key not in mapping:
        return None
    value = mapping[key]
    if isinstance(value, bool):
        raise PolicyContractError(f"{key} must be numeric, not boolean")
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, str) and _REPORT_DECIMAL_RE.fullmatch(value):
        parsed = Decimal(value)
    else:
        raise PolicyContractError(f"{key} must be a finite decimal string")
    if not parsed.is_finite():
        raise PolicyContractError(f"{key} must be finite")
    return parsed



def assess_window_stability(robustness):
    """Assess already reconciled walk-forward metrics."""
    if not isinstance(robustness, dict):
        return "INSUFFICIENT", "WINDOW_STABILITY_EVIDENCE_MISSING"

    total = robustness.get("total_windows")
    profitable = robustness.get("profitable_windows")

    if (
        type(total) is not int
        or total <= 0
        or type(profitable) is not int
        or not 0 <= profitable <= total
    ):
        return "REJECTED", "WINDOW_STABILITY_COUNTS_INVALID"

    if robustness.get("net_profit_without_best_window") is None:
        return "INSUFFICIENT", "WINDOW_STABILITY_NET_MISSING"

    try:
        remaining = _report_decimal(
            robustness, "net_profit_without_best_window"
        )
    except PolicyContractError:
        return "REJECTED", "WINDOW_STABILITY_NET_INVALID"

    if remaining is None:
        return "INSUFFICIENT", "WINDOW_STABILITY_NET_MISSING"

    if profitable * 5 < total * 4:
        return "REJECTED", "PROFITABLE_WINDOW_FLOOR_NOT_MET"

    if remaining <= 0:
        return "REJECTED", "LEAVE_BEST_OUT_NET_NOT_POSITIVE"

    return "PASS", None


def assess_stressed_profitability(policy, economics):
    """Assess the verified combined accounting stress scenario."""
    if not isinstance(economics, dict):
        return "INSUFFICIENT", "STRESS_EVIDENCE_MISSING"

    scenarios = economics.get("scenarios")
    if not isinstance(scenarios, dict):
        return "INSUFFICIENT", "STRESS_SCENARIOS_MISSING"

    combined = scenarios.get("COMBINED")
    if not isinstance(combined, dict):
        return "INSUFFICIENT", "COMBINED_STRESS_MISSING"

    if combined.get("net_pnl") is None:
        return "INSUFFICIENT", "STRESS_NET_MISSING"

    try:
        net = _report_decimal(combined, "net_pnl")
        pf = (
            None if combined.get("profit_factor") is None
            else _report_decimal(combined, "profit_factor")
        )
    except PolicyContractError:
        return "REJECTED", "STRESS_METRICS_INVALID"

    if net is None:
        return "INSUFFICIENT", "STRESS_NET_MISSING"

    if net < 0:
        return "REJECTED", "STRESS_NET_NEGATIVE"

    if pf is None:
        return "INSUFFICIENT", "STRESS_PROFIT_FACTOR_UNDEFINED"

    if pf < policy.stress_min_profit_factor:
        return "REJECTED", "STRESS_ACCEPTANCE_FLOOR_NOT_MET"

    return "PASS", None


def assess_net_economic_viability(metrics):
    """Assess reconciled net economics without authorizing promotion."""
    from decimal import localcontext, Inexact

    if not isinstance(metrics, dict):
        return "INSUFFICIENT", "NET_ECONOMIC_METRICS_MISSING"

    required = (
        "total_trades", "wins", "losses", "breakeven",
        "winning_trade_pnl", "losing_trade_pnl",
        "net_profit", "net_expectancy_per_trade",
        "average_net_win", "average_net_loss",
        "net_payoff_ratio",
        "breakeven_win_rate_nonzero_percent",
    )

    if any(key not in metrics for key in required):
        return "INSUFFICIENT", "NET_ECONOMIC_METRICS_INCOMPLETE"

    try:
        total, wins, losses, zero = (
            metrics[key] for key in
            ("total_trades", "wins", "losses", "breakeven")
        )

        if any(type(n) is not int or n < 0
               for n in (total, wins, losses, zero)):
            return "REJECTED", "NET_ECONOMIC_COUNTS_INVALID"

        if total != wins + losses + zero:
            return "REJECTED", "NET_ECONOMIC_COUNTS_MISMATCH"

        if total == 0:
            return "INSUFFICIENT", "NET_ECONOMIC_NO_TRADES"

        def number(key):
            value = metrics[key]
            if value is None:
                return None
            return _report_decimal(metrics, key)

        gross_wins = number("winning_trade_pnl")
        gross_losses = number("losing_trade_pnl")
        net = number("net_profit")

        if any(v is None for v in (gross_wins, gross_losses, net)):
            return "INSUFFICIENT", "NET_ECONOMIC_AMOUNTS_MISSING"

        if (
            gross_wins < 0 or gross_losses < 0
            or (gross_wins > 0) != (wins > 0)
            or (gross_losses > 0) != (losses > 0)
        ):
            return "REJECTED", "NET_ECONOMIC_AMOUNTS_INVALID"

        with localcontext() as ctx:
            ctx.prec = 64
            ctx.traps[Inexact] = True
            if net != gross_wins - gross_losses:
                return "REJECTED", "NET_ECONOMIC_PNL_MISMATCH"

        with localcontext() as ctx:
            ctx.prec = 28
            ctx.traps[Inexact] = False

            avg_win = gross_wins / wins if wins else None
            avg_loss = gross_losses / losses if losses else None

            expected = {
                "average_net_win": avg_win,
                "average_net_loss": avg_loss,
                "net_expectancy_per_trade": net / total,
                "net_payoff_ratio": (
                    avg_win / avg_loss if wins and losses else None
                ),
                "breakeven_win_rate_nonzero_percent": (
                    avg_loss * 100 / (avg_win + avg_loss)
                    if wins and losses else None
                ),
            }

            for key, value in expected.items():
                if number(key) != value:
                    return "REJECTED", "NET_ECONOMIC_METRIC_MISMATCH:" + key

        if net <= 0:
            return "REJECTED", "NET_EXPECTANCY_NOT_POSITIVE"

        if not wins or not losses:
            return "INSUFFICIENT", "NET_PAYOFF_UNDEFINED"

        # Positive reconciled net PnL establishes that the
        # observed nonzero win rate exceeds economic breakeven.
        return "PASS", None

    except (ArithmeticError, TypeError, ValueError, KeyError):
        return "REJECTED", "NET_ECONOMIC_METRICS_INVALID"


def assess_scientific_result(
    policy: ScientificValidationPolicy,
    result,
    *,
    source_authority_verifier: Callable | None = None,
):
    """Classify report content. Durable delivery uses assess_registered_scientific_result."""
    if not isinstance(policy, ScientificValidationPolicy):
        raise PolicyContractError("policy must be a ScientificValidationPolicy")
    if not isinstance(result, dict):
        return _assessment("REJECTED", policy, ["INVALID_RESULT"])
    if policy.pending_decisions:
        return _assessment(
            "INSUFFICIENT",
            policy,
            [f"POLICY_DECISIONS_PENDING:{','.join(policy.pending_decisions)}"],
        )
    if policy.approval_status != "APPROVED":
        return _assessment("INSUFFICIENT", policy, ["POLICY_NOT_APPROVED"])

    if result.get("policy_fingerprint") != policy.fingerprint:
        return _assessment("REJECTED", policy, ["POLICY_FINGERPRINT_MISMATCH"])
    if result.get("profile_id") != policy.profile_id:
        return _assessment("REJECTED", policy, ["PROFILE_MISMATCH"])

    origin = result.get("evidence_origin")
    if origin == "SYNTHETIC":
        return _assessment("INSUFFICIENT", policy, ["SYNTHETIC_EVIDENCE_NOT_ELIGIBLE"])
    if origin != "AUTHENTICATED_HISTORICAL":
        return _assessment("INSUFFICIENT", policy, ["HISTORICAL_EVIDENCE_UNVERIFIED"])
    if not callable(source_authority_verifier):
        return _assessment("INSUFFICIENT", policy, ["SOURCE_AUTHORITY_NOT_CONFIGURED"])
    authority_result = source_authority_verifier(
        result.get("source_attestation"),
        policy.profile,
        policy.source_authority_id,
    )
    if authority_result is False:
        return _assessment("REJECTED", policy, ["SOURCE_AUTHORITY_REJECTED"])
    if authority_result is not True:
        return _assessment("INSUFFICIENT", policy, ["SOURCE_AUTHORITY_UNVERIFIED"])

    holdout = result.get("holdout")
    if not isinstance(holdout, dict):
        return _assessment("INSUFFICIENT", policy, ["HOLDOUT_EVIDENCE_MISSING"])
    if not {
        "independent",
        "use_count",
        "selection_cutoff",
        "start",
        "end",
    }.issubset(holdout):
        return _assessment("INSUFFICIENT", policy, ["HOLDOUT_EVIDENCE_INCOMPLETE"])
    if (
        holdout.get("independent") is not True
        or type(holdout.get("use_count")) is not int
        or holdout["use_count"] != 1
        or holdout.get("start") != policy.holdout_start
        or holdout.get("end") != policy.holdout_end
    ):
        return _assessment("REJECTED", policy, ["HOLDOUT_CONTRACT_VIOLATION"])
    cutoff_value = holdout.get("selection_cutoff")
    if not isinstance(cutoff_value, str):
        return _assessment("INSUFFICIENT", policy, ["HOLDOUT_SELECTION_CUTOFF_MISSING"])
    try:
        cutoff = _iso_date(cutoff_value, "selection_cutoff")
    except PolicyContractError:
        return _assessment("REJECTED", policy, ["HOLDOUT_SELECTION_CUTOFF_INVALID"])
    if cutoff >= _iso_date(policy.holdout_start, "holdout_start"):
        return _assessment("REJECTED", policy, ["HOLDOUT_TEMPORAL_ORDER_INVALID"])
    if result.get("baseline_id") != policy.baseline_id:
        return _assessment("REJECTED", policy, ["BASELINE_MISMATCH"])

    from Core.strategy_validator import StrategyValidator

    quantitative = result.get("quantitative_result")
    integrity = StrategyValidator(approved_policy=None).verify_quantitative_integrity(
        quantitative
    )
    if integrity.get("valid") is not True:
        return _assessment("REJECTED", policy, ["QUANTITATIVE_INTEGRITY_FAILED"])

    from Core.strategy_evaluation_protocol import assess_walk_forward_robustness

    robustness = assess_walk_forward_robustness(result.get("walk_forward_report"))
    if not isinstance(robustness, dict):
        return _assessment("REJECTED", policy, ["WALK_FORWARD_INTEGRITY_FAILED"])
    total_trades = robustness["aggregate_metrics"]["total_trades"]
    if total_trades < policy.minimum_total_trades:
        return _assessment("INSUFFICIENT", policy, ["TOTAL_TRADE_FLOOR_NOT_MET"])
    if robustness["total_windows"] < policy.minimum_windows:
        return _assessment("INSUFFICIENT", policy, ["WINDOW_FLOOR_NOT_MET"])
    if robustness["minimum_window_trades"] < policy.minimum_trades_per_window:
        return _assessment("INSUFFICIENT", policy, ["PER_WINDOW_TRADE_FLOOR_NOT_MET"])

    stability_status, stability_reason = assess_window_stability(robustness)
    if stability_reason is not None:
        return _assessment(stability_status, policy, [stability_reason])

    stage = result.get("evaluation_stage")
    if stage not in EVALUATION_STAGES:
        return _assessment("REJECTED", policy, ["INVALID_EVALUATION_STAGE"])
    pf_threshold = {
        "RESEARCH": policy.profit_factor_research,
        "CANDIDATE_VALIDATION": policy.profit_factor_candidate_validation,
        "PREFERRED": policy.profit_factor_preferred,
    }[stage]
    actual_pf = robustness["aggregate_metrics"].get("profit_factor")
    if actual_pf is None:
        return _assessment("INSUFFICIENT", policy, ["PROFIT_FACTOR_UNDEFINED"])
    actual_pf = Decimal(str(actual_pf))
    if not actual_pf.is_finite() or actual_pf < pf_threshold:
        return _assessment("REJECTED", policy, ["PROFIT_FACTOR_FLOOR_NOT_MET"])

    economic_status, economic_reason = assess_net_economic_viability(
        robustness["aggregate_metrics"]
    )
    if economic_reason is not None:
        return _assessment(economic_status, policy, [economic_reason])

    statistics = result.get("statistics")
    if not isinstance(statistics, dict):
        return _assessment("INSUFFICIENT", policy, ["STATISTICAL_EVIDENCE_MISSING"])
    inference_sample = result.get("inference_sample")
    if (
        not isinstance(inference_sample, dict)
        or inference_sample.get("evidence_origin") != origin
    ):
        return _assessment(
            "REJECTED",
            policy,
            ["STATISTICAL_EVIDENCE_ORIGIN_MISMATCH"],
        )
    from Core.oos_statistical_inference import verify_holm_evidence

    statistical_reason = verify_holm_evidence(
        policy,
        inference_sample,
        statistics,
        result.get("holm_family"),
    )
    if statistical_reason is not None:
        insufficient_reasons = {
            "STATISTICAL_EVIDENCE_MISSING",
            "STATISTICAL_FAMILY_INSUFFICIENT",
            "STATISTICAL_FAMILY_INCOMPLETE",
        }
        decision = (
            "INSUFFICIENT"
            if statistical_reason in insufficient_reasons
            else "REJECTED"
        )
        return _assessment(decision, policy, [statistical_reason])
    window_trade_counts = statistics["window_trade_counts"]
    if (
        statistics["total_trade_count"] != total_trades
        or statistics["window_count"] != robustness["total_windows"]
        or not window_trade_counts
        or min(window_trade_counts) != robustness["minimum_window_trades"]
    ):
        return _assessment("REJECTED", policy, ["STATISTICAL_WALK_FORWARD_COUNTS_MISMATCH"])
    walk_forward_report = result.get("walk_forward_report")
    if not isinstance(walk_forward_report, dict):
        return _assessment("INSUFFICIENT", policy, ["WALK_FORWARD_WINDOW_COUNTS_MISSING"])
    walk_forward_windows = walk_forward_report.get("windows")
    if not isinstance(walk_forward_windows, list) or not walk_forward_windows:
        return _assessment("INSUFFICIENT", policy, ["WALK_FORWARD_WINDOW_COUNTS_MISSING"])
    reported_window_counts = []
    for window in walk_forward_windows:
        try:
            count = window["result"]["net_metrics"]["total_trades"]
        except (KeyError, TypeError):
            return _assessment("INSUFFICIENT", policy, ["WALK_FORWARD_WINDOW_COUNTS_MISSING"])
        if type(count) is not int or count < 0:
            return _assessment("REJECTED", policy, ["WALK_FORWARD_WINDOW_COUNTS_INVALID"])
        reported_window_counts.append(count)
    if reported_window_counts != window_trade_counts:
        return _assessment("REJECTED", policy, ["STATISTICAL_WINDOW_COUNTS_MISMATCH"])
    ci_lower = _report_decimal(statistics, "confidence_interval_lower")
    adjusted_p = _report_decimal(statistics, "holm_adjusted_p_value")
    if ci_lower is None or adjusted_p is None:
        return _assessment("INSUFFICIENT", policy, ["STATISTICAL_INTERVAL_INCOMPLETE"])
    if not Decimal("0") <= adjusted_p <= Decimal("1"):
        return _assessment("REJECTED", policy, ["STATISTICAL_INTERVAL_INVALID"])
    if ci_lower <= 0 or adjusted_p > policy.holm_alpha:
        return _assessment("INSUFFICIENT", policy, ["BASELINE_SUPERIORITY_NOT_ESTABLISHED"])

    economics = result.get("cost_stress")
    if not isinstance(economics, dict):
        return _assessment("INSUFFICIENT", policy, ["COST_STRESS_EVIDENCE_MISSING"])
    if (
        _report_decimal(economics, "cost_multiplier") != policy.cost_stress_multiplier
        or _report_decimal(economics, "slippage_multiplier") != policy.slippage_stress_multiplier
        or economics.get("base_costs_reconciled") is not True
        or economics.get("stress_costs_applied") is not True
    ):
        return _assessment("REJECTED", policy, ["COST_STRESS_PROTOCOL_MISMATCH"])
    if economics.get("evidence_origin") != origin:
        return _assessment("REJECTED", policy, ["COST_STRESS_EVIDENCE_ORIGIN_MISMATCH"])
    from Core.oos_economic_robustness import verify_oos_economic_robustness

    cost_stress_reason = verify_oos_economic_robustness(
        policy,
        result.get("walk_forward_report"),
        economics,
        source_authority_verified=True,
    )
    if cost_stress_reason is not None:
        insufficient_reasons = {
            "COST_STRESS_BASE_REPORT_INVALID",
        }
        return _assessment(
            "INSUFFICIENT" if cost_stress_reason in insufficient_reasons else "REJECTED",
            policy,
            [cost_stress_reason],
        )
    attestation = result.get("source_attestation")
    attested_walk_forward = (
        attestation.get("base_walk_forward_fingerprint")
        if isinstance(attestation, dict) else None
    )
    if attested_walk_forward is None:
        return _assessment(
            "INSUFFICIENT",
            policy,
            ["SOURCE_AUTHORITY_SAMPLE_BINDING_MISSING"],
        )
    if attested_walk_forward != economics.get("base_walk_forward_fingerprint"):
        return _assessment(
            "REJECTED",
            policy,
            ["SOURCE_AUTHORITY_SAMPLE_BINDING_MISMATCH"],
        )
    if economics.get("financing_credit_treatment_approved") is not True:
        return _assessment(
            "INSUFFICIENT",
            policy,
            ["FINANCING_CREDIT_STRESS_TREATMENT_UNAPPROVED"],
        )
    stress_risk = economics.get("risk_assessment")
    if not isinstance(stress_risk, dict):
        return _assessment("INSUFFICIENT", policy, ["COST_STRESS_RISK_EVIDENCE_MISSING"])
    if stress_risk.get("status") == "REJECTED":
        return _assessment("REJECTED", policy, ["COST_STRESS_RISK_LIMIT_EXCEEDED"])
    if stress_risk.get("status") != "VALIDATED":
        return _assessment(
            "INSUFFICIENT",
            policy,
            ["COST_STRESS_RISK_RECALCULATION_INSUFFICIENT"],
        )
    stress_status, stress_reason = assess_stressed_profitability(policy, economics)
    if stress_reason is not None:
        return _assessment(stress_status, policy, [stress_reason])

    risk = result.get("risk")
    if not isinstance(risk, dict) or risk.get("phoenix_limits_honored") is not True:
        return _assessment("REJECTED", policy, ["PHOENIX_RISK_LIMITS_NOT_VERIFIED"])
    max_trade_risk = _report_decimal(risk, "max_trade_risk_percent")
    max_daily_loss = _report_decimal(risk, "max_daily_loss_percent")
    if max_trade_risk is None or max_daily_loss is None:
        return _assessment("INSUFFICIENT", policy, ["PHOENIX_RISK_METRICS_MISSING"])
    loss_streak = risk.get("max_consecutive_losses_observed")
    if type(loss_streak) is not int or loss_streak < 0:
        return _assessment("INSUFFICIENT", policy, ["PHOENIX_LOSS_STREAK_MISSING"])
    if (
        max_trade_risk > Decimal(str(settings.MAX_RISK))
        or max_daily_loss > Decimal(str(settings.MAX_DAILY_LOSS_PERCENT))
        or loss_streak > settings.MAX_CONSECUTIVE_LOSSES
        or risk.get("consecutive_loss_guard_enforced") is not True
        or type(risk.get("consecutive_loss_halt_after")) is not int
        or risk["consecutive_loss_halt_after"] != settings.MAX_CONSECUTIVE_LOSSES
    ):
        return _assessment("REJECTED", policy, ["PHOENIX_RISK_LIMIT_EXCEEDED"])
    if risk.get("intratrade_drawdown_status") != "VALIDATED":
        return _assessment("INSUFFICIENT", policy, ["INTRATRADE_DRAWDOWN_NOT_VALIDATED"])
    if policy.profile.account_type == "ORDINARY":
        drawdown = _report_decimal(risk, "max_drawdown_percent")
        if drawdown is None:
            return _assessment("INSUFFICIENT", policy, ["ORDINARY_DRAWDOWN_MISSING"])
        if drawdown > policy.ordinary_max_drawdown_percent:
            return _assessment("REJECTED", policy, ["ORDINARY_DRAWDOWN_LIMIT_EXCEEDED"])
    else:
        daily_usage = _report_decimal(risk, "ftmo_daily_limit_utilization_percent")
        total_usage = _report_decimal(risk, "ftmo_total_limit_utilization_percent")
        if daily_usage is None or total_usage is None:
            return _assessment("INSUFFICIENT", policy, ["FTMO_RISK_USAGE_MISSING"])
        buffer_percent = policy.ftmo_risk_limit_buffer * 100
        if daily_usage > buffer_percent or total_usage > buffer_percent:
            return _assessment("REJECTED", policy, ["FTMO_RESEARCH_BUFFER_EXCEEDED"])
        if risk.get("ftmo_limits_honored") is not True:
            return _assessment("REJECTED", policy, ["FTMO_RISK_LIMITS_NOT_VERIFIED"])

    return _assessment("ACCEPTED", policy, [])
