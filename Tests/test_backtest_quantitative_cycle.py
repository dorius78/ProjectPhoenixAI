def test_quantitative_net_capital_compounding():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )

    engine = BacktestEngine()

    stats = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    print("STATUS:", stats["quantitative_status"])
    print("REASON:", stats["quantitative_reason"])
    print("BALANCES:", balances)
    print("VOLUMES:", [t["size"] for t in engine.history])
    print("MONETARY BALANCE:", stats["monetary_balance"])

    assert stats["quantitative_status"] == "COMPLETED"
    assert len(engine.history) == 2
    assert balances == [D("10000"), D("10176")]
    assert D(str(engine.history[0]["size"])) == D("0.90")
    assert D(str(engine.history[1]["size"])) == D("0.92")
    assert stats["monetary_balance"] == D("10356")
    assert stats["execution_authorized"] is False
    assert stats["promotion_authorized"] is False

    print("NET CAPITAL COMPOUNDING: PASS")
    print("MONETARY RESIZING: PASS")
    print("TWO TRADE LIFECYCLE: PASS")
    print("SAFETY FLAGS: PASS")


import pytest


@pytest.mark.parametrize(
    "case,expected",
    [
        ("missing_sizing", "OPENING_INPUTS_REJECTED"),
        ("wrong_currency", "MONETARY_SIZING_REJECTED"),
        ("unknown_price_basis", "OPENING_INPUTS_REJECTED"),
        ("excessive_risk", "MONETARY_SIZING_REJECTED"),
        ("missing_close", "CLOSE_EVIDENCE_UNAVAILABLE"),
        ("unfinished_position", "OPEN_POSITION_AT_DATASET_END"),
    ],
)
def test_quantitative_safety(case, expected):
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    original_sizing = sizing
    original_economics = economics

    def protected_sizing(trade, at):
        inputs = original_sizing(trade, at)

        if case == "missing_sizing":
            return None

        if case == "wrong_currency":
            from dataclasses import replace
            inputs["instrument"] = replace(
                terms, account_currency="EUR"
            )

        if case == "unknown_price_basis":
            inputs["price_basis"] = "UNKNOWN"

        if case == "excessive_risk":
            inputs["estimated_cost_per_lot"] = D("1000000")

        return inputs

    def protected_economics(trade):
        if case == "missing_close":
            return None

        return original_economics(trade)

    if case == "unfinished_position":
        data = data.iloc[:101].copy()

    engine = BacktestEngine()

    stats = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=protected_sizing,
        economic_inputs_provider=protected_economics,
    )

    assert stats["quantitative_status"] == "NOT_VALIDATED"
    assert stats["quantitative_reason"] == expected
    assert stats["monetary_balance"] is None
    assert stats["execution_authorized"] is False
    assert stats["promotion_authorized"] is False
    assert len(balances) == 1


def test_quantitative_loss_and_reset():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    for i in (101, 103):
        data.loc[index[i], "High"] = 100.0
        data.loc[index[i], "Low"] = 99.0
        data.loc[index[i], "Close"] = 99.0

    engine = BacktestEngine()

    inputs = dict(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    stats = engine.run_quantitative_backtest(**inputs)

    assert stats["quantitative_status"] == "COMPLETED"
    assert len(engine.history) == 2
    assert balances == [D("10000"), D("9906")]
    assert D(str(engine.history[0]["size"])) == D("0.90")
    assert D(str(engine.history[1]["size"])) == D("0.90")
    assert stats["monetary_balance"] == D("9812")

    metrics = stats["net_metrics"]

    assert metrics is not None
    assert metrics["net_profit"] == D("-188")
    assert metrics["losses"] == 2
    assert metrics["wins"] == 0
    assert metrics["max_drawdown"] == D("188")
    assert metrics["profit_factor"] == D("0")
    assert metrics["capital"] == D("9812")

    balances.clear()

    repeated = engine.run_quantitative_backtest(**inputs)

    assert len(engine.history) == 2
    assert len(engine.economic_evaluations) == 2
    assert balances == [D("10000"), D("9906")]
    assert repeated["monetary_balance"] == D("9812")
    assert repeated["net_metrics"] == metrics

    engine.reset()

    assert not engine.history
    assert not engine.economic_evaluations
    assert engine.closed_trades == 0
    assert engine.open_trade is None
    assert engine.total_bars == 0

    assert engine.get_monetary_balance(
        initial_capital=D("10000"),
        account_currency="USD",
    ) == D("10000")


def test_core_quantitative_isolation():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from Core.core_system import CoreSystem

    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError(
                f"Operational component accessed: {name}"
            )

    core = CoreSystem.__new__(CoreSystem)
    core.analysis = Analysis()

    protected = (
        "execution",
        "portfolio",
        "position_controller",
        "backtest_database",
        "backtest",
        "candles",
    )

    originals = {}

    for name in protected:
        originals[name] = Forbidden()
        setattr(core, name, originals[name])

    stats = core.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    assert stats["quantitative_status"] == "COMPLETED"
    assert stats["monetary_balance"] == D("10356")
    assert stats["total_trades"] == 2
    assert stats["execution_authorized"] is False
    assert stats["promotion_authorized"] is False

    for name in protected:
        assert getattr(core, name) is originals[name]


def test_quantitative_metric_reconciliation():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from copy import deepcopy
    from Core.strategy_validator import StrategyValidator

    engine = BacktestEngine()

    stats = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    reconcile = StrategyValidator.reconcile_quantitative_metrics
    metrics = reconcile(stats)

    assert metrics is not None
    assert metrics == stats["net_metrics"]
    assert metrics["net_profit"] == D("356")
    assert metrics["capital"] == D("10356")
    assert metrics["win_rate"] == D("100")
    assert metrics["max_drawdown"] == D("0")
    assert metrics["profit_factor"] is None

    invalid_cases = (
        ("net_pnl", "999999"),
        ("gross_pnl", "999999"),
        ("commission_cost", "-1"),
        ("account_currency", "EUR"),
        ("trade_index", 99),
        ("status", "NOT_VALIDATED"),
        ("net_pnl", "NaN"),
    )

    for field, value in invalid_cases:
        altered = deepcopy(stats)
        altered["economic_validation"]["cost_ledger"][0][field] = value
        assert reconcile(altered) is None, field

    altered = deepcopy(stats)
    altered["monetary_balance"] = D("999999")
    assert reconcile(altered) is None

    altered = deepcopy(stats)
    altered["total_trades"] = 100
    assert reconcile(altered) is None

    altered = deepcopy(stats)
    altered["quantitative_status"] = "NOT_VALIDATED"
    assert reconcile(altered) is None

    altered = deepcopy(stats)
    altered["economic_validation"]["cost_ledger"].reverse()
    assert reconcile(altered) is None

    altered = deepcopy(stats)
    altered["net_metrics"]["win_rate"] = D("25")
    assert reconcile(altered)["win_rate"] == D("100")

    altered = deepcopy(stats)
    altered["net_metrics"]["net_profit"] = D("999999")
    assert reconcile(altered)["net_profit"] == D("356")

    assert metrics["promotion_authorized"] is False


def test_quantitative_integrity_gate():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from copy import deepcopy
    from Core.strategy_validator import StrategyValidator

    engine = BacktestEngine()

    stats = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    validator = StrategyValidator()
    verify = validator.verify_quantitative_integrity

    valid = verify(stats)

    assert valid["valid"] is True
    assert valid["reason"] == "QUANTITATIVE_INTEGRITY_PASSED"
    assert valid["metrics"] == stats["net_metrics"]
    assert valid["promotion_authorized"] is False

    for key, value in stats["net_metrics"].items():
        altered = deepcopy(stats)

        if isinstance(value, bool):
            replacement = not value
        elif isinstance(value, D):
            replacement = value + D("1")
        elif isinstance(value, int):
            replacement = value + 1
        elif value is None:
            replacement = D("1")
        else:
            replacement = "ALTERED"

        altered["net_metrics"][key] = replacement

        result = verify(altered)
        assert result["valid"] is False, key
        assert result["promotion_authorized"] is False

    for key in stats["net_metrics"]:
        altered = deepcopy(stats)
        del altered["net_metrics"][key]
        assert verify(altered)["valid"] is False, key

    altered = deepcopy(stats)
    altered["net_metrics"]["unexpected_metric"] = 1
    assert verify(altered)["valid"] is False

    for key in ("execution_authorized", "promotion_authorized"):
        for value in (True, None, 0, "False"):
            altered = deepcopy(stats)
            altered[key] = value
            result = verify(altered)
            assert result["valid"] is False
            assert result["promotion_authorized"] is False

        altered = deepcopy(stats)
        del altered[key]
        assert verify(altered)["valid"] is False

    altered = deepcopy(stats)
    altered["net_metrics"]["net_profit"] = D("NaN")
    assert verify(altered)["valid"] is False

    altered = deepcopy(stats)
    altered["net_metrics"]["wins"] = True
    assert verify(altered)["valid"] is False

    altered = deepcopy(stats)
    altered["quantitative_status"] = "NOT_VALIDATED"
    assert verify(altered)["valid"] is False

    assert verify(None)["valid"] is False
    assert verify({})["valid"] is False
    assert verify(stats)["valid"] is True

    print("ALL METRIC MUTATIONS: REJECTED")
    print("MISSING METRICS: REJECTED")
    print("UNAUTHORIZED FLAGS: REJECTED")
    print("ORIGINAL RESULT: PRESERVED")


def test_quantitative_validator_integration():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from copy import deepcopy
    from Core.strategy_validator import StrategyValidator
    from Tests.strategy_validation_fixtures import approved_policy

    engine = BacktestEngine()

    stats = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    criteria = {
        "min_net_profit": 1,
        "min_win_rate": 1,
        "min_profit_factor": 0,
        "max_drawdown": 1000,
        "min_trades": 1,
    }

    for policy in (None, approved_policy(criteria)):
        validator = StrategyValidator(policy)

        result = validator.validate(stats, criteria)

        assert result["valid"] is False
        assert result["decision"] == "INVALID"
        assert result["integrity_valid"] is True
        assert result["net_metrics"] == stats["net_metrics"]
        assert result["promotion_authorized"] is False
        assert "QUANTITATIVE_PROMOTION_NOT_AUTHORIZED" in result["reasons"]

        altered = deepcopy(stats)
        altered["net_metrics"]["net_profit"] = D("999999")

        result = validator.validate(altered, criteria)

        assert result["valid"] is False
        assert result["integrity_valid"] is False
        assert result["promotion_authorized"] is False

        altered = deepcopy(stats)
        altered["quantitative_status"] = "NOT_VALIDATED"

        result = validator.validate(altered, criteria)

        assert result["valid"] is False
        assert result["integrity_valid"] is False

        for key in (
            "quantitative_status",
            "quantitative_reason",
            "monetary_balance",
        ):
            partial = {key: stats[key]}
            result = validator.validate(partial, criteria)
            assert result["valid"] is False
            assert result["promotion_authorized"] is False

    print("VALIDATOR INTEGRATION: PASS")
    print("PREMATURE PROMOTION: BLOCKED")
    print("MANIPULATED RESULTS: REJECTED")
    print("INCOMPLETE RESULTS: REJECTED")


def test_quantitative_oos_integration():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from dataclasses import replace
    import pytest
    from Core.strategy_evaluation_protocol import (
        EvaluationWindow,
        freeze_strategy,
        run_out_of_sample,
    )

    earlier = data.iloc[[0] * 100].copy()
    earlier.index = pd.date_range(
        end=data.index[0] - pd.Timedelta(minutes=1),
        periods=100,
        freq="min",
    )

    complete = pd.concat([earlier, data])

    window = EvaluationWindow(
        selection_start=complete.index[0],
        selection_cutoff=data.index[99],
        evaluation_start=data.index[100],
        evaluation_end=data.index[-1],
    )

    strategy = freeze_strategy(
        {"EMA_FAST": 12, "EMA_SLOW": 26},
        window,
    )

    received = []
    observed = []

    class OOSAnalysis(Analysis):
        def analyze(self, window, *args, **kwargs):
            observed.append(window.index[-1])
            assert len(window) >= 101
            return super().analyze(window, *args, **kwargs)

    def factory(parameters):
        received.append(parameters.copy())
        return OOSAnalysis()

    inputs = {
        "data": complete,
        "strategy": strategy,
        "symbol": "TESTUSD",
        "analysis_factory": factory,
        "initial_capital": D("10000"),
        "account_currency": "USD",
        "sizing_provider": sizing,
        "economic_inputs_provider": economics,
    }

    report = run_out_of_sample(**inputs)

    assert report["evaluation_mode"] == "OUT_OF_SAMPLE"
    assert report["strategy_digest"] == strategy.digest
    assert report["selection_bars"] == 200
    assert report["evaluation_bars"] == 4
    assert report["warmup_bars"] == 100
    assert report["integrity_valid"] is True

    assert received == [{"EMA_FAST": 12, "EMA_SLOW": 26}]
    assert observed == [data.index[100], data.index[102]]

    result = report["result"]

    assert result["quantitative_status"] == "COMPLETED"
    assert result["total_trades"] == 2
    assert result["monetary_balance"] == D("10356")

    assert report["parameter_application_verified"] is False
    assert report["execution_authorized"] is False
    assert report["promotion_authorized"] is False

    altered = dict(inputs)
    altered["strategy"] = replace(strategy, digest="0"*64)

    with pytest.raises(ValueError, match="INVALID_FROZEN_STRATEGY"):
        run_out_of_sample(**altered)

    assert len(received) == 1

    altered = dict(inputs)
    altered["analysis_factory"] = lambda parameters: None

    with pytest.raises(ValueError, match="INVALID_ANALYSIS_ENGINE"):
        run_out_of_sample(**altered)

    print("OOS INTEGRATION: PASS")
    print("WARMUP TRADING: EXCLUDED")
    print("NET CAPITAL: RECONCILED")
    print("INVALID STRATEGY: REJECTED")
    print("PROMOTION AUTHORIZED: FALSE")



def test_legacy_backtest_report_not_misclassified():
    from Core.backtest_engine import BacktestEngine
    from Core.strategy_validator import StrategyValidator

    report = BacktestEngine().run()

    assert "net_metrics" in report

    criteria = {
        "min_net_profit": 1,
        "min_win_rate": 1,
        "min_profit_factor": 0,
        "max_drawdown": 1000,
        "min_trades": 1,
    }

    result = StrategyValidator().validate(report, criteria)

    assert result["valid"] is False
    assert "integrity_valid" not in result
    assert "QUANTITATIVE_PROMOTION_NOT_AUTHORIZED" not in result["reasons"]


def test_walk_forward_end_to_end():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from copy import deepcopy
    from Core.strategy_evaluation_protocol import (
        run_walk_forward,
        aggregate_walk_forward,
        assess_walk_forward_robustness,
    )

    earlier = data.iloc[[0] * 100].copy()
    earlier.index = pd.date_range(
        end=data.index[0] - pd.Timedelta(minutes=1),
        periods=100,
        freq="min",
    )

    complete = pd.concat([earlier, data])

    selected = []
    received = []

    def selector(selection):
        selected.append(selection.index[-1])
        assert len(selection) == 200
        return {"EMA_FAST": 12, "EMA_SLOW": 26}

    def factory(parameters):
        received.append(parameters.copy())
        return Analysis()

    inputs = {
        "data": complete,
        "symbol": "TESTUSD",
        "selection_bars": 200,
        "evaluation_bars": 2,
        "strategy_selector": selector,
        "analysis_factory": factory,
        "initial_capital": D("10000"),
        "account_currency": "USD",
        "sizing_provider": sizing,
        "economic_inputs_provider": economics,
    }

    report = run_walk_forward(**inputs)

    assert report["status"] == "COMPLETED"
    assert report["planned_windows"] == 2
    assert report["processed_windows"] == 2
    assert report["final_capital"] == D("10356")

    assert selected == [data.index[99], data.index[101]]
    assert len(received) == 2
    assert balances == [D("10000"), D("10176")]

    assert report["windows"][0]["initial_capital"] == D("10000")
    assert report["windows"][1]["initial_capital"] == D("10176")

    aggregate = aggregate_walk_forward(report)

    assert aggregate is not None
    assert aggregate["capital"] == D("10356")
    assert aggregate["net_profit"] == D("356")
    assert aggregate["total_trades"] == 2
    assert aggregate["wins"] == 2
    assert aggregate["losses"] == 0
    assert aggregate["roi"] == D("3.56")
    assert aggregate["max_drawdown"] == D("0")
    assert aggregate["profit_factor"] is None

    robust = assess_walk_forward_robustness(report)

    assert robust is not None
    assert robust["total_windows"] == 2
    assert robust["profitable_windows"] == 2
    assert robust["profitable_windows_percent"] == D("100")
    assert robust["best_window_net_profit"] == D("180")
    assert robust["worst_window_net_profit"] == D("176")
    assert robust["net_profit_without_best_window"] == D("176")
    assert robust["minimum_window_trades"] == 1
    assert robust["robustness_status"] == "MEASURED_NOT_APPROVED"

    for item in (report, aggregate, robust):
        assert item["execution_authorized"] is False
        assert item["promotion_authorized"] is False

    altered = deepcopy(report)
    altered["final_capital"] = D("999999")
    assert aggregate_walk_forward(altered) is None
    assert assess_walk_forward_robustness(altered) is None

    altered = deepcopy(report)
    altered["windows"][1]["initial_capital"] = D("10000")
    assert aggregate_walk_forward(altered) is None

    altered = deepcopy(report)
    altered["windows"].reverse()
    assert aggregate_walk_forward(altered) is None

    altered = deepcopy(report)
    altered["windows"][1]["result"]["net_metrics"]["net_profit"] = D("999")
    assert aggregate_walk_forward(altered) is None

    altered = deepcopy(report)
    altered["processed_windows"] = 1
    assert aggregate_walk_forward(altered) is None

    altered = deepcopy(report)
    altered["promotion_authorized"] = True
    assert aggregate_walk_forward(altered) is None

    print("WALK FORWARD END TO END: PASS")
    print("CAPITAL CONTINUITY: PASS")
    print("ROBUSTNESS METRICS: PASS")
    print("MANIPULATED REPORTS: REJECTED")


def test_walk_forward_losses_and_failure():
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Core.backtest_engine import BacktestEngine
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 10:00", periods=104,
        freq="min", tz="UTC"
    )

    data = pd.DataFrame(
        {"Open": 100.0, "High": 100.0,
         "Low": 100.0, "Close": 100.0},
        index=index,
    )

    for i in (101, 103):
        data.loc[index[i], "High"] = 102.0
        data.loc[index[i], "Close"] = 102.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="V105-B41",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1]+timedelta(minutes=1),
    )

    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    balances = []

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            balances.append(account_balance)
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price-1,
                    "take_profit": price+2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("0.01"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, ref):
            return Evidence(
                source="synthetic test fixture",
                reference=ref,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, ref):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, ref),
            )

        def money(at, ref, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, ref),
            )

        costs = TradeCosts(
            spread_entry=price(opened, "spread-entry"),
            spread_exit=price(closed, "spread-exit"),
            slippage_entry=price(opened, "slippage-entry"),
            slippage_exit=price(closed, "slippage-exit"),
            commission_entry=money(opened, "commission-entry", "2"),
            commission_exit=money(closed, "commission-exit", "2"),
            financing=(money(closed, "financing", "0"),),
        )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )


    from Core.strategy_evaluation_protocol import (
        run_walk_forward,
        aggregate_walk_forward,
        assess_walk_forward_robustness,
    )

    for i in (101, 103):
        data.loc[data.index[i], "High"] = 100
        data.loc[data.index[i], "Low"] = 99
        data.loc[data.index[i], "Close"] = 99

    earlier = data.iloc[[0] * 100].copy()
    earlier.index = pd.date_range(
        end=data.index[0] - pd.Timedelta(minutes=1),
        periods=100,
        freq="min",
    )

    complete = pd.concat([earlier, data])
    selected = []

    def selector(selection):
        selected.append(selection.index[-1])
        return {"EMA_FAST": 12, "EMA_SLOW": 26}

    inputs = {
        "data": complete,
        "symbol": "TESTUSD",
        "selection_bars": 200,
        "evaluation_bars": 2,
        "strategy_selector": selector,
        "analysis_factory": lambda parameters: Analysis(),
        "initial_capital": D("10000"),
        "account_currency": "USD",
        "sizing_provider": sizing,
        "economic_inputs_provider": economics,
    }

    report = run_walk_forward(**inputs)

    assert report["status"] == "COMPLETED"
    assert report["final_capital"] == D("9812")
    assert report["processed_windows"] == 2

    aggregate = aggregate_walk_forward(report)

    assert aggregate is not None
    assert aggregate["net_profit"] == D("-188")
    assert aggregate["max_drawdown"] == D("188")
    assert aggregate["losses"] == 2
    assert aggregate["wins"] == 0
    assert aggregate["profit_factor"] == D("0")

    robust = assess_walk_forward_robustness(report)

    assert robust is not None
    assert robust["losing_windows"] == 2
    assert robust["profitable_windows"] == 0
    assert robust["profit_concentration_percent"] is None
    assert robust["worst_window_net_profit"] == D("-94")
    assert robust["promotion_authorized"] is False

    selected.clear()
    balances.clear()

    failed_inputs = dict(inputs)
    failed_inputs["economic_inputs_provider"] = lambda trade: None

    failed = run_walk_forward(**failed_inputs)

    assert failed["status"] == "NOT_VALIDATED"
    assert failed["reason"] == "WINDOW_VALIDATION_FAILED"
    assert failed["planned_windows"] == 2
    assert failed["processed_windows"] == 1
    assert failed["final_capital"] is None
    assert len(selected) == 1

    assert aggregate_walk_forward(failed) is None
    assert assess_walk_forward_robustness(failed) is None

    assert failed["execution_authorized"] is False
    assert failed["promotion_authorized"] is False

    print("CROSS WINDOW LOSSES: PASS")
    print("CUMULATIVE DRAWDOWN: PASS")
    print("FAILED WINDOW INTERRUPTION: PASS")
    print("INCOMPLETE AGGREGATION: BLOCKED")
