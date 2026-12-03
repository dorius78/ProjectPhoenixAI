from copy import deepcopy


VALID_CONTEXT = {
    "evaluation_mode": "OUT_OF_SAMPLE",
    "selection_cutoff": "2025-12-31",
    "evaluation_start": "2026-01-01",
    "evaluation_end": "2026-06-30",
    "costs_included": True,
    "cost_model": "test_commission_v1",
    "slippage_included": True,
    "slippage_model": "test_slippage_v1",
    "baseline": "buy_and_hold",
    "max_drawdown_unit": "account_currency",
}


def add_validation_context(result):
    trade_count = int(result.get("total_trades", 1))
    per_trade_net = float(result.get("net_profit", 0.0)) / trade_count
    def evidence(reference):
        return {
            "verified": True,
            "source": "synthetic verified fixture",
            "reference": reference,
        }

    return {
        **result,
        "gross_profit": result.get("gross_profit", result.get("net_profit", 0.0)),
        "gross_loss": result.get("gross_loss", 0.0),
        "max_drawdown_unit": VALID_CONTEXT["max_drawdown_unit"],
        "validation_context": deepcopy(VALID_CONTEXT),
        # Explicit synthetic evidence for validator tests only.
        "economic_validation": {
            "status": "VALIDATED",
            "pnl_basis": "net_after_costs_and_slippage",
            "costs_applied": True,
            "slippage_applied": True,
            "cost_model": VALID_CONTEXT["cost_model"],
            "slippage_model": VALID_CONTEXT["slippage_model"],
            "cost_ledger": [
                {
                    "status": "VALIDATED",
                    "gross_pnl": per_trade_net,
                    "spread_cost": 0.0,
                    "commission_cost": 0.0,
                    "slippage_cost": 0.0,
                    "financing_cost": 0.0,
                    "financing_debits": 0,
                    "financing_credits": 0,
                    "net_pnl": per_trade_net,
                    "provenance": {
                        "spread_entry": evidence("spread-entry"),
                        "spread_exit": evidence("spread-exit"),
                        "commission_0": evidence("commission-entry"),
                        "commission_1": evidence("commission-exit"),
                        "slippage_entry": evidence("slippage-entry"),
                        "slippage_exit": evidence("slippage-exit"),
                        "financing_components": {"debits": "0", "credits": "0"},
                        "financing_0": {**evidence("financing-posting"), "account_amount": "0"},
                    },
                }
                for _ in range(trade_count)
            ],
        },
    }


def approved_policy(criteria):
    return {
        "policy_id": "unit-test-oos-v1",
        "criteria": deepcopy(criteria),
        "context": deepcopy(VALID_CONTEXT),
    }
