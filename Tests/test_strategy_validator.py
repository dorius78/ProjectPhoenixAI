from Core.strategy_validator import StrategyValidator
from Tests.strategy_validation_fixtures import add_validation_context, approved_policy


def valid_result():
    return add_validation_context({
        "net_profit": 500,
        "roi": 5.0,
        "win_rate": 60.0,
        "profit_factor": 1.5,
        "max_drawdown": 200,
        "total_trades": 50
    })


def valid_criteria():
    return {
        "min_net_profit": 100,
        "min_win_rate": 50,
        "min_profit_factor": 1.2,
        "max_drawdown": 500,
        "min_trades": 30
    }


def test_strategy_validator_accepts_valid_result():
    criteria = valid_criteria()
    result = StrategyValidator(approved_policy(criteria)).validate(valid_result(), criteria)

    assert result["valid"] is True
    assert result["decision"] == "VALID"
    assert result["reasons"] == []


def test_strategy_validator_rejects_low_profit():
    policy_criteria = valid_criteria()
    criteria = valid_criteria()
    criteria["min_net_profit"] = 1000

    result = StrategyValidator(approved_policy(policy_criteria)).validate(valid_result(), criteria)

    assert result["valid"] is False
    assert result["decision"] == "INVALID"
    assert any("net_profit insufficiente" in reason for reason in result["reasons"])
    assert any("diversa dalla policy" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_incomplete_criteria():
    criteria = valid_criteria()
    del criteria["min_win_rate"]

    result = StrategyValidator(approved_policy(valid_criteria())).validate(valid_result(), criteria)

    assert result["valid"] is False
    assert result["decision"] == "INVALID"
    assert "Criterio obbligatorio mancante: min_win_rate." in result["reasons"]


def test_strategy_validator_rejects_missing_result_metric():
    result = StrategyValidator().validate(
        add_validation_context({"net_profit": 500}),
        valid_criteria(),
    )

    assert result["valid"] is False
    assert any("win_rate" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_non_finite_values():
    result_data = valid_result()
    result_data["profit_factor"] = float("nan")

    result = StrategyValidator(approved_policy(valid_criteria())).validate(result_data, valid_criteria())

    assert result["valid"] is False
    assert any("profit_factor" in reason and "non valido" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_invalid_threshold_domains():
    criteria = valid_criteria()
    criteria["min_trades"] = 1.5

    result = StrategyValidator(approved_policy(criteria)).validate(valid_result(), criteria)

    assert result["valid"] is False
    assert any("interi validi" in reason for reason in result["reasons"])


def test_strategy_validator_requires_percentage_win_rate_units():
    result_data = valid_result()
    result_data["win_rate"] = 101

    result = StrategyValidator(approved_policy(valid_criteria())).validate(result_data, valid_criteria())

    assert result["valid"] is False
    assert any("percentuale tra 0 e 100" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_invalid_result():
    result = StrategyValidator(approved_policy(valid_criteria())).validate(None, valid_criteria())

    assert result["valid"] is False
    assert result["decision"] == "INVALID"
    assert result["reasons"]


def test_strategy_validator_blocks_when_no_approved_policy_exists():
    criteria = valid_criteria()

    result = StrategyValidator(approved_policy=None).validate(valid_result(), criteria)

    assert result["valid"] is False
    assert any("Politica OOS economica non approvata" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_missing_or_mismatched_evaluation_context():
    criteria = valid_criteria()
    policy = approved_policy(criteria)
    result_data = valid_result()
    result_data["validation_context"]["costs_included"] = False

    result = StrategyValidator(policy).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("Contesto OOS non corrispondente" in reason for reason in result["reasons"])


def test_strategy_validator_requires_matching_drawdown_units():
    criteria = valid_criteria()
    policy = approved_policy(criteria)
    result_data = valid_result()
    result_data["max_drawdown_unit"] = "percent"

    result = StrategyValidator(policy).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("Unità max_drawdown" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_declared_cost_context_without_applied_ledger():
    criteria = valid_criteria()
    result_data = valid_result()
    result_data["economic_validation"] = {
        "status": "NOT_VALIDATED",
        "pnl_basis": "gross_price_move_before_costs",
        "costs_applied": False,
        "slippage_applied": False,
        "cost_ledger": [],
    }

    result = StrategyValidator(approved_policy(criteria)).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("non validato dopo i costi" in reason for reason in result["reasons"])
    assert any("Registro costi per trade" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_cost_ledger_not_reconciling_to_net_profit():
    criteria = valid_criteria()
    result_data = valid_result()
    result_data["economic_validation"]["cost_ledger"][0]["net_pnl"] += 1

    result = StrategyValidator(approved_policy(criteria)).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("non valido o non riconciliato" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_cost_ledger_not_reconciling_to_gross_metrics():
    criteria = valid_criteria()
    result_data = valid_result()
    result_data["economic_validation"]["cost_ledger"][0]["gross_pnl"] += 1

    result = StrategyValidator(approved_policy(criteria)).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("non valido o non riconciliato" in reason for reason in result["reasons"])


def _validate_financing(financing, *, evidence=None):
    criteria = valid_criteria()
    result_data = valid_result()
    row = result_data["economic_validation"]["cost_ledger"][0]
    row["financing_debits"] = max(financing, 0)
    row["financing_credits"] = max(-financing, 0)
    row["provenance"]["financing_components"] = {"debits": row["financing_debits"], "credits": row["financing_credits"]}
    row["financing_cost"] = financing
    row["net_pnl"] = row["gross_pnl"] - sum(
        row[key]
        for key in (
            "spread_cost", "commission_cost", "slippage_cost", "financing_cost"
        )
    )
    result_data["net_profit"] = sum(
        item["net_pnl"]
        for item in result_data["economic_validation"]["cost_ledger"]
    )
    if evidence is not None:
        row["provenance"]["financing_0"] = {**evidence, "account_amount": str(financing)}
    elif financing < 0:
        row["provenance"].pop("financing_0", None)
    else:
        row["provenance"]["financing_0"]["account_amount"] = str(financing)
    return StrategyValidator(approved_policy(criteria)).validate(result_data, criteria)


def test_strategy_validator_accepts_positive_financing_debit():
    result = _validate_financing(2.0)

    assert result["valid"] is True


def test_strategy_validator_accepts_zero_financing():
    result = _validate_financing(0.0)

    assert result["valid"] is True


def test_strategy_validator_accepts_documented_negative_financing_credit():
    result = _validate_financing(
        -2.0,
        evidence={
            "verified": True,
            "source": "synthetic verified fixture",
            "reference": "financing-credit-1",
        },
    )

    assert result["valid"] is True


def test_strategy_validator_rejects_undocumented_negative_financing_credit():
    result = _validate_financing(-2.0)

    assert result["valid"] is False
    assert any("Registro costi non valido" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_unverified_negative_financing_credit():
    result = _validate_financing(
        -2.0,
        evidence={
            "verified": False,
            "source": "synthetic fixture",
            "reference": "unverified-credit",
        },
    )

    assert result["valid"] is False
    assert any("Registro costi non valido" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_negative_non_financing_costs():
    for field in ("commission_cost", "spread_cost", "slippage_cost"):
        criteria = valid_criteria()
        result_data = valid_result()
        row = result_data["economic_validation"]["cost_ledger"][0]
        row[field] = -1.0
        row["net_pnl"] = row["gross_pnl"] - sum(
            row[key]
            for key in (
                "spread_cost", "commission_cost", "slippage_cost", "financing_cost"
            )
        )
        result_data["net_profit"] = sum(
            item["net_pnl"]
            for item in result_data["economic_validation"]["cost_ledger"]
        )

        result = StrategyValidator(approved_policy(criteria)).validate(
            result_data, criteria
        )

        assert result["valid"] is False
        assert any("Registro costi non valido" in reason for reason in result["reasons"])


def test_strategy_validator_rejects_non_reconciling_financing_credit():
    criteria = valid_criteria()
    result_data = valid_result()
    row = result_data["economic_validation"]["cost_ledger"][0]
    row["financing_cost"] = -2.0
    row["provenance"]["financing_0"] = {
        "verified": True,
        "source": "synthetic verified fixture",
        "reference": "financing-credit-1",
    }
    row["net_pnl"] -= 1.0

    result = StrategyValidator(approved_policy(criteria)).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("non valido o non riconciliato" in reason for reason in result["reasons"])


def test_strategy_validator_still_blocks_when_oos_policy_is_absent():
    criteria = valid_criteria()
    result_data = valid_result()
    row = result_data["economic_validation"]["cost_ledger"][0]
    row["financing_cost"] = -2.0
    row["net_pnl"] += 2.0
    result_data["net_profit"] += 2.0
    row["provenance"]["financing_0"] = {
        "verified": True,
        "source": "synthetic verified fixture",
        "reference": "financing-credit-1",
    }

    result = StrategyValidator(approved_policy=None).validate(result_data, criteria)

    assert result["valid"] is False
    assert any("Politica OOS economica non approvata" in reason for reason in result["reasons"])
