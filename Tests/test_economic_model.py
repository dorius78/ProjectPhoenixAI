from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.economic_model import (
    CurrencyConversion,
    EconomicModelV1,
    EconomicTrade,
    Evidence,
    InstrumentTerms,
    MoneyObservation,
    PriceObservation,
    TradeCosts,
)


OPEN = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
CLOSE = datetime(2026, 1, 6, 17, 0, tzinfo=timezone.utc)


def proof(at, *, verified=True, source="synthetic fixture", reference="fixture-1"):
    return Evidence(
        source=source,
        reference=reference,
        verified=verified,
        valid_from=at,
        valid_until=at,
    )


def _trade(**changes):
    values = {
        "symbol": "TEST",
        "side": "BUY",
        "entry_price": "100",
        "exit_price": "102",
        "quantity": "2",
        "quantity_unit": "lots",
        "opened_at": OPEN,
        "closed_at": CLOSE,
        "price_basis": "MID",
    }
    values.update(changes)
    return EconomicTrade(**values)


def _terms(**changes):
    values = {
        "symbol": "TEST",
        "quantity_unit": "lots",
        # 10 EUR for each 1.0 price move and one lot.
        "price_value_per_quantity": "10",
        "profit_currency": "EUR",
        "account_currency": "USD",
        "evidence": Evidence(
            source="synthetic fixture",
            reference="contract-terms-fixture",
            verified=True,
            valid_from=OPEN,
            valid_until=CLOSE,
        ),
    }
    values.update(changes)
    return InstrumentTerms(**values)


def _price(value, at, reference):
    return PriceObservation(value, at, proof(at, reference=reference))


def _money(value, currency, at, reference):
    return MoneyObservation(value, currency, at, proof(at, reference=reference))


def _full_costs():
    return TradeCosts(
        spread_entry=_price("0.2", OPEN, "spread-open"),
        spread_exit=_price("0.4", CLOSE, "spread-close"),
        slippage_entry=_price("0.05", OPEN, "slippage-open"),
        slippage_exit=_price("0.15", CLOSE, "slippage-close"),
        commission_entry=_money("2", "EUR", OPEN, "commission-open"),
        commission_exit=_money("3", "USD", CLOSE, "commission-close"),
        financing=(
            _money("-0.5", "EUR", CLOSE, "financing-credit"),
        ),
    )


def _rate_map():
    """V1 keys rates by currency pair and timestamp to forbid stale reuse."""
    return {
        ("EUR", "USD", OPEN): CurrencyConversion(
            "EUR", "USD", "1.0", proof(OPEN, reference="eur-usd-open")
        ),
        ("EUR", "USD", CLOSE): CurrencyConversion(
            "EUR", "USD", "1.1", proof(CLOSE, reference="eur-usd-close")
        ),
    }


def test_buy_evaluation_applies_each_cost_and_time_specific_conversion():
    result = EconomicModelV1().evaluate(
        _trade(), _terms(), _full_costs(), _rate_map()
    )

    assert result.validation_status == "VALIDATED"
    assert result.arithmetic_price_pnl == Decimal("4")
    assert result.arithmetic_pnl_unit == "price_unit*lots"
    assert result.gross_pnl_profit_currency == Decimal("40")
    assert result.gross_pnl_account_currency == Decimal("44.0")
    assert result.spread_cost_account_currency == Decimal("6.40")
    assert result.slippage_cost_account_currency == Decimal("4.30")
    assert result.commission_cost_account_currency == Decimal("5.0")
    assert result.financing_cost_account_currency == Decimal("-0.55")
    assert result.net_pnl_account_currency == Decimal("28.85")
    assert result.gross_pnl_verified is True
    assert result.costs_verified is True
    assert result.net_pnl_verified is True
    assert result.provenance["instrument_terms"]["reference"] == "contract-terms-fixture"
    assert result.provenance["spread_entry"]["source"] == "synthetic fixture"
    assert result.to_dict()["net_pnl_account_currency"] == "28.850"


def test_sell_price_arithmetic_has_correct_sign_and_unit():
    result = EconomicModelV1().evaluate(
        _trade(side="SELL", entry_price="102", exit_price="100"),
        _terms(account_currency="EUR"),
    )

    assert result.arithmetic_price_pnl == Decimal("4")
    assert result.gross_pnl_profit_currency == Decimal("40")
    assert result.gross_pnl_account_currency == Decimal("40")
    assert result.validation_status == "NOT_VALIDATED"
    assert result.net_pnl_account_currency is None


def test_losing_sell_has_negative_arithmetic_and_gross_pnl():
    result = EconomicModelV1().evaluate(
        _trade(side="SELL", entry_price="100", exit_price="102"),
        _terms(account_currency="EUR"),
    )

    assert result.arithmetic_price_pnl == Decimal("-4")
    assert result.gross_pnl_profit_currency == Decimal("-40")
    assert result.gross_pnl_account_currency == Decimal("-40")


def test_missing_terms_and_costs_never_become_monetary_zeroes():
    result = EconomicModelV1().evaluate(_trade())

    assert result.validation_status == "NOT_VALIDATED"
    assert result.arithmetic_price_pnl == Decimal("4")
    assert result.gross_pnl_profit_currency is None
    assert result.gross_pnl_account_currency is None
    assert result.spread_cost_account_currency is None
    assert result.commission_cost_account_currency is None
    assert result.slippage_cost_account_currency is None
    assert result.financing_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert result.gross_pnl_verified is False
    assert result.costs_verified is False


def test_verified_gross_can_be_reported_without_fabricating_missing_costs():
    result = EconomicModelV1().evaluate(
        _trade(), _terms(account_currency="EUR")
    )

    assert result.gross_pnl_verified is True
    assert result.gross_pnl_profit_currency == Decimal("40")
    assert result.gross_pnl_account_currency == Decimal("40")
    assert result.spread_cost_account_currency is None
    assert result.commission_cost_account_currency is None
    assert result.slippage_cost_account_currency is None
    assert result.financing_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert result.validation_status == "NOT_VALIDATED"


def test_non_account_currency_requires_explicit_timestamped_fx_conversion():
    rates = {
        ("EUR", "USD", OPEN): CurrencyConversion(
            "EUR", "USD", "1.0", proof(OPEN)
        )
    }
    result = EconomicModelV1().evaluate(_trade(), _terms(), _full_costs(), rates)

    assert result.gross_pnl_profit_currency == Decimal("40")
    assert result.gross_pnl_account_currency is None
    assert result.spread_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert result.validation_status == "NOT_VALIDATED"


@pytest.mark.parametrize(
    ("changes", "expected_reason"),
    [
        ({"entry_price": float("nan")}, "entry price"),
        ({"exit_price": float("inf")}, "exit price"),
        ({"quantity": 0}, "quantity"),
        ({"quantity": True}, "quantity"),
        ({"side": "HOLD"}, "side"),
        ({"opened_at": datetime(2026, 1, 5, 9)}, "timezone-aware"),
        ({"closed_at": OPEN - timedelta(seconds=1)}, "precedes"),
    ],
)
def test_invalid_trade_values_fail_closed(changes, expected_reason):
    result = EconomicModelV1().evaluate(_trade(**changes), _terms())

    assert result.validation_status == "NOT_VALIDATED"
    assert result.net_pnl_account_currency is None
    assert any(expected_reason in reason for reason in result.reasons)


def test_unverified_or_non_historical_instrument_terms_are_rejected():
    terms = _terms(
        evidence=replace(_terms().evidence, verified=False)
    )
    result = EconomicModelV1().evaluate(_trade(), terms)

    assert result.validation_status == "NOT_VALIDATED"
    assert result.profit_currency is None
    assert result.account_currency is None
    assert result.gross_pnl_profit_currency is None
    assert result.gross_pnl_account_currency is None
    assert any("not verified" in reason for reason in result.reasons)


def test_terms_outside_trade_period_are_rejected():
    terms = _terms(
        evidence=Evidence(
            source="synthetic fixture",
            reference="current-only-terms",
            verified=True,
            valid_from=CLOSE + timedelta(seconds=1),
            valid_until=CLOSE + timedelta(days=1),
        )
    )
    result = EconomicModelV1().evaluate(_trade(), terms)

    assert result.gross_pnl_profit_currency is None
    assert any("does not cover" in reason for reason in result.reasons)


def test_negative_spread_and_commission_are_rejected_not_clamped_to_zero():
    costs = replace(
        _full_costs(),
        spread_entry=_price("-0.1", OPEN, "invalid-spread"),
        commission_entry=_money("-1", "EUR", OPEN, "invalid-commission"),
    )
    result = EconomicModelV1().evaluate(_trade(), _terms(), costs, _rate_map())

    assert result.validation_status == "NOT_VALIDATED"
    assert result.spread_cost_account_currency is None
    assert result.commission_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("spread entry value" in reason for reason in result.reasons)
    assert any("commission amount" in reason for reason in result.reasons)


def test_explicit_evidenced_zero_costs_are_distinct_from_missing_costs():
    costs = TradeCosts(
        spread_entry=_price("0", OPEN, "zero-spread-open"),
        spread_exit=_price("0", CLOSE, "zero-spread-close"),
        slippage_entry=_price("0", OPEN, "zero-slippage-open"),
        slippage_exit=_price("0", CLOSE, "zero-slippage-close"),
        commission_entry=_money("0", "EUR", OPEN, "zero-commission-open"),
        commission_exit=_money("0", "EUR", CLOSE, "zero-commission-close"),
        financing=(_money("0", "EUR", CLOSE, "zero-financing"),),
    )
    result = EconomicModelV1().evaluate(
        _trade(), _terms(account_currency="EUR"), costs
    )

    assert result.validation_status == "VALIDATED"
    assert result.spread_cost_account_currency == Decimal("0.0")
    assert result.slippage_cost_account_currency == Decimal("0")
    assert result.commission_cost_account_currency == Decimal("0")
    assert result.financing_cost_account_currency == Decimal("0")
    assert result.net_pnl_account_currency == Decimal("40")


def test_conversion_rate_must_be_positive_finite_and_evidenced_at_use_time():
    invalid_rate = CurrencyConversion(
        "EUR", "USD", "NaN", proof(CLOSE, reference="invalid-rate")
    )
    result = EconomicModelV1().evaluate(
        _trade(),
        _terms(),
        _full_costs(),
        {("EUR", "USD", CLOSE): invalid_rate},
    )

    assert result.validation_status == "NOT_VALIDATED"
    assert result.gross_pnl_profit_currency == Decimal("40")
    assert result.gross_pnl_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("conversion terms are invalid" in reason for reason in result.reasons)


def test_conversion_rate_with_unverified_evidence_is_rejected():
    unverified_rate = CurrencyConversion(
        "EUR", "USD", "1.1", proof(CLOSE, verified=False, reference="unverified-rate")
    )
    result = EconomicModelV1().evaluate(
        _trade(),
        _terms(),
        _full_costs(),
        {("EUR", "USD", CLOSE): unverified_rate},
    )

    assert result.validation_status == "NOT_VALIDATED"
    assert result.gross_pnl_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("evidence is not verified" in reason for reason in result.reasons)


def test_duplicate_financing_evidence_does_not_double_count_a_posting():
    repeated = _money("1", "EUR", CLOSE, "same-statement-line")
    costs = replace(_full_costs(), financing=(repeated, repeated))
    result = EconomicModelV1().evaluate(
        _trade(), _terms(), costs, _rate_map()
    )

    assert result.validation_status == "NOT_VALIDATED"
    assert result.financing_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("duplicate evidence references" in reason for reason in result.reasons)


def test_duplicate_commission_evidence_does_not_double_count_a_posting():
    repeated = _money("1", "EUR", OPEN, "same-commission-line")
    costs = replace(
        _full_costs(),
        commission_entry=repeated,
        commission_exit=_money("1", "EUR", CLOSE, "same-commission-line"),
    )
    result = EconomicModelV1().evaluate(
        _trade(), _terms(account_currency="EUR"), costs
    )

    assert result.validation_status == "NOT_VALIDATED"
    assert result.commission_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("commission contains duplicate evidence references" in reason
               for reason in result.reasons)


def test_cost_observation_at_wrong_trade_time_is_not_used():
    costs = replace(
        _full_costs(),
        spread_entry=_price("0.2", CLOSE, "stale-entry-spread"),
    )
    result = EconomicModelV1().evaluate(
        _trade(), _terms(), costs, _rate_map()
    )

    assert result.validation_status == "NOT_VALIDATED"
    assert result.spread_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("spread entry timestamp" in reason for reason in result.reasons)


def test_executable_price_basis_is_not_double_charged_for_spread():
    result = EconomicModelV1().evaluate(
        _trade(price_basis="EXECUTABLE"),
        _terms(),
        _full_costs(),
        _rate_map(),
    )

    assert result.validation_status == "NOT_VALIDATED"
    assert result.spread_cost_account_currency is None
    assert result.net_pnl_account_currency is None
    assert any("price_basis must be MID" in reason for reason in result.reasons)


def test_same_currency_conversion_is_explicit_identity_and_provenance_is_returned():
    result = EconomicModelV1().evaluate(
        _trade(),
        _terms(account_currency="EUR"),
        _full_costs(),
    )

    # USD-denominated exit commission still needs an explicit USD->EUR rate;
    # the EUR terms alone do not authorize a guessed conversion.
    assert result.validation_status == "NOT_VALIDATED"
    assert result.provenance["instrument_terms"]["verified"] is True
    assert result.provenance["currency_conversions"]
    assert result.net_pnl_account_currency is None
