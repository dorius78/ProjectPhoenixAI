from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.oos_economic_robustness import EconomicRobustnessError
from Core.oos_economic_robustness import (
    calculate_oos_economic_robustness,
    verify_oos_economic_robustness,
)
from Core.scientific_validation_policy import PolicyProfile, ScientificValidationPolicy


def _policy(account_type="ORDINARY", phase=None):
    profile = PolicyProfile(
        account_type=account_type,
        ftmo_phase=phase,
        broker_id="TEST_BROKER",
        symbol="EURUSD",
        timeframe="H4",
        account_currency="USD",
    )
    return ScientificValidationPolicy(profile=profile)


def _trade_row(index, gross, spread, commission, slippage, financing, net):
    return {
        "trade_index": index,
        "symbol": "EURUSD",
        "status": "VALIDATED",
        "gross_pnl": Decimal(gross),
        "spread_cost": Decimal(spread),
        "commission_cost": Decimal(commission),
        "slippage_cost": Decimal(slippage),
        "financing_cost": Decimal(financing),
        "financing_debits": max(Decimal(financing), 0),
        "financing_credits": max(-Decimal(financing), 0),
        "net_pnl": Decimal(net),
        "account_currency": "USD",
        "provenance": {
            "financing_components": {"debits": str(max(Decimal(financing), 0)), "credits": str(max(-Decimal(financing), 0))},
            "financing_0": {"verified": True, "source": "synthetic", "reference": "fixture-posting", "account_amount": str(financing)},
            "source_evidence_review": {
                "status": "REVIEWED_OFFLINE_NOT_AUTHORIZED",
                "model_eligible": False,
            }
        },
        "reasons": [],
    }


def _window(cycle, initial_capital, row, close_at):
    ending = initial_capital + row["net_pnl"]
    start = {
        "sequence": 0,
        "timestamp": (close_at - timedelta(hours=1)).isoformat(),
        "observation": "BACKTEST_START",
        "closed_trade_count": 0,
        "realized_balance": initial_capital,
        "unrealized_net_pnl": Decimal("0"),
        "equity": initial_capital,
    }
    close = {
        "sequence": 1,
        "timestamp": close_at.isoformat(),
        "observation": "TRADE_CLOSE",
        "closed_trade_count": 1,
        "realized_balance": ending,
        "unrealized_net_pnl": Decimal("0"),
        "equity": ending,
    }
    result = {
        "quantitative_status": "COMPLETED",
        "quantitative_reason": "ALL_TRADES_CLOSED",
        "total_trades": 1,
        "monetary_balance": ending,
        "execution_authorized": False,
        "promotion_authorized": False,
        "economic_validation": {
            "status": "VALIDATED",
            "account_currency": "USD",
            "cost_ledger": [row],
        },
        "mark_to_market": {
            "status": "VALIDATED",
            "drawdown_basis": "observed_bar_close_and_utc_day_open",
            "equity_curve": [start, close],
        },
    }
    return {
        "cycle": cycle,
        "initial_capital": initial_capital,
        "selection_cutoff": f"2025-12-{cycle:02d}T00:00:00+00:00",
        "evaluation_start": f"2026-01-{cycle:02d}T00:00:00+00:00",
        "evaluation_end": close_at.isoformat(),
        "integrity_valid": True,
        "result": result,
    }


def _walk_forward(rows=None, initial_capital=Decimal("1000")):
    rows = rows or [
        _trade_row(0, "20", "2", "1", "1", "-2", "18"),
        _trade_row(0, "-10", "2", "1", "1", "0", "-14"),
    ]
    windows = []
    balance = initial_capital
    for cycle, row in enumerate(rows, start=1):
        closed_at = datetime(2026, 1, 1, 12, tzinfo=timezone.utc) + timedelta(days=cycle)
        windows.append(_window(cycle, balance, row, closed_at))
        balance += row["net_pnl"]
    return {
        "evaluation_mode": "WALK_FORWARD",
        "status": "COMPLETED",
        "symbol": "EURUSD",
        "account_currency": "USD",
        "initial_capital": initial_capital,
        "windows": windows,
    }


def _install_structural_validators(monkeypatch):
    from Core.strategy_validator import StrategyValidator
    import Core.strategy_evaluation_protocol as protocol

    monkeypatch.setattr(
        StrategyValidator,
        "verify_quantitative_integrity",
        lambda self, result: {"valid": True, "promotion_authorized": False},
    )
    monkeypatch.setattr(
        protocol,
        "assess_walk_forward_robustness",
        lambda report: {"total_windows": len(report["windows"])},
    )


def _build(monkeypatch, report=None, policy=None, **kwargs):
    _install_structural_validators(monkeypatch)
    return calculate_oos_economic_robustness(
        policy or _policy(),
        report or _walk_forward(),
        evidence_origin=kwargs.get("evidence_origin", "SYNTHETIC"),
        source_authority_verified=kwargs.get("source_authority_verified", False),
    )


def test_cost_and_slippage_scenarios_recalculate_from_base_without_double_count(
    monkeypatch,
):
    report = _walk_forward(initial_capital=Decimal("10000"))
    policy = _policy()
    stress = _build(monkeypatch, report, policy)

    assert stress["status"] == "ACCOUNTING_STRESS_RECALCULATED"
    assert stress["execution_simulation_performed"] is False
    assert stress["promotion_authorized"] is False
    assert stress["source_authority_verified"] is False
    assert stress["financing_credit_treatment_approved"] is True
    assert set(stress["scenarios"]) == {
        "BASELINE",
        "COSTS_1_5X",
        "SLIPPAGE_2X",
        "COMBINED",
    }
    base = stress["scenarios"]["BASELINE"]["trade_evidence"][0]
    cost_only = stress["scenarios"]["COSTS_1_5X"]["trade_evidence"][0]
    slippage_only = stress["scenarios"]["SLIPPAGE_2X"]["trade_evidence"][0]
    combined = stress["scenarios"]["COMBINED"]["trade_evidence"][0]
    assert base["stressed_net_pnl"] == "18"
    assert cost_only["stressed_net_pnl"] == "14.5"
    assert slippage_only["stressed_net_pnl"] == "17"
    assert combined["stressed_spread_cost"] == "3"
    assert combined["stressed_commission_cost"] == "1.5"
    assert combined["stressed_slippage_cost"] == "2"
    assert combined["stressed_financing_cost"] == "0"
    assert combined["stressed_net_pnl"] == "13.5"
    assert Decimal(base["stressed_net_pnl"]) - Decimal(
        combined["stressed_net_pnl"]
    ) == Decimal("4.5")
    assert stress["scenarios"]["COMBINED"]["profit_factor"] != stress[
        "scenarios"
    ]["BASELINE"]["profit_factor"]
    assert stress["scenarios"]["COMBINED"]["risk_assessment"]["status"] == "INSUFFICIENT"
    assert verify_oos_economic_robustness(
        policy,
        report,
        stress,
        source_authority_verified=False,
    ) is None


def test_rejects_base_ledger_with_double_counted_or_unreconciled_costs(monkeypatch):
    report = _walk_forward()
    report["windows"][0]["result"]["economic_validation"]["cost_ledger"][0][
        "net_pnl"
    ] = Decimal("17")
    with pytest.raises(EconomicRobustnessError, match="base ledger does not reconcile"):
        _build(monkeypatch, report)


def test_economic_fingerprint_detects_tampering_even_if_hash_is_recomputed(
    monkeypatch,
):
    report = _walk_forward()
    policy = _policy()
    stress = _build(monkeypatch, report, policy)
    altered = deepcopy(stress)
    altered["scenarios"]["COMBINED"]["trade_evidence"][0][
        "stressed_net_pnl"
    ] = "999"
    assert verify_oos_economic_robustness(
        policy,
        report,
        altered,
        source_authority_verified=False,
    ) == "COST_STRESS_FINGERPRINT_MISMATCH"

    altered["fingerprint"] = "0" * 64
    from Core.oos_economic_robustness import _fingerprint

    altered["fingerprint"] = _fingerprint(
        {key: value for key, value in altered.items() if key != "fingerprint"}
    )
    assert verify_oos_economic_robustness(
        policy,
        report,
        altered,
        source_authority_verified=False,
    ) == "COST_STRESS_RECALCULATION_MISMATCH"


@pytest.mark.parametrize(
    ("gross", "expected_status", "expected_reason"),
    [
        ("-80", "INSUFFICIENT", "FULL_EXECUTION_AND_INTRATRADE_RISK_NOT_SIMULATED"),
        ("-81", "REJECTED", "ORDINARY_MAX_DRAWDOWN_EXCEEDED"),
    ],
)
def test_ordinary_drawdown_boundary_is_inclusive_and_excess_rejects(
    monkeypatch, gross, expected_status, expected_reason
):
    from Config import settings

    monkeypatch.setattr(settings, "MAX_RISK", 100.0)
    monkeypatch.setattr(settings, "MAX_DAILY_LOSS_PERCENT", 100.0)
    monkeypatch.setattr(settings, "MAX_CONSECUTIVE_LOSSES", 100)
    row = _trade_row(0, gross, "0", "0", "0", "0", gross)
    report = _walk_forward([row, _trade_row(0, "1", "0", "0", "0", "0", "1")])
    policy = _policy()
    stress = _build(monkeypatch, report, policy)

    risk = stress["scenarios"]["COMBINED"]["risk_assessment"]
    assert risk["status"] == expected_status
    if expected_status == "INSUFFICIENT":
        assert expected_reason in risk["reasons"]
        assert "ORDINARY_MAX_DRAWDOWN_EXCEEDED" not in risk["reasons"]
        assert Decimal(
            stress["scenarios"]["COMBINED"][
                "max_closed_trade_drawdown_percent"
            ]
        ) == Decimal("8")
    else:
        assert expected_reason in risk["reasons"]


def test_ftmo_daily_limit_uses_existing_model_and_80_percent_buffer(monkeypatch):
    from Config import settings

    monkeypatch.setattr(settings, "MAX_DAILY_LOSS_PERCENT", 100.0)
    policy = _policy("FTMO_2_STEP", "CHALLENGE")
    stress = _build(
        monkeypatch,
        report=_walk_forward(
            [
                _trade_row(0, "-40", "0", "0", "0", "0", "-40"),
                _trade_row(0, "1", "0", "0", "0", "0", "1"),
            ]
        ),
        policy=policy,
    )
    risk = stress["scenarios"]["COMBINED"]["risk_assessment"]

    assert risk["status"] == "INSUFFICIENT"
    assert Decimal(risk["ftmo_daily_limit_utilization_percent"]) == Decimal("80")
    assert risk["ftmo_buffer_percent"] == "80"
    assert risk["ftmo_buffer_recalculated"] is True

    over = _build(
        monkeypatch,
        report=_walk_forward(
            [
                _trade_row(0, "-40.5", "0", "0", "0", "0", "-40.5"),
                _trade_row(0, "1", "0", "0", "0", "0", "1"),
            ]
        ),
        policy=policy,
    )["scenarios"]["COMBINED"]["risk_assessment"]
    assert over["status"] == "REJECTED"
    assert Decimal(over["ftmo_daily_limit_utilization_percent"]) == Decimal("81")
    assert "FTMO_80_PERCENT_BUFFER_EXCEEDED" in over["reasons"]


@pytest.mark.parametrize(
    ("daily_loss", "breached"),
    [("-29.99", False), ("-30", True), ("-30.01", True)],
)
def test_phoenix_daily_loss_boundary_uses_existing_limit(
    monkeypatch, daily_loss, breached
):
    from Config import settings

    monkeypatch.setattr(settings, "MAX_RISK", 100.0)
    monkeypatch.setattr(settings, "MAX_DAILY_LOSS_PERCENT", 3.0)
    monkeypatch.setattr(settings, "MAX_CONSECUTIVE_LOSSES", 100)
    rows = [
        _trade_row(0, daily_loss, "0", "0", "0", "0", daily_loss),
        _trade_row(0, "1", "0", "0", "0", "0", "1"),
    ]
    risk = _build(monkeypatch, _walk_forward(rows))["scenarios"]["COMBINED"][
        "risk_assessment"
    ]

    assert ("PHOENIX_MAX_DAILY_LOSS_EXCEEDED" in risk["reasons"]) is breached
    assert risk["status"] == ("REJECTED" if breached else "INSUFFICIENT")


@pytest.mark.parametrize(("trade_count", "breached"), [(3, False), (4, True)])
def test_phoenix_consecutive_loss_guard_is_recalculated(
    monkeypatch, trade_count, breached
):
    from Config import settings

    monkeypatch.setattr(settings, "MAX_RISK", 100.0)
    monkeypatch.setattr(settings, "MAX_DAILY_LOSS_PERCENT", 100.0)
    monkeypatch.setattr(settings, "MAX_CONSECUTIVE_LOSSES", 4)
    rows = [
        _trade_row(index, "-10", "0", "0", "0", "0", "-10")
        for index in range(trade_count)
    ]
    for row in rows:
        row["trade_index"] = 0
    risk = _build(monkeypatch, _walk_forward(rows))["scenarios"]["COMBINED"][
        "risk_assessment"
    ]

    assert risk["status"] == ("REJECTED" if breached else "INSUFFICIENT")
    assert (
        "PHOENIX_MAX_CONSECUTIVE_LOSSES_EXCEEDED" in risk["reasons"]
    ) is breached


def test_unauthenticated_and_synthetic_evidence_stays_nonpromotable(monkeypatch):
    stress = _build(
        monkeypatch,
        report=_walk_forward(initial_capital=Decimal("10000")),
        evidence_origin="SYNTHETIC",
        source_authority_verified=True,
    )

    assert stress["evidence_origin"] == "SYNTHETIC"
    assert stress["promotion_authorized"] is False
    assert stress["source_authority_verified"] is True
    assert stress["risk_assessment"]["status"] == "INSUFFICIENT"


@pytest.mark.parametrize("debit, credit", [("7", "5"), ("5", "7"), ("5", "5"), ("0", "7"), ("7", "0"), ("0", "0")])
def test_financing_split_v2_from_verified_postings(monkeypatch, debit, credit):
    from dataclasses import replace
    from Core.economic_model import EconomicModelV1
    from Tests.test_economic_model import CLOSE, _full_costs, _money, _rate_map, _terms, _trade

    d, c = Decimal(debit), Decimal(credit)
    costs = replace(_full_costs(), financing=(
        _money(str(d), "USD", CLOSE, "debit"), _money(str(-c), "USD", CLOSE, "credit")
    ))
    evaluation = EconomicModelV1().evaluate(_trade(), _terms(), costs, _rate_map())
    assert evaluation.validation_status == "VALIDATED"
    assert (evaluation.financing_debits_account_currency, evaluation.financing_credits_account_currency,
            evaluation.financing_cost_account_currency) == (d, c, d - c)
    row = _trade_row(0, "20", "2", "1", "1", str(d - c), str(16 - d + c))
    row.update(financing_debits=d, financing_credits=c, provenance=evaluation.provenance)
    report = _build(monkeypatch, _walk_forward([row, _trade_row(0, "-1", "0", "0", "0", "0", "-1")]))
    for scenario, scale, keep in [("BASELINE", "1", True), ("SLIPPAGE_2X", "1", True),
                                 ("COSTS_1_5X", "1.5", False), ("COMBINED", "1.5", False)]:
        evidence = report["scenarios"][scenario]["trade_evidence"][0]
        assert Decimal(evidence["stressed_financing_debits"]) == d * Decimal(scale)
        assert Decimal(evidence["stressed_financing_credits"]) == (c if keep else 0)
        assert Decimal(evidence["stressed_financing_cost"]) == d * Decimal(scale) - (c if keep else 0)


@pytest.mark.parametrize("fault", ["debit_missing", "credit_missing", "negative", "nan", "net", "proof", "missing_proof"])
def test_split_invalid_in_validator_and_stress(monkeypatch, fault):
    from Tests.test_strategy_validator import valid_result, valid_criteria
    from Tests.strategy_validation_fixtures import approved_policy
    from Core.strategy_validator import StrategyValidator

    def corrupt(row):
        if fault == "debit_missing":
            del row["financing_debits"]
        elif fault == "credit_missing":
            del row["financing_credits"]
        elif fault == "negative":
            row["financing_debits"] = "-1"
        elif fault == "nan":
            row["financing_credits"] = "NaN"
        elif fault == "net":
            row["financing_credits"] = row["financing_debits"] = 20
        elif fault == "proof":
            row["provenance"]["financing_components"]["credits"] = 99
        else:
            del row["provenance"]["financing_components"]

    report = _walk_forward()
    corrupt(report["windows"][0]["result"]["economic_validation"]["cost_ledger"][0])
    with pytest.raises(EconomicRobustnessError):
        _build(monkeypatch, report)
    result = valid_result()
    corrupt(result["economic_validation"]["cost_ledger"][0])
    criteria = valid_criteria()
    assert StrategyValidator(approved_policy(criteria)).validate(result, criteria)["valid"] is False


def test_v1_evidence_is_never_reinterpreted_as_v2(monkeypatch):
    report = _walk_forward()
    policy = _policy()
    evidence = _build(monkeypatch, report, policy)
    assert evidence["schema_version"] == 2
    evidence.update(schema_version=1, protocol_id="PHX_OOS_ACCOUNTING_COST_STRESS_V1")
    assert verify_oos_economic_robustness(policy, report, evidence, source_authority_verified=False) == "COST_STRESS_PROTOCOL_MISMATCH"


def test_financing_postings_independent_reconciliation():
    from copy import deepcopy
    from decimal import Decimal
    import pytest
    from Core.economic_model import EconomicModelV1

    row = {
        "financing_debits": "10",
        "financing_credits": "8",
        "financing_cost": "2",
        "provenance": {
            "financing_components": {
                "debits": "10", "credits": "8"
            },
            "financing_0": {
                "verified": True,
                "source": "synthetic",
                "reference": "debit-1",
                "account_amount": "10",
            },
            "financing_1": {
                "verified": True,
                "source": "synthetic",
                "reference": "credit-1",
                "account_amount": "-8",
            },
        },
    }

    assert EconomicModelV1.financing_components(row) == (
        Decimal("10"), Decimal("8")
    )

    altered = deepcopy(row)
    altered["financing_debits"] = "2"
    altered["financing_credits"] = "0"
    altered["provenance"]["financing_components"] = {
        "debits": "2", "credits": "0"
    }

    with pytest.raises(ValueError):
        EconomicModelV1.financing_components(altered)

    for fault in ("missing", "duplicate", "nan", "wrong"):
        altered = deepcopy(row)
        posting = altered["provenance"]["financing_1"]

        if fault == "missing":
            del posting["account_amount"]
        elif fault == "duplicate":
            posting["reference"] = "debit-1"
        elif fault == "nan":
            posting["account_amount"] = "NaN"
        else:
            posting["account_amount"] = "-7"

        with pytest.raises(ValueError):
            EconomicModelV1.financing_components(altered)
