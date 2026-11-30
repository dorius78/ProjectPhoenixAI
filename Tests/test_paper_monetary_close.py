from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from Core.economic_model import (
    Evidence,
    EconomicTrade,
    InstrumentTerms,
    PriceObservation,
    MoneyObservation,
    TradeCosts,
    CurrencyConversion,
)

from Core.paper_trading_engine import PaperTradingEngine

D = Decimal

OPEN = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
CLOSE = OPEN + timedelta(minutes=30)

PROOF = Evidence(
    source="synthetic paper test",
    reference="instrument-test",
    verified=True,
    valid_from=OPEN - timedelta(minutes=1),
    valid_until=CLOSE + timedelta(minutes=1),
)

TERMS = InstrumentTerms(
    symbol="EURUSD",
    quantity_unit="lots",
    price_value_per_quantity=D("100000"),
    profit_currency="USD",
    account_currency="USD",
    evidence=PROOF,
)

TRADE = EconomicTrade(
    symbol="EURUSD",
    side="BUY",
    entry_price=D("1.1000"),
    exit_price=D("1.1010"),
    quantity=D("1"),
    quantity_unit="lots",
    opened_at=OPEN,
    closed_at=CLOSE,
    price_basis="MID",
)


def money(amount, at, reference):
    return MoneyObservation(
        amount=D(amount),
        currency="USD",
        observed_at=at,
        evidence=replace(PROOF, reference=reference),
    )


COSTS = TradeCosts(
    spread_entry=PriceObservation(D("0"), OPEN, PROOF),
    spread_exit=PriceObservation(D("0"), CLOSE, PROOF),
    slippage_entry=PriceObservation(D("0"), OPEN, PROOF),
    slippage_exit=PriceObservation(D("0"), CLOSE, PROOF),
    commission_entry=money("0", OPEN, "commission-entry"),
    commission_exit=money("0", CLOSE, "commission-exit"),
    financing=(money("0", CLOSE, "financing"),),
)


@pytest.fixture
def engine(monkeypatch):
    obj = PaperTradingEngine()

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected portfolio or position mutation")

    monkeypatch.setattr(
        obj.portfolio, "update_balance", forbidden
    )

    monkeypatch.setattr(
        obj.position_controller, "open_position", forbidden
    )

    monkeypatch.setattr(
        obj.portfolio, "add", forbidden
    )

    monkeypatch.setattr(
        obj.portfolio, "remove", forbidden
    )

    return obj


def evaluate(engine, **changes):
    context = {
        "trade": TRADE,
        "instrument": TERMS,
        "costs": COSTS,
        "conversions": {},
        "account_currency": "USD",
    }

    context.update(changes)

    return engine.assess_monetary_close(**context)


@pytest.mark.parametrize("side,exit_price,expected", [
    ("BUY", "1.1010", "100"),
    ("BUY", "1.0990", "-100"),
    ("SELL", "1.0990", "100"),
    ("SELL", "1.1010", "-100"),
    ("BUY", "1.1000", "0"),
    ("SELL", "1.1000", "0"),
])
def test_direction_and_pnl(engine, side, exit_price, expected):
    trade = replace(
        TRADE, side=side, exit_price=D(exit_price)
    )

    result = evaluate(engine, trade=trade)

    assert result is not None
    assert result.net_pnl_account_currency == D(expected)


@pytest.mark.parametrize("quantity,expected", [
    ("0.01", "1"),
    ("0.10", "10"),
    ("2", "200"),
])
def test_lot_quantity(engine, quantity, expected):
    result = evaluate(
        engine,
        trade=replace(TRADE, quantity=D(quantity)),
    )

    assert result is not None
    assert result.net_pnl_account_currency == D(expected)


def test_contract_multiplier(engine):
    terms = replace(
        TERMS, price_value_per_quantity=D("10000")
    )

    result = evaluate(engine, instrument=terms)

    assert result is not None
    assert result.net_pnl_account_currency == D("10")


def test_all_costs(engine):
    costs = replace(
        COSTS,
        spread_entry=PriceObservation(
            D("0.0001"), OPEN, PROOF
        ),
        spread_exit=PriceObservation(
            D("0.0001"), CLOSE, PROOF
        ),
        slippage_entry=PriceObservation(
            D("0.00002"), OPEN, PROOF
        ),
        slippage_exit=PriceObservation(
            D("0.00003"), CLOSE, PROOF
        ),
        commission_entry=money(
            "3", OPEN, "commission-entry"
        ),
        commission_exit=money(
            "4", CLOSE, "commission-exit"
        ),
        financing=(money("2", CLOSE, "financing"),),
    )

    result = evaluate(engine, costs=costs)

    assert result is not None
    assert result.gross_pnl_account_currency == D("100")
    assert result.spread_cost_account_currency == D("10")
    assert result.slippage_cost_account_currency == D("5")
    assert result.commission_cost_account_currency == D("7")
    assert result.financing_cost_account_currency == D("2")
    assert result.net_pnl_account_currency == D("76")


def test_financing_credit(engine):
    costs = replace(
        COSTS,
        financing=(money("-2", CLOSE, "financing"),),
    )

    result = evaluate(engine, costs=costs)

    assert result is not None
    assert result.net_pnl_account_currency == D("102")


@pytest.mark.parametrize("exit_price,expected", [
    ("150.50", "325"),
    ("149.50", "-325"),
])
def test_jpy_conversion(engine, exit_price, expected):
    trade = replace(
        TRADE,
        symbol="USDJPY",
        entry_price=D("150"),
        exit_price=D(exit_price),
    )

    terms = replace(
        TERMS,
        symbol="USDJPY",
        profit_currency="JPY",
    )

    rate = CurrencyConversion(
        "JPY", "USD", D("0.0065"), PROOF
    )

    conversions = {
        ("JPY", "USD", OPEN): rate,
        ("JPY", "USD", CLOSE): rate,
    }

    result = evaluate(
        engine,
        trade=trade,
        instrument=terms,
        conversions=conversions,
    )

    assert result is not None
    assert result.net_pnl_account_currency == D(expected)


def test_missing_conversion(engine):
    trade = replace(TRADE, symbol="USDJPY")

    terms = replace(
        TERMS,
        symbol="USDJPY",
        profit_currency="JPY",
    )

    assert evaluate(
        engine, trade=trade, instrument=terms
    ) is None


@pytest.mark.parametrize("field", [
    "spread_entry",
    "spread_exit",
    "slippage_entry",
    "slippage_exit",
    "commission_entry",
    "commission_exit",
    "financing",
])
def test_missing_cost_evidence(engine, field):
    costs = replace(COSTS, **{field: None})

    assert evaluate(engine, costs=costs) is None


@pytest.mark.parametrize("evidence", [
    replace(PROOF, verified=False),
    replace(PROOF, valid_until=OPEN),
    replace(PROOF, reference=""),
    None,
])
def test_invalid_instrument_evidence(engine, evidence):
    terms = replace(TERMS, evidence=evidence)

    assert evaluate(engine, instrument=terms) is None


@pytest.mark.parametrize("currency", [
    "EUR", "JPY", "", None,
])
def test_account_currency_mismatch(engine, currency):
    assert evaluate(
        engine, account_currency=currency
    ) is None


def test_wrong_quantity_unit(engine):
    assert evaluate(
        engine,
        trade=replace(TRADE, quantity_unit="units"),
    ) is None


def test_wrong_symbol(engine):
    assert evaluate(
        engine,
        trade=replace(TRADE, symbol="GBPUSD"),
    ) is None


def test_non_mid_prices(engine):
    assert evaluate(
        engine,
        trade=replace(TRADE, price_basis="BID"),
    ) is None


def test_invalid_mode(engine):
    engine.mode = "LIVE"

    assert evaluate(engine) is None


def test_balance_unchanged(engine):
    balance = engine.get_balance()
    equity = engine.get_equity()

    result = evaluate(engine)

    assert result is not None
    assert engine.get_balance() == balance
    assert engine.get_equity() == equity
    assert not engine.has_position()
