from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.economic_model import (
    EconomicModelV1,
    Evidence,
    InstrumentTerms,
    CurrencyConversion,
)

D = Decimal
NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)

PROOF = Evidence(
    source="synthetic test fixture",
    reference="monetary-risk-test",
    verified=True,
    valid_from=NOW - timedelta(minutes=1),
    valid_until=NOW + timedelta(minutes=1),
)

EXPIRED = replace(
    PROOF,
    valid_from=NOW - timedelta(minutes=2),
    valid_until=NOW - timedelta(minutes=1),
)

TERMS = InstrumentTerms(
    symbol="EURUSD",
    quantity_unit="lots",
    price_value_per_quantity=D("100000"),
    profit_currency="USD",
    account_currency="USD",
    evidence=PROOF,
)

JPY_TERMS = replace(
    TERMS,
    symbol="USDJPY",
    profit_currency="JPY",
)

RATE = CurrencyConversion(
    "JPY", "USD", D("0.0065"), PROOF
)


def estimate(**changes):
    inputs = dict(
        symbol="EURUSD",
        side="BUY",
        entry=D("1.1000"),
        stop_loss=D("1.0990"),
        instrument=TERMS,
        estimated_cost_per_lot=D("7"),
        cost_evidence=PROOF,
        evaluated_at=NOW,
        conversions={},
    )
    inputs.update(changes)
    return EconomicModelV1().estimate_stop_loss_per_lot(
        **inputs
    )


def estimate_jpy(**changes):
    inputs = dict(
        symbol="USDJPY",
        entry=D("150.00"),
        stop_loss=D("149.50"),
        instrument=JPY_TERMS,
        conversions={("JPY", "USD", NOW): RATE},
    )
    inputs.update(changes)
    return estimate(**inputs)


@pytest.mark.parametrize("side,stop", [
    ("BUY", "1.0990"),
    ("SELL", "1.1010"),
])
def test_same_currency(side, stop):
    assert estimate(
        side=side, stop_loss=D(stop)
    ) == D("107")


def test_direct_currency_conversion():
    assert estimate_jpy() == D("332")


def test_explicit_zero_cost():
    assert estimate(
        estimated_cost_per_lot=D("0")
    ) == D("100")


@pytest.mark.parametrize("changes", [
    {"side": "HOLD"},
    {"stop_loss": D("1.1000")},
    {"stop_loss": D("1.1010")},
    {"side": "SELL", "stop_loss": D("1.0990")},
    {"entry": D("NaN")},
    {"entry": D("Infinity")},
    {"entry": D("0")},
    {"entry": 1.1},
    {"estimated_cost_per_lot": D("-1")},
    {"estimated_cost_per_lot": D("NaN")},
    {"estimated_cost_per_lot": None},
    {"cost_evidence": None},
    {"cost_evidence": EXPIRED},
    {"cost_evidence": replace(PROOF, verified=False)},
    {"symbol": "GBPUSD"},
    {"instrument": None},
    {"instrument": replace(TERMS, evidence=EXPIRED)},
    {"instrument": replace(
        TERMS, evidence=replace(PROOF, verified=False)
    )},
    {"instrument": replace(
        TERMS, quantity_unit="units"
    )},
    {"instrument": replace(
        TERMS, price_value_per_quantity=D("0")
    )},
    {"instrument": replace(
        TERMS, account_currency=""
    )},
    {"evaluated_at": NOW.replace(tzinfo=None)},
])
def test_invalid_monetary_inputs(changes):
    assert estimate(**changes) is None


@pytest.mark.parametrize("conversions", [
    {},
    {("JPY", "USD", NOW): replace(RATE, evidence=EXPIRED)},
    {("JPY", "USD", NOW): replace(
        RATE, evidence=replace(PROOF, verified=False)
    )},
    {("JPY", "USD", NOW): replace(
        RATE, target_per_source=D("0")
    )},
    {("JPY", "USD", NOW): replace(
        RATE, target_per_source=D("NaN")
    )},
    {("JPY", "USD", NOW): replace(
        RATE, from_currency="EUR"
    )},
    {("JPY", "USD", NOW - timedelta(seconds=1)): RATE},
    {("USD", "JPY", NOW): CurrencyConversion(
        "USD", "JPY", D("150"), PROOF
    )},
])
def test_invalid_currency_conversion(conversions):
    assert estimate_jpy(conversions=conversions) is None
