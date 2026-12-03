from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.scientific_validation_policy import (
    APPROVED_DECISIONS,
    PolicyContractError,
    PolicyProfile,
    ScientificValidationPolicy,
    assess_scientific_result,
    resolve_profile,
)
from Core.oos_statistical_inference import (
    apply_holm_correction,
    paired_block_bootstrap,
)


def profile(account_type="ORDINARY", phase=None, timeframe="H4"):
    return PolicyProfile(
        account_type=account_type,
        ftmo_phase=phase,
        broker_id="TEST_BROKER",
        symbol="EURUSD",
        timeframe=timeframe,
        account_currency="USD",
    )


def incomplete_policy():
    return ScientificValidationPolicy(profile=profile())


def complete_policy(monkeypatch, account_type="ORDINARY", phase=None, timeframe="H4"):
    # Test-only simulation of a future fully resolved contract.
    monkeypatch.setattr(
        ScientificValidationPolicy,
        "pending_decisions",
        property(lambda self: ()),
    )
    return ScientificValidationPolicy(
        profile=profile(account_type, phase, timeframe),
        bootstrap_block_length=5,
        baseline_id="CASH_NO_TRADE",
        holdout_start="2026-01-01",
        holdout_end="2026-12-31",
        regime_definition_id="test_regimes_v1",
        stress_min_profit_factor=Decimal("1.0"),
        window_acceptance_rule="MIN_80_PERCENT_POSITIVE_AND_LEAVE_BEST_OUT_POSITIVE",
        source_authority_id="test_source_authority",
        approved_by="test-policy-owner",
        approved_at="2026-12-02",
    )


def report_for(
    policy,
    *,
    evidence_origin="AUTHENTICATED_HISTORICAL",
    trade_counts=None,
    candidate_value="0.02",
    baseline_value="0",
    replicates=100,
):
    trade_counts = trade_counts or [40, 40, 40, 40, 40]
    attempt_id = "attempt-1"
    family_id = "test-family-v1"
    sample_windows = []
    walk_forward_windows = []
    first_timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for window_index, trade_count in enumerate(trade_counts):
        observations = []
        for observation_index in range(10):
            timestamp = first_timestamp + timedelta(
                days=window_index * 30 + observation_index
            )
            observations.append(
                {
                    "observation_id": f"observation-{window_index}-{observation_index}",
                    "timestamp": timestamp.isoformat(),
                    "candidate_value": candidate_value,
                    "baseline_value": baseline_value,
                }
            )
        sample_windows.append(
            {
                "window_id": f"window-{window_index}",
                "trade_count": trade_count,
                "observations": observations,
            }
        )
        walk_forward_windows.append(
            {
                "result": {
                    "net_metrics": {
                        "total_trades": trade_count,
                    }
                }
            }
        )
    inference_sample = {
        "policy_fingerprint": policy.fingerprint,
        "profile_id": policy.profile_id,
        "baseline_id": policy.baseline_id or "test_baseline_pending",
        "candidate_id": "trial-1",
        "statistic_id": "ARITHMETIC_MEAN_PAIRED_DIFFERENCE",
        "metric_id": "test_paired_metric",
        "measurement_unit": "test_unit",
        "observation_unit": "test_daily_observation",
        "evidence_origin": evidence_origin,
        "windows": sample_windows,
    }
    initial_statistics = paired_block_bootstrap(
        policy,
        inference_sample,
        block_length=policy.bootstrap_block_length or 5,
        replicates=replicates,
        random_seed=1729,
        trial_id="trial-1",
        attempt_id=attempt_id,
        family_id=family_id,
        family_attempt_ids=[attempt_id],
    )
    holm_family = apply_holm_correction(
        policy,
        [initial_statistics],
        family_id=family_id,
        family_attempt_ids=[attempt_id],
    )
    statistics = holm_family["results"][0]
    return {
        "policy_fingerprint": policy.fingerprint,
        "profile_id": policy.profile_id,
        "evidence_origin": evidence_origin,
        "source_attestation": {
            "test": "only",
            "base_walk_forward_fingerprint": "test-walk-forward-fingerprint",
        },
        "holdout": {
            "independent": True,
            "use_count": 1,
            "selection_cutoff": "2025-12-31",
            "start": policy.holdout_start,
            "end": policy.holdout_end,
        },
        "baseline_id": policy.baseline_id,
        "quantitative_result": {"synthetic_test_payload": True},
        "walk_forward_report": {"windows": walk_forward_windows},
        "evaluation_stage": "RESEARCH",
        "inference_sample": inference_sample,
        "statistics": statistics,
        "holm_family": holm_family,
        "cost_stress": {
            "cost_multiplier": "1.5",
            "slippage_multiplier": "2",
            "evidence_origin": evidence_origin,
            "base_walk_forward_fingerprint": "test-walk-forward-fingerprint",
            "base_costs_reconciled": True,
            "stress_costs_applied": True,
            "financing_credit_treatment_approved": True,
            "stress_profit_factor": "1.10",
            "scenarios": {
                "COMBINED": {
                    "profit_factor": "1.10",
                    "net_pnl": "10",
                }
            },
            "risk_assessment": {"status": "VALIDATED"},
        },
        "risk": {
            "phoenix_limits_honored": True,
            "max_trade_risk_percent": "1",
            "max_daily_loss_percent": "2.0",
            "consecutive_loss_guard_enforced": True,
            "consecutive_loss_halt_after": 4,
            "max_consecutive_losses_observed": 4,
            "intratrade_drawdown_status": "VALIDATED",
            "max_drawdown_percent": "8",
            "ftmo_limits_honored": True,
            "ftmo_daily_limit_utilization_percent": "80",
            "ftmo_total_limit_utilization_percent": "80",
        },
    }


def _b43c5_economic_fixture(trades, pf):
    from decimal import localcontext, Inexact

    wins = trades // 2
    losses = trades - wins

    with localcontext() as ctx:
        ctx.prec = 28
        ctx.traps[Inexact] = False

        gross_losses = Decimal(losses) * Decimal("100")
        gross_wins = (
            gross_losses * Decimal(pf)
            if pf is not None else Decimal("0")
        )
        net = gross_wins - gross_losses

        avg_win = gross_wins / wins if wins else None
        avg_loss = gross_losses / losses if losses else None

        return {
            "total_trades": trades,
            "wins": wins,
            "losses": losses,
            "breakeven": 0,
            "winning_trade_pnl": gross_wins,
            "losing_trade_pnl": gross_losses,
            "net_profit": net,
            "profit_factor": (
                Decimal(pf) if pf is not None else None
            ),
            "average_net_win": avg_win,
            "average_net_loss": avg_loss,
            "net_expectancy_per_trade": net / trades,
            "net_payoff_ratio": (
                avg_win / avg_loss if wins and losses else None
            ),
            "breakeven_win_rate_nonzero_percent": (
                avg_loss * 100 / (avg_win + avg_loss)
                if wins and losses else None
            ),
        }


def install_validation_stubs(monkeypatch, *, trades=200, windows=5, per_window=40, pf="1.2"):
    from Core.strategy_validator import StrategyValidator
    import Core.strategy_evaluation_protocol as protocol

    monkeypatch.setattr(
        StrategyValidator,
        "verify_quantitative_integrity",
        lambda self, result: {"valid": True},
    )
    monkeypatch.setattr(
        protocol,
        "assess_walk_forward_robustness",
        lambda report: {
            "aggregate_metrics": _b43c5_economic_fixture(trades, pf),
            "total_windows": windows,
            "minimum_window_trades": per_window,
            "profitable_windows": windows,
            "net_profit_without_best_window": "100",
            "robustness_status": "MEASURED_NOT_APPROVED",
        },
    )


def verify_test_attestation(attestation, resolved_profile, authority_id):
    return (
        isinstance(attestation, dict)
        and attestation.get("test") == "only"
        and attestation.get("base_walk_forward_fingerprint")
        == "test-walk-forward-fingerprint"
        and resolved_profile.symbol == "EURUSD"
        and authority_id == "test_source_authority"
    )


def install_cost_stress_stub(monkeypatch):
    import Core.oos_economic_robustness as economic_robustness

    monkeypatch.setattr(
        economic_robustness,
        "verify_oos_economic_robustness",
        lambda *args, **kwargs: None,
    )


def assess(policy, report, monkeypatch):
    install_validation_stubs(monkeypatch)
    install_cost_stress_stub(monkeypatch)
    return assess_scientific_result(
        policy,
        report,
        source_authority_verifier=verify_test_attestation,
    )


def test_policy_records_explicit_approvals_and_keeps_other_decisions_pending():
    policy = incomplete_policy()
    payload = policy.to_dict()

    assert tuple(payload["approved_decisions"]) == APPROVED_DECISIONS
    assert payload["approval_status"] == "PARTIALLY_APPROVED"
    assert {
        "bootstrap_block_length",
        "holdout_dates",
        "regime_definition_id",
        "source_authority_id",
    }.issubset(policy.pending_decisions)
    assert payload["synthetic_evidence_promotable"] is False


@pytest.mark.parametrize("timeframe", ["H1", "H4", "D1"])
def test_policy_accepts_only_the_explicitly_preserved_timeframes(timeframe):
    assert profile(timeframe=timeframe).timeframe == timeframe


@pytest.mark.parametrize(
    "values",
    [
        {"account_type": "ORDINARY", "phase": "CHALLENGE"},
        {"account_type": "FTMO_2_STEP", "phase": None},
        {"account_type": "FTMO_2_STEP", "phase": "LIVE"},
        {"account_type": "ORDINARY", "phase": None, "timeframe": "M15"},
    ],
)
def test_invalid_profile_dimensions_are_rejected(values):
    with pytest.raises(PolicyContractError):
        profile(**values)


def test_broker_profile_identifier_must_be_canonical():
    with pytest.raises(PolicyContractError, match="broker_id"):
        PolicyProfile(
            account_type="ORDINARY",
            ftmo_phase=None,
            broker_id="test-broker",
            symbol="EURUSD",
            timeframe="H4",
            account_currency="USD",
        )


def test_policy_rejects_modified_approved_numeric_parameters():
    with pytest.raises(PolicyContractError, match="minimum_total_trades"):
        ScientificValidationPolicy(
            profile=profile(),
            minimum_total_trades=199,
        )
    with pytest.raises(PolicyContractError, match="profit_factor_candidate_validation"):
        ScientificValidationPolicy(
            profile=profile(),
            profit_factor_candidate_validation=Decimal("1.20"),
        )


def test_policy_fingerprint_is_deterministic_and_round_trips():
    policy = incomplete_policy()
    first = policy.to_dict()
    second = policy.to_dict()

    assert first == second
    assert ScientificValidationPolicy.from_dict(first).fingerprint == policy.fingerprint

    reordered = dict(reversed(list(first.items())))
    assert ScientificValidationPolicy.from_dict(reordered).fingerprint == policy.fingerprint


def test_policy_loader_rejects_tampered_fingerprint_and_unknown_fields():
    policy = incomplete_policy()
    altered = deepcopy(policy.to_dict())
    altered["parameters"]["ordinary_max_drawdown_percent"] = "9"
    with pytest.raises(PolicyContractError, match="ordinary_max_drawdown_percent"):
        ScientificValidationPolicy.from_dict(altered)

    altered = deepcopy(policy.to_dict())
    altered["fingerprint"] = "0" * 64
    with pytest.raises(PolicyContractError, match="fingerprint mismatch"):
        ScientificValidationPolicy.from_dict(altered)

    altered = deepcopy(policy.to_dict())
    altered["unexpected"] = True
    with pytest.raises(PolicyContractError, match="fields do not match"):
        ScientificValidationPolicy.from_dict(altered)


def test_profile_resolution_requires_one_exact_match():
    one = incomplete_policy()
    other = ScientificValidationPolicy(
        profile=profile(timeframe="D1")
    )

    assert resolve_profile([one, other], one.profile) is one
    with pytest.raises(PolicyContractError, match="exactly one"):
        resolve_profile([one, one], one.profile)
    with pytest.raises(PolicyContractError, match="exactly one"):
        resolve_profile([one], other.profile)


def test_unresolved_policy_cannot_accept_even_a_strong_result(monkeypatch):
    policy = incomplete_policy()
    report = report_for(policy)

    decision = assess_scientific_result(
        policy,
        report,
        source_authority_verifier=verify_test_attestation,
    )

    assert decision["decision"] == "INSUFFICIENT"
    assert "POLICY_DECISIONS_PENDING" in decision["reasons"][0]
    assert decision["promotion_authorized"] is False


def test_synthetic_evidence_never_accepts(monkeypatch):
    policy = complete_policy(monkeypatch)
    decision = assess(
        policy,
        report_for(policy, evidence_origin="SYNTHETIC"),
        monkeypatch,
    )

    assert decision["decision"] == "INSUFFICIENT"
    assert decision["reasons"] == ["SYNTHETIC_EVIDENCE_NOT_ELIGIBLE"]
    assert decision["promotion_authorized"] is False


def test_profit_factor_alone_cannot_accept_and_full_report_can(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    report.pop("statistics")
    insufficient = assess(policy, report, monkeypatch)
    assert insufficient["decision"] == "INSUFFICIENT"
    assert insufficient["reasons"] == ["STATISTICAL_EVIDENCE_MISSING"]

    report = report_for(policy)
    accepted = assess(policy, report, monkeypatch)
    assert accepted["decision"] == "ACCEPTED"
    assert accepted["promotion_authorized"] is False


def test_cost_stress_fingerprint_and_risk_gate_are_mandatory(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    install_validation_stubs(monkeypatch)
    install_cost_stress_stub(monkeypatch)
    monkeypatch.setattr(
        "Core.oos_economic_robustness.verify_oos_economic_robustness",
        lambda *args, **kwargs: "COST_STRESS_FINGERPRINT_MISMATCH",
    )
    altered = assess_scientific_result(
        policy, report, source_authority_verifier=verify_test_attestation
    )
    assert altered["decision"] == "REJECTED"
    assert altered["reasons"] == ["COST_STRESS_FINGERPRINT_MISMATCH"]

    report = report_for(policy)
    monkeypatch.setattr(
        "Core.oos_economic_robustness.verify_oos_economic_robustness",
        lambda *args, **kwargs: None,
    )
    report["cost_stress"]["financing_credit_treatment_approved"] = False
    unapproved = assess_scientific_result(
        policy, report, source_authority_verifier=verify_test_attestation
    )
    assert unapproved["decision"] == "INSUFFICIENT"
    assert unapproved["reasons"] == [
        "FINANCING_CREDIT_STRESS_TREATMENT_UNAPPROVED"
    ]

    report["cost_stress"]["financing_credit_treatment_approved"] = True
    report["cost_stress"]["risk_assessment"]["status"] = "INSUFFICIENT"
    blocked = assess_scientific_result(
        policy, report, source_authority_verifier=verify_test_attestation
    )
    assert blocked["decision"] == "INSUFFICIENT"
    assert blocked["reasons"] == ["COST_STRESS_RISK_RECALCULATION_INSUFFICIENT"]
    assert blocked["promotion_authorized"] is False


@pytest.mark.parametrize(
    ("trades", "windows", "per_window", "trade_counts", "reason"),
    [
        (199, 5, 30, [39, 40, 40, 40, 40], "TOTAL_TRADE_FLOOR_NOT_MET"),
        (200, 4, 30, [50, 50, 50, 50], "WINDOW_FLOOR_NOT_MET"),
        (200, 5, 29, [29, 43, 43, 43, 42], "PER_WINDOW_TRADE_FLOOR_NOT_MET"),
    ],
)
def test_sample_size_boundaries_are_insufficient(
    trades, windows, per_window, trade_counts, reason, monkeypatch
):
    install_validation_stubs(
        monkeypatch,
        trades=trades,
        windows=windows,
        per_window=per_window,
    )
    policy = complete_policy(monkeypatch)
    decision = assess_scientific_result(
        policy,
        report_for(policy, trade_counts=trade_counts),
        source_authority_verifier=verify_test_attestation,
    )

    assert decision["decision"] == "INSUFFICIENT"
    assert decision["reasons"] == [reason]


def test_ordinary_drawdown_eight_percent_is_inclusive_but_excess_rejects(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    assert assess(policy, report, monkeypatch)["decision"] == "ACCEPTED"

    report = report_for(policy)
    report["risk"]["max_daily_loss_percent"] = "3"
    report["risk"]["max_trade_risk_percent"] = "1"
    assert assess(policy, report, monkeypatch)["decision"] == "ACCEPTED"

    report = report_for(policy)
    report["risk"]["max_drawdown_percent"] = "8.01"
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == ["ORDINARY_DRAWDOWN_LIMIT_EXCEEDED"]

    report = report_for(policy)
    report["risk"]["max_daily_loss_percent"] = "3.01"
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == ["PHOENIX_RISK_LIMIT_EXCEEDED"]


def test_ftmo_eighty_percent_buffer_boundary_is_enforced(monkeypatch):
    policy = complete_policy(monkeypatch, "FTMO_2_STEP", "CHALLENGE")
    report = report_for(policy)
    assert assess(policy, report, monkeypatch)["decision"] == "ACCEPTED"

    report = report_for(policy)
    report["risk"]["ftmo_daily_limit_utilization_percent"] = "80.01"
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == ["FTMO_RESEARCH_BUFFER_EXCEEDED"]


def test_profit_factor_tiers_and_nonpositive_confidence_bound(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    report["evaluation_stage"] = "CANDIDATE_VALIDATION"
    install_validation_stubs(monkeypatch, pf="1.24")
    decision = assess_scientific_result(
        policy, report, source_authority_verifier=verify_test_attestation
    )
    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == ["PROFIT_FACTOR_FLOOR_NOT_MET"]

    report = report_for(
        policy,
        candidate_value="-0.01",
        baseline_value="0",
    )
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "INSUFFICIENT"
    assert decision["reasons"] == ["BASELINE_SUPERIORITY_NOT_ESTABLISHED"]


def test_undefined_profit_factor_is_insufficient(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    install_validation_stubs(monkeypatch, pf=None)

    decision = assess_scientific_result(
        policy, report, source_authority_verifier=verify_test_attestation
    )

    assert decision["decision"] == "INSUFFICIENT"
    assert decision["reasons"] == ["PROFIT_FACTOR_UNDEFINED"]
    assert decision["promotion_authorized"] is False


@pytest.mark.parametrize(
    ("stage", "pf"),
    [
        ("RESEARCH", "1.10"),
        ("CANDIDATE_VALIDATION", "1.25"),
        ("PREFERRED", "1.50"),
    ],
)
def test_each_profit_factor_tier_boundary_still_requires_all_other_gates(
    stage, pf, monkeypatch
):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    report["evaluation_stage"] = stage
    install_validation_stubs(monkeypatch, pf=pf)
    install_cost_stress_stub(monkeypatch)
    decision = assess_scientific_result(
        policy, report, source_authority_verifier=verify_test_attestation
    )

    assert decision["decision"] == "ACCEPTED"
    assert decision["promotion_authorized"] is False


def test_holm_adjusted_confidence_boundary_is_inclusive(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy, replicates=19)
    assert assess(policy, report, monkeypatch)["decision"] == "ACCEPTED"

    report = report_for(policy, replicates=18)
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "INSUFFICIENT"
    assert decision["reasons"] == ["BASELINE_SUPERIORITY_NOT_ESTABLISHED"]


def test_invalid_fingerprint_and_holdout_reuse_are_rejected(monkeypatch):
    policy = complete_policy(monkeypatch)
    report = report_for(policy)
    report["policy_fingerprint"] = "0" * 64
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == ["POLICY_FINGERPRINT_MISMATCH"]

    report = report_for(policy)
    report["holdout"]["use_count"] = 2
    decision = assess(policy, report, monkeypatch)
    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == ["HOLDOUT_CONTRACT_VIOLATION"]


def test_missing_source_authority_never_accepts(monkeypatch):
    policy = complete_policy(monkeypatch)
    decision = assess_scientific_result(policy, report_for(policy))

    assert decision["decision"] == "INSUFFICIENT"
    assert decision["reasons"] == ["SOURCE_AUTHORITY_NOT_CONFIGURED"]
    assert decision["promotion_authorized"] is False

@pytest.mark.parametrize(
    ("total", "positive", "remaining", "expected"),
    [
        (5, 4, "1", ("PASS", None)),
        (10, 8, "0.01", ("PASS", None)),
        (5, 5, "100", ("PASS", None)),
        (5, 3, "100", ("REJECTED", "PROFITABLE_WINDOW_FLOOR_NOT_MET")),
        (10, 7, "100", ("REJECTED", "PROFITABLE_WINDOW_FLOOR_NOT_MET")),
        (5, 4, "0", ("REJECTED", "LEAVE_BEST_OUT_NET_NOT_POSITIVE")),
        (5, 4, "-1", ("REJECTED", "LEAVE_BEST_OUT_NET_NOT_POSITIVE")),
        (0, 0, "1", ("REJECTED", "WINDOW_STABILITY_COUNTS_INVALID")),
        (5, 6, "1", ("REJECTED", "WINDOW_STABILITY_COUNTS_INVALID")),
        (5, True, "1", ("REJECTED", "WINDOW_STABILITY_COUNTS_INVALID")),
        (5, 4, None, ("INSUFFICIENT", "WINDOW_STABILITY_NET_MISSING")),
    ],
)
def test_b43_window_stability_boundaries(
    total, positive, remaining, expected
):
    from Core.scientific_validation_policy import assess_window_stability

    metrics = {
        "total_windows": total,
        "profitable_windows": positive,
        "net_profit_without_best_window": remaining,
    }

    assert assess_window_stability(metrics) == expected


@pytest.mark.parametrize(
    ("pf", "net", "expected"),
    [
        ("1.00", "0", ("PASS", None)),
        ("1.01", "1", ("PASS", None)),
        ("0.99", "1", ("REJECTED", "STRESS_ACCEPTANCE_FLOOR_NOT_MET")),
        ("1.10", "-0.01", ("REJECTED", "STRESS_NET_NEGATIVE")),
        (None, "0", ("INSUFFICIENT", "STRESS_PROFIT_FACTOR_UNDEFINED")),
        ("1.00", None, ("INSUFFICIENT", "STRESS_NET_MISSING")),
    ],
)
def test_b43_stress_profitability_boundaries(pf, net, expected):
    from Core.scientific_validation_policy import assess_stressed_profitability

    policy = ScientificValidationPolicy(profile=profile())

    evidence = {
        "scenarios": {
            "COMBINED": {
                "profit_factor": pf,
                "net_pnl": net,
            }
        }
    }

    assert assess_stressed_profitability(policy, evidence) == expected


def test_b43_fixed_policy_decisions():
    policy = ScientificValidationPolicy(profile=profile())

    assert policy.baseline_id == "CASH_NO_TRADE"
    assert policy.stress_min_profit_factor == Decimal("1.00")
    assert policy.window_acceptance_rule == (
        "MIN_80_PERCENT_POSITIVE_AND_LEAVE_BEST_OUT_POSITIVE"
    )

    for field in (
        "bootstrap_configuration_freeze",
        "historical_coverage_and_holdout_split",
        "daily_net_return_evidence_binding",
        "scientific_acceptance_enforcement",
        "final_independent_attestation",
    ):
        assert field in policy.pending_decisions


@pytest.mark.parametrize(
    "override",
    [
        {"baseline_id": "ARBITRARY_BENCHMARK"},
        {"stress_min_profit_factor": Decimal("0.90")},
        {"window_acceptance_rule": "ARBITRARY_RULE"},
    ],
)
def test_b43_rejects_unapproved_policy_overrides(override):
    with pytest.raises(PolicyContractError):
        ScientificValidationPolicy(
            profile=profile(), **override
        )


def test_b43_real_policy_cannot_be_approved_prematurely():
    policy = ScientificValidationPolicy(
        profile=profile(),
        bootstrap_block_length=5,
        holdout_start="2026-01-01",
        holdout_end="2026-12-31",
        regime_definition_id="test_regimes_v1",
        source_authority_id="test_source_authority",
    )

    assert len(policy.pending_decisions) == 5
    assert policy.approval_status == "PARTIALLY_APPROVED"

    with pytest.raises(
        PolicyContractError,
        match="Cannot fully approve a policy with unresolved decisions",
    ):
        ScientificValidationPolicy(
            profile=policy.profile,
            bootstrap_block_length=5,
            holdout_start="2026-01-01",
            holdout_end="2026-12-31",
            regime_definition_id="test_regimes_v1",
            source_authority_id="test_source_authority",
            approved_by="test-policy-owner",
            approved_at="2026-12-02",
        )


def test_b43c5_net_economic_viability():
    from decimal import Decimal as D
    from Core.scientific_validation_policy import (
        assess_net_economic_viability,
    )

    # Positive expectancy despite a win rate below 50%.
    metrics = {
        "total_trades": 10,
        "wins": 3,
        "losses": 6,
        "breakeven": 1,
        "winning_trade_pnl": D("900"),
        "losing_trade_pnl": D("600"),
        "net_profit": D("300"),
        "average_net_win": D("300"),
        "average_net_loss": D("100"),
        "net_payoff_ratio": D("3"),
        "net_expectancy_per_trade": D("30"),
        "breakeven_win_rate_nonzero_percent": D("25"),
    }

    assert assess_net_economic_viability(metrics) == ("PASS", None)

    invalid = dict(metrics, net_expectancy_per_trade=D("31"))
    assert assess_net_economic_viability(invalid) == (
        "REJECTED",
        "NET_ECONOMIC_METRIC_MISMATCH:net_expectancy_per_trade",
    )

    invalid = dict(metrics, total_trades=11)
    assert assess_net_economic_viability(invalid) == (
        "REJECTED", "NET_ECONOMIC_COUNTS_MISMATCH",
    )

    invalid = dict(metrics, net_profit=D("301"))
    assert assess_net_economic_viability(invalid) == (
        "REJECTED", "NET_ECONOMIC_PNL_MISMATCH",
    )

    missing = dict(metrics)
    del missing["net_payoff_ratio"]
    assert assess_net_economic_viability(missing) == (
        "INSUFFICIENT", "NET_ECONOMIC_METRICS_INCOMPLETE",
    )

    negative = dict(
        metrics,
        winning_trade_pnl=D("300"),
        net_profit=D("-300"),
        average_net_win=D("100"),
        net_payoff_ratio=D("1"),
        net_expectancy_per_trade=D("-30"),
        breakeven_win_rate_nonzero_percent=D("50"),
    )

    assert assess_net_economic_viability(negative) == (
        "REJECTED", "NET_EXPECTANCY_NOT_POSITIVE",
    )

    flat = dict(
        metrics,
        winning_trade_pnl=D("600"),
        net_profit=D("0"),
        average_net_win=D("200"),
        net_payoff_ratio=D("2"),
        net_expectancy_per_trade=D("0"),
        breakeven_win_rate_nonzero_percent=D(
            "33.33333333333333333333333333"
        ),
    )

    assert assess_net_economic_viability(flat) == (
        "REJECTED", "NET_EXPECTANCY_NOT_POSITIVE",
    )

    assert assess_net_economic_viability(None) == (
        "INSUFFICIENT", "NET_ECONOMIC_METRICS_MISSING",
    )


def test_b43c5_stress_producer_contract():
    from Core.scientific_validation_policy import (
        assess_stressed_profitability,
    )

    policy = ScientificValidationPolicy(profile=profile())

    evidence = {
        "scenarios": {
            "COMBINED": {
                "net_pnl": "100",
                "profit_factor": "1.25",
            }
        }
    }

    assert assess_stressed_profitability(policy, evidence) == (
        "PASS", None,
    )

    evidence["scenarios"]["COMBINED"]["net_pnl"] = "-1"

    assert assess_stressed_profitability(policy, evidence) == (
        "REJECTED", "STRESS_NET_NEGATIVE",
    )


def test_b43c5_scientific_classifier_rejects_tampered_expectancy(
    monkeypatch,
):
    import Core.strategy_evaluation_protocol as protocol

    policy = complete_policy(monkeypatch)
    report = report_for(policy)

    install_validation_stubs(monkeypatch)
    install_cost_stress_stub(monkeypatch)

    robustness = protocol.assess_walk_forward_robustness(
        report["walk_forward_report"]
    )

    robustness["aggregate_metrics"][
        "net_expectancy_per_trade"
    ] += Decimal("1")

    monkeypatch.setattr(
        protocol,
        "assess_walk_forward_robustness",
        lambda report: robustness,
    )

    decision = assess_scientific_result(
        policy,
        report,
        source_authority_verifier=verify_test_attestation,
    )

    assert decision["decision"] == "REJECTED"
    assert decision["reasons"] == [
        "NET_ECONOMIC_METRIC_MISMATCH:net_expectancy_per_trade"
    ]
    assert decision["promotion_authorized"] is False
