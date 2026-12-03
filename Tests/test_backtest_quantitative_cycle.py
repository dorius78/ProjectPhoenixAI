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
        if case == "missing_close" and trade.get("status") == "CLOSED":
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
        symbol="EURUSD",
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
        "symbol": "EURUSD",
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
    assert report["operational_gate"] == "BLOCKED"
    assert report["historical_evidence_gate"]["status"] == "BLOCKED"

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
    assert aggregate["closed_trade_drawdown"] == D("0")
    assert aggregate["max_drawdown"] == D("4")
    assert aggregate["drawdown_basis"] == (
        "observed_bar_close_and_utc_day_open_across_windows"
    )
    assert aggregate["operational_gate"] == "BLOCKED"
    assert aggregate["mark_to_market"]["status"] == "VALIDATED"
    assert aggregate["mark_to_market"]["intratrade_drawdown_status"] == (
        "NOT_VALIDATED"
    )
    assert aggregate["profit_factor"] is None

    assert aggregate["average_net_win"] == D("178")
    assert aggregate["average_net_loss"] is None
    assert aggregate["net_payoff_ratio"] is None
    assert aggregate["net_expectancy_per_trade"] == D("178")
    assert aggregate["breakeven_win_rate_nonzero_percent"] is None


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

    from Core.oos_economic_robustness import (
        calculate_oos_economic_robustness,
        verify_oos_economic_robustness,
    )
    from Core.scientific_validation_policy import (
        PolicyProfile,
        ScientificValidationPolicy,
    )

    stress_policy = ScientificValidationPolicy(
        profile=PolicyProfile(
            account_type="ORDINARY",
            ftmo_phase=None,
            broker_id="TEST_BROKER",
            symbol="EURUSD",
            timeframe="H1",
            account_currency="USD",
        )
    )
    stress = calculate_oos_economic_robustness(
        stress_policy,
        report,
        evidence_origin="SYNTHETIC",
        source_authority_verified=False,
    )
    assert stress["status"] == "ACCOUNTING_STRESS_RECALCULATED"
    assert D(stress["scenarios"]["BASELINE"]["net_pnl"]) == D("356")
    assert stress["risk_assessment"]["status"] == "INSUFFICIENT"
    assert stress["execution_simulation_performed"] is False
    assert stress["promotion_authorized"] is False
    assert verify_oos_economic_robustness(
        stress_policy,
        report,
        stress,
        source_authority_verified=False,
    ) is None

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
    assert aggregate["total_trades"] == 2
    assert aggregate["breakeven"] == 0
    assert aggregate["average_net_win"] is None
    assert aggregate["average_net_loss"] == D("94")
    assert aggregate["net_payoff_ratio"] is None
    assert aggregate["net_expectancy_per_trade"] == D("-94")
    assert aggregate["breakeven_win_rate_nonzero_percent"] is None

    robust = assess_walk_forward_robustness(report)

    assert robust is not None
    assert robust["losing_windows"] == 2
    assert robust["profitable_windows"] == 0
    assert robust["profit_concentration_percent"] is None
    assert robust["worst_window_net_profit"] == D("-94")
    assert robust["promotion_authorized"] is False

    # B43C4B2: mixed net wins and losses.
    from decimal import localcontext, Inexact

    mixed_data = complete.copy()
    mixed_data.loc[data.index[101], "High"] = 102.0
    mixed_data.loc[data.index[101], "Low"] = 100.0
    mixed_data.loc[data.index[101], "Close"] = 102.0

    mixed_inputs = dict(inputs)
    mixed_inputs["data"] = mixed_data

    mixed_report = run_walk_forward(**mixed_inputs)
    assert mixed_report["status"] == "COMPLETED"

    mixed = aggregate_walk_forward(mixed_report)
    assert mixed is not None

    assert mixed["total_trades"] == 2
    assert mixed["wins"] == 1
    assert mixed["losses"] == 1
    assert mixed["breakeven"] == 0
    assert mixed["win_rate"] == D("50")

    pnls = [
        D(str(trade["net_pnl"]))
        for window in mixed_report["windows"]
        for trade in window["result"]["economic_validation"]["cost_ledger"]
    ]

    assert len(pnls) == 2
    assert pnls[0] == D("176")
    assert pnls[1] < D("0")

    win = pnls[0]
    loss = -pnls[1]

    with localcontext() as ctx:
        ctx.prec = 28
        ctx.traps[Inexact] = False

        assert mixed["average_net_win"] == win
        assert mixed["average_net_loss"] == loss
        assert mixed["net_payoff_ratio"] == win / loss
        assert mixed["net_expectancy_per_trade"] == (win - loss) / 2
        assert mixed["breakeven_win_rate_nonzero_percent"] == (
            loss * 100 / (win + loss)
        )
        assert mixed["profit_factor"] == win / loss

    assert mixed["net_profit"] == win - loss
    assert mixed["capital"] == D("10000") + win - loss
    assert mixed["capital"] == mixed_report["final_capital"]
    assert mixed["operational_gate"] == "BLOCKED"
    assert mixed["execution_authorized"] is False
    assert mixed["promotion_authorized"] is False

    # B43C4B32: net breakeven through synthetic economic costs.
    from dataclasses import replace

    zero_data = mixed_data.copy()
    zero_data.loc[data.index[103], "High"] = 102.0
    zero_data.loc[data.index[103], "Low"] = 100.0
    zero_data.loc[data.index[103], "Close"] = 102.0

    reference_inputs = dict(inputs)
    reference_inputs["data"] = zero_data

    reference_report = run_walk_forward(**reference_inputs)
    assert reference_report["status"] == "COMPLETED"

    reference_ledger = reference_report["windows"][1]["result"][
        "economic_validation"
    ]["cost_ledger"]

    assert len(reference_ledger) == 1

    extra_cost = D(str(reference_ledger[0]["net_pnl"]))
    assert extra_cost > D("0")

    def zero_economics(trade):
        economic_inputs = economics(trade)

        if trade["close_time"] == data.index[103]:
            costs = economic_inputs.costs
            commission = costs.commission_exit

            economic_inputs = replace(
                economic_inputs,
                costs=replace(
                    costs,
                    commission_exit=replace(
                        commission,
                        amount=commission.amount + extra_cost,
                    ),
                ),
            )

        return economic_inputs

    zero_inputs = dict(reference_inputs)
    zero_inputs["economic_inputs_provider"] = zero_economics

    zero_report = run_walk_forward(**zero_inputs)
    assert zero_report["status"] == "COMPLETED"

    zero = aggregate_walk_forward(zero_report)
    assert zero is not None

    zero_pnls = [
        D(str(trade["net_pnl"]))
        for window in zero_report["windows"]
        for trade in window["result"]["economic_validation"]["cost_ledger"]
    ]

    assert zero_pnls == [D("176"), D("0")]
    assert zero["total_trades"] == 2
    assert zero["wins"] == 1
    assert zero["losses"] == 0
    assert zero["breakeven"] == 1
    assert zero["win_rate"] == D("50")
    assert zero["average_net_win"] == D("176")
    assert zero["average_net_loss"] is None
    assert zero["net_payoff_ratio"] is None
    assert zero["net_expectancy_per_trade"] == D("88")
    assert zero["breakeven_win_rate_nonzero_percent"] is None
    assert zero["profit_factor"] is None
    assert zero["net_profit"] == D("176")
    assert zero["capital"] == D("10176")
    assert zero["operational_gate"] == "BLOCKED"
    assert zero["execution_authorized"] is False
    assert zero["promotion_authorized"] is False

    # B43C4B44: genuine no-trade walk-forward scenario.
    no_trade_calls = []

    class NoTradeAnalysis:
        def analyze(self, data, price, symbol, account_balance):
            no_trade_calls.append(account_balance)
            return {
                "signal": {"valid": False},
                "trade": None,
            }

    def unexpected_economics(trade):
        pytest.fail("Economic provider called without a trade")

    no_trade_inputs = dict(inputs)
    no_trade_inputs["analysis_factory"] = lambda parameters: NoTradeAnalysis()
    no_trade_inputs["economic_inputs_provider"] = unexpected_economics

    no_trade_report = run_walk_forward(**no_trade_inputs)

    assert no_trade_calls
    assert all(
        D(str(balance)) == D("10000")
        for balance in no_trade_calls
    )

    assert no_trade_report["status"] in (
        "COMPLETED",
        "NOT_VALIDATED",
    )

    assert aggregate_walk_forward(no_trade_report) is None
    assert assess_walk_forward_robustness(no_trade_report) is None
    assert no_trade_report["execution_authorized"] is False
    assert no_trade_report["promotion_authorized"] is False

    if no_trade_report["status"] == "COMPLETED":
        assert no_trade_report["final_capital"] == D("10000")
        assert no_trade_report["processed_windows"] == 2

        for window in no_trade_report["windows"]:
            ledger = window["result"]["economic_validation"]["cost_ledger"]
            assert not ledger
    else:
        assert no_trade_report["final_capital"] is None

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


def test_walk_forward_preserves_daily_risk_budget_same_utc_day(monkeypatch):
    from decimal import Decimal as D
    from datetime import timedelta
    import pandas as pd

    from Config import settings
    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )
    from Core.strategy_evaluation_protocol import run_walk_forward

    monkeypatch.setattr(settings, "MAX_RISK", 100.0)
    monkeypatch.setattr(settings, "MAX_DAILY_LOSS_PERCENT", 3.0)

    index = pd.date_range(
        "2026-11-30 10:00",
        periods=104,
        freq="min",
        tz="UTC",
    )
    data = pd.DataFrame(
        {
            "Open": [100.0] * len(index),
            "High": [100.0] * len(index),
            "Low": [100.0] * len(index),
            "Close": [100.0] * len(index),
        },
        index=index,
    )
    data.loc[index[101], "Low"] = 99.0
    data.loc[index[103], "Low"] = 99.0

    proof = Evidence(
        source="synthetic test fixture",
        reference="G2-DAILY-RISK",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1] + timedelta(minutes=1),
    )
    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price - 1,
                    "take_profit": price + 2,
                },
            }

    def sizing(trade, at):
        return {
            "price_basis": "MID",
            "instrument": terms,
            "estimated_cost_per_lot": D("10"),
            "cost_evidence": proof,
            "conversions": {},
            "minimum_volume": D("1"),
            "maximum_volume": D("100"),
            "volume_step": D("0.01"),
        }

    def economics(trade):
        opened = trade["open_time"]
        closed = trade["close_time"]

        def evidence(at, reference):
            return Evidence(
                source="synthetic test fixture",
                reference=reference,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, reference):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, reference),
            )

        def money(at, reference, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, reference),
            )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=TradeCosts(
                spread_entry=price(opened, "spread-entry"),
                spread_exit=price(closed, "spread-exit"),
                slippage_entry=price(opened, "slippage-entry"),
                slippage_exit=price(closed, "slippage-exit"),
                commission_entry=money(
                    opened, "commission-entry", "2"
                ),
                commission_exit=money(
                    closed, "commission-exit", "2"
                ),
                financing=(money(closed, "financing", "0"),),
            ),
            conversions={},
        )

    earlier = data.iloc[[0] * 100].copy()
    earlier.index = pd.date_range(
        end=data.index[0] - pd.Timedelta(minutes=1),
        periods=100,
        freq="min",
    )
    complete = pd.concat([earlier, data])

    report = run_walk_forward(
        data=complete,
        symbol="TESTUSD",
        selection_bars=200,
        evaluation_bars=2,
        strategy_selector=lambda _: {
            "EMA_FAST": 12,
            "EMA_SLOW": 26,
        },
        analysis_factory=lambda _: Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    first, second = report["windows"]
    first_balance = first["result"]["monetary_balance"]

    assert report["status"] == "NOT_VALIDATED"
    assert report["reason"] == "WINDOW_VALIDATION_FAILED"
    assert report["processed_windows"] == 2
    assert first["result"]["quantitative_status"] == "COMPLETED"
    assert first_balance is not None
    assert first_balance - D("9700") < D("110")
    assert first["daily_risk_start_context"] == {
        "utc_day": "2026-11-30",
        "day_start_balance": D("10000"),
    }
    assert second["initial_capital"] == first_balance
    assert second["daily_risk_start_context"] == {
        "utc_day": "2026-11-30",
        "day_start_balance": D("10000"),
    }
    assert second["daily_risk_context"] == {
        "utc_day": "2026-11-30",
        "day_start_balance": D("10000"),
    }
    assert second["result"]["quantitative_reason"] == (
        "MONETARY_SIZING_REJECTED"
    )
    assert report["daily_risk_context"] == second["daily_risk_context"]


def _overnight_equity_fixture():
    from datetime import timedelta
    from decimal import Decimal as D
    import pandas as pd

    from Core.backtest_economic_adapter import BacktestEconomicInputs
    from Core.economic_model import (
        Evidence, InstrumentTerms, TradeCosts,
        PriceObservation, MoneyObservation,
    )

    index = pd.date_range(
        "2026-11-30 22:19",
        periods=104,
        freq="min",
        tz="UTC",
    )
    data = pd.DataFrame(
        {
            "Open": [100.0] * len(index),
            "High": [100.5] * len(index),
            "Low": [99.5] * len(index),
            "Close": [100.0] * len(index),
        },
        index=index,
    )
    data.loc[index[103], "Low"] = 99.0
    proof = Evidence(
        source="synthetic test fixture",
        reference="G2-OVERNIGHT-EQUITY",
        verified=True,
        valid_from=index[0],
        valid_until=index[-1] + timedelta(minutes=1),
    )
    terms = InstrumentTerms(
        symbol="TESTUSD",
        quantity_unit="lots",
        price_value_per_quantity=D("100"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof,
    )

    class Analysis:
        def analyze(self, data, price, symbol, account_balance):
            return {
                "signal": {"valid": True},
                "trade": {
                    "symbol": symbol,
                    "side": "BUY",
                    "entry": price,
                    "stop_loss": price - 1,
                    "take_profit": price + 2,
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

        def evidence(at, reference):
            return Evidence(
                source="synthetic test fixture",
                reference=reference,
                verified=True,
                valid_from=at,
                valid_until=at,
            )

        def price(at, reference):
            return PriceObservation(
                value=D("0"),
                observed_at=at,
                evidence=evidence(at, reference),
            )

        def money(at, reference, amount):
            return MoneyObservation(
                amount=D(amount),
                currency="USD",
                observed_at=at,
                evidence=evidence(at, reference),
            )

        return BacktestEconomicInputs(
            quantity_unit="lots",
            price_basis="MID",
            instrument=terms,
            costs=TradeCosts(
                spread_entry=price(opened, "spread-entry"),
                spread_exit=price(closed, "spread-exit"),
                slippage_entry=price(opened, "slippage-entry"),
                slippage_exit=price(closed, "slippage-exit"),
                commission_entry=money(
                    opened, "commission-entry", "2"
                ),
                commission_exit=money(
                    closed, "commission-exit", "2"
                ),
                financing=(money(closed, "financing", "0"),),
            ),
            conversions={},
        )

    return index, data, Analysis, sizing, economics


def test_overnight_mark_to_market_equity_and_validator():
    from copy import deepcopy
    from decimal import Decimal as D

    from Core.backtest_engine import BacktestEngine
    from Core.strategy_validator import StrategyValidator

    _, data, Analysis, sizing, economics = _overnight_equity_fixture()
    engine = BacktestEngine()
    result = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    mark = result["mark_to_market"]
    day_open = next(
        row for row in mark["equity_curve"]
        if row["observation"] == "UTC_DAY_OPEN"
    )

    assert result["quantitative_status"] == "COMPLETED"
    assert result["historical_evidence_gate"]["status"] == "BLOCKED"
    assert result["operational_gate"] == "BLOCKED"
    assert result["execution_authorized"] is False
    assert engine.daily_risk_start_context == {
        "utc_day": "2026-11-30",
        "day_start_balance": D("10000"),
    }
    assert engine.daily_risk_context == {
        "utc_day": "2026-12-01",
        "day_start_balance": D("9996"),
    }
    assert day_open["unrealized_net_pnl"] == D("-4")
    assert day_open["equity"] == D("9996")
    assert mark["status"] == "VALIDATED"
    assert mark["peak_equity"] == D("10000")
    assert mark["max_observed_drawdown"] > 0
    assert mark["intratrade_drawdown"] == {
        "status": "NOT_VALIDATED",
        "max_drawdown": None,
        "reason": "OHLC_INTRABAR_SEQUENCE_UNAVAILABLE",
    }
    assert StrategyValidator().verify_quantitative_integrity(
        result
    )["valid"] is True

    altered = deepcopy(result)
    altered["mark_to_market"]["max_observed_drawdown"] += D("1")
    integrity = StrategyValidator().verify_quantitative_integrity(altered)
    assert integrity["valid"] is False
    assert integrity["reason"] == "MARK_TO_MARKET_RECONCILIATION_FAILED"

    altered = deepcopy(result)
    day_open_row = next(
        row for row in altered["mark_to_market"]["equity_curve"]
        if row["observation"] == "UTC_DAY_OPEN"
    )
    day_open_row["realized_balance"] += D("1")
    day_open_row["equity"] += D("1")
    integrity = StrategyValidator().verify_quantitative_integrity(altered)
    assert integrity["valid"] is False
    assert integrity["reason"] == "MARK_TO_MARKET_RECONCILIATION_FAILED"


@pytest.mark.parametrize(
    ("ohlc", "expected_exit", "expected_reason"),
    [
        ((98.5, 99.0, 98.0, 98.5), 98.5, "STOP LOSS GAP"),
        ((103.0, 103.5, 99.5, 103.0), 102.0, "TAKE PROFIT GAP"),
    ],
)
def test_price_gaps_use_explicit_conservative_fills(
    ohlc, expected_exit, expected_reason
):
    from decimal import Decimal as D

    from Core.backtest_engine import BacktestEngine

    index, data, Analysis, sizing, economics = _overnight_equity_fixture()
    data.loc[index[101], ["Open", "High", "Low", "Close"]] = ohlc

    engine = BacktestEngine()
    result = engine.run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    assert result["quantitative_status"] == "COMPLETED"
    assert engine.history[0]["close_reason"] == expected_reason
    assert engine.history[0]["exit"] == expected_exit
    assert engine.daily_risk_context["day_start_balance"] == (
        D("10000")
        + engine.economic_evaluations[0].net_pnl_account_currency
    )
    assert result["gap_fill_policy"] == (
        "STOP_GAP_AT_BAR_OPEN; TARGET_GAP_AT_LIMIT; "
        "INTRABAR_ORDER_AMBIGUITY_REJECTED"
    )
    assert result["operational_gate"] == "BLOCKED"


@pytest.mark.parametrize("missing", ["open_price", "mark_evidence"])
def test_overnight_equity_missing_inputs_fail_closed(missing):
    from decimal import Decimal as D

    from Core.backtest_engine import BacktestEngine

    index, data, Analysis, sizing, economics = _overnight_equity_fixture()
    if missing == "open_price":
        data = data.drop(columns=["Open"])

    def insufficient_economics(trade):
        if (
            missing == "mark_evidence"
            and trade["close_time"] == index[101]
            and trade["open_time"] != trade["close_time"]
        ):
            return None
        return economics(trade)

    result = BacktestEngine().run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=insufficient_economics,
    )

    assert result["quantitative_status"] == "NOT_VALIDATED"
    assert result["quantitative_reason"] == "OVERNIGHT_EQUITY_UNAVAILABLE"
    assert result["monetary_balance"] is None
    assert result["mark_to_market"]["status"] == "NOT_VALIDATED"


def test_ambiguous_intrabar_stop_target_order_is_not_validated():
    from decimal import Decimal as D

    from Core.backtest_engine import BacktestEngine

    index, data, Analysis, sizing, economics = _overnight_equity_fixture()
    data.loc[index[101], "High"] = 102.0
    data.loc[index[101], "Low"] = 98.0

    result = BacktestEngine().run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    assert result["quantitative_status"] == "NOT_VALIDATED"
    assert result["quantitative_reason"] == (
        "INTRABAR_EXIT_ORDER_AMBIGUOUS"
    )
    assert result["monetary_balance"] is None
    assert result["mark_to_market"]["status"] == "NOT_VALIDATED"
