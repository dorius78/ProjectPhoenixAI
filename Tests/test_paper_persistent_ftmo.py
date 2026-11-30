from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from Core.trading_guard_state import TradingGuardState
from Core.trading_guard_accounting import ClosedTradeRiskEvent
from Database.trading_guard_state_store import TradingGuardStateStore

from test_paper_monetary_risk import engine
from test_trading_guard_ftmo import context
from test_economic_monetary_risk import TERMS, PROOF


D = Decimal


@pytest.fixture
def proposal(tmp_path, engine, context):
    ftmo = dict(context)
    now = ftmo["evaluated_at"]

    day = now.astimezone(
        ZoneInfo("Europe/Prague")
    ).date()

    ftmo["balance_day"] = day
    ftmo["day_start_balance"] = D("10000")
    ftmo["equity"] = D("10000")

    proof = replace(
        PROOF,
        valid_from=now - timedelta(minutes=30),
        valid_until=now + timedelta(minutes=30),
    )

    monetary = dict(
        symbol="EURUSD",
        side="BUY",
        entry=D("1.1000"),
        stop_loss=D("1.0990"),
        instrument=replace(TERMS, evidence=proof),
        estimated_cost_per_lot=D("0"),
        cost_evidence=proof,
        evaluated_at=now,
        conversions={},
        day_start_equity=D("10000"),
        risk_per_trade_percent=D("1"),
        daily_loss_percent=D("3"),
        minimum_volume=D("0.01"),
        maximum_volume=D("100"),
        volume_step=D("0.01"),
    )

    path = tmp_path / "paper.trading-guard.sqlite"
    archive_id = str(uuid4())

    store = TradingGuardStateStore.provision(
        path, archive_id=archive_id
    )

    state = TradingGuardState(
        account_scope_id=str(uuid4()),
        server_id="PAPER-TEST",
        account_currency="USD",
        balance_day=day,
        day_start_balance=D("10000"),
        daily_pnl=D("0"),
        consecutive_losses=0,
        observed_at=now - timedelta(seconds=10),
        revision=1,
    )

    store.append(state)

    args = dict(
        store=store,
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
        account_currency="USD",
        ftmo_context=ftmo,
        monetary_context=monetary,
    )

    return engine, args, state, path, archive_id


def assess(proposal):
    engine, args, _, _, _ = proposal
    return engine.assess_persistent_ftmo_position(**args)


def test_valid_persistent_proposal(proposal):
    result, restriction = assess(proposal)
    assert not restriction.blocked
    assert result is not None
    assert result.estimated_loss == D("100")


def test_assessment_does_not_change_state(proposal):
    _, args, state, _, _ = proposal
    assess(proposal)

    latest = args["store"].load_latest(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
    )

    assert latest == state


def test_reopened_archive(proposal):
    _, args, _, path, archive_id = proposal

    args["store"] = TradingGuardStateStore(
        path, archive_id=archive_id
    )

    result, restriction = assess(proposal)
    assert not restriction.blocked
    assert result is not None


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("account_currency", "EUR",
         "PERSISTENT_CURRENCY_MISMATCH"),
        ("account_scope_id", str(uuid4()),
         "PERSISTENT_STATE_UNAVAILABLE"),
        ("server_id", "WRONG-SERVER",
         "PERSISTENT_STATE_UNAVAILABLE"),
        ("store", None,
         "PERSISTENT_STORE_UNAVAILABLE"),
        ("ftmo_context", None,
         "FTMO_CONTEXT_UNAVAILABLE"),
        ("monetary_context", None,
         "MONETARY_CONTEXT_UNAVAILABLE"),
    ],
)
def test_invalid_context(proposal, field, value, reason):
    _, args, _, _, _ = proposal
    args[field] = value

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.blocked
    assert restriction.reason == reason


def test_missing_archive(proposal):
    _, _, _, path, _ = proposal
    path.unlink()

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.blocked
    assert restriction.reason == "PERSISTENT_STATE_UNAVAILABLE"
    assert not path.exists()


def test_wrong_archive_identity(proposal):
    _, args, _, path, _ = proposal

    args["store"] = TradingGuardStateStore(
        path, archive_id=str(uuid4())
    )

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.blocked
    assert restriction.reason == "PERSISTENT_STATE_UNAVAILABLE"


def test_balance_mismatch(proposal, monkeypatch):
    engine, _, _, _, _ = proposal

    monkeypatch.setattr(
        engine, "get_balance", lambda: 9999
    )

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PERSISTENT_BALANCE_MISMATCH"


def test_day_start_mismatch(proposal):
    _, args, _, _, _ = proposal
    args["ftmo_context"]["day_start_balance"] = D("9999")

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PERSISTENT_DAY_BALANCE_MISMATCH"


def test_currency_mismatch(proposal):
    _, args, _, _, _ = proposal

    args["monetary_context"]["instrument"] = replace(
        args["monetary_context"]["instrument"],
        account_currency="EUR",
    )

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "MONETARY_CURRENCY_MISMATCH"


def test_time_regression(proposal):
    _, args, state, _, _ = proposal

    args["ftmo_context"]["evaluated_at"] = (
        state.observed_at - timedelta(seconds=1)
    )

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PERSISTENT_TIME_REGRESSION"


def test_rollover_required(proposal):
    _, args, _, _, _ = proposal

    args["ftmo_context"]["evaluated_at"] += timedelta(days=1)

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PERSISTENT_ROLLOVER_REQUIRED"


def test_day_mismatch(proposal):
    _, args, _, _, _ = proposal

    args["ftmo_context"]["balance_day"] += timedelta(days=1)

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PERSISTENT_DAY_MISMATCH"


def record_loss(args, state, index, amount):
    return args["store"].register_closed_trade(
        ClosedTradeRiskEvent(
            account_scope_id=state.account_scope_id,
            server_id=state.server_id,
            account_currency=state.account_currency,
            trade_id=f"paper-test-{index}",
            net_pnl=D(amount),
            closed_at=state.observed_at + timedelta(seconds=index),
        )
    )


def test_four_persistent_losses(proposal, monkeypatch):
    engine, args, state, _, _ = proposal

    for index in range(1, 5):
        record_loss(args, state, index, "-10")

    monkeypatch.setattr(
        engine, "get_balance", lambda: 9960
    )

    monkeypatch.setattr(
        engine, "get_equity", lambda: 9960
    )

    args["ftmo_context"]["equity"] = D("9960")

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PHOENIX_CONSECUTIVE_LOSS_LIMIT"


def test_persistent_daily_loss(proposal, monkeypatch):
    engine, args, state, _, _ = proposal

    record_loss(args, state, 1, "-300")

    monkeypatch.setattr(
        engine, "get_balance", lambda: 9700
    )

    monkeypatch.setattr(
        engine, "get_equity", lambda: 9700
    )

    args["ftmo_context"]["equity"] = D("9700")

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.blocked


def test_state_changes_during_assessment(proposal, monkeypatch):
    engine, args, state, _, _ = proposal

    original = engine.assess_ftmo_position

    def changed(**kwargs):
        result = original(**kwargs)
        record_loss(args, state, 1, "-10")
        return result

    monkeypatch.setattr(
        engine, "assess_ftmo_position", changed
    )

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PERSISTENT_STATE_CHANGED"


def test_balance_changes_during_assessment(proposal, monkeypatch):
    engine, _, _, _, _ = proposal

    original = engine.assess_ftmo_position

    def changed(**kwargs):
        result = original(**kwargs)

        monkeypatch.setattr(
            engine, "get_balance", lambda: 9999
        )

        return result

    monkeypatch.setattr(
        engine, "assess_ftmo_position", changed
    )

    result, restriction = assess(proposal)

    assert result is None
    assert restriction.reason == "PAPER_BALANCE_CHANGED"


def persistent_opening_inputs(proposal, tmp_path):
    from uuid import uuid4
    from decimal import Decimal
    from Core.paper_position_identity import PaperPositionIdentity
    from Database.trading_guard_state_store import TradingGuardStateStore

    engine, args, state, path, archive_id = proposal

    store = TradingGuardStateStore.provision(
        tmp_path / "opening.trading-guard.sqlite",
        archive_id=str(uuid4()),
        schema_version=4,
    )

    store.append(state)
    engine.persistent_store = store

    identity = PaperPositionIdentity(
        account_scope_id=state.account_scope_id,
        server_id=state.server_id,
        account_currency=state.account_currency,
        position_id=str(uuid4()),
    )

    inputs = {
        "identity": identity,
        "ftmo_context": dict(args["ftmo_context"]),
        "monetary_context": dict(args["monetary_context"]),
        "take_profit": Decimal("1.1020"),
    }

    scope = {
        "account_scope_id": state.account_scope_id,
        "server_id": state.server_id,
    }

    return engine, inputs, scope, state


def test_persistent_opening_valid(proposal, tmp_path):
    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)

    result = engine.open_persistent_ftmo_trade(**inputs)

    assert result is not None
    assert result["status"] == "PERSISTED_PENDING_ACTIVATION"

    stored = engine.persistent_store.load_active_paper_position(**scope)

    assert stored["identity"] == inputs["identity"]
    assert stored["payload"] == result["payload"]
    assert stored["payload_digest"] == result["payload_digest"]
    assert engine.persistent_store.load_latest(**scope) == state
    assert not engine.has_position()


def test_persistent_opening_duplicate(proposal, tmp_path):
    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)

    assert engine.open_persistent_ftmo_trade(**inputs) is not None
    assert engine.open_persistent_ftmo_trade(**inputs) is None
    assert engine.persistent_store.load_latest(**scope) == state


def test_persistent_opening_invalid_target(proposal, tmp_path):
    from decimal import Decimal

    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)
    inputs["take_profit"] = Decimal("1.0980")

    assert engine.open_persistent_ftmo_trade(**inputs) is None
    assert engine.persistent_store.load_active_paper_position(**scope) is None


def test_persistent_opening_unverified_calendar(proposal, tmp_path):
    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)
    inputs["ftmo_context"]["calendar_verified"] = False

    assert engine.open_persistent_ftmo_trade(**inputs) is None
    assert engine.persistent_store.load_active_paper_position(**scope) is None


def test_persistent_legacy_paths_blocked(proposal, tmp_path):
    import pytest

    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)

    with pytest.raises(RuntimeError, match="PERSISTENT_LIFECYCLE_REQUIRED"):
        type(engine).open_trade(engine,
            "BUY", 1.1000, 1.0990, 1.1020, "EURUSD", 1000
        )

    with pytest.raises(RuntimeError, match="PERSISTENT_LIFECYCLE_REQUIRED"):
        engine.update_price(1.1010)

    with pytest.raises(RuntimeError, match="PERSISTENT_LIFECYCLE_REQUIRED"):
        engine.reset()

    assert engine.persistent_store.load_latest(**scope) == state


def test_legacy_constructor_compatible():
    from Core.paper_trading_engine import PaperTradingEngine

    engine = PaperTradingEngine()
    assert engine.persistent_store is None
    engine.reset()


def test_persistent_opening_state_changed(proposal, tmp_path, monkeypatch):
    from dataclasses import replace

    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)
    store = engine.persistent_store
    original = engine.assess_persistent_ftmo_position
    load_latest = store.load_latest

    def changed(**kwargs):
        result = original(**kwargs)

        def newer(**scope_args):
            return replace(
                load_latest(**scope_args),
                revision=state.revision + 1,
            )

        monkeypatch.setattr(store, "load_latest", newer)
        return result

    monkeypatch.setattr(
        engine, "assess_persistent_ftmo_position", changed
    )

    assert engine.open_persistent_ftmo_trade(**inputs) is None
    monkeypatch.setattr(store, "load_latest", load_latest)
    assert store.load_active_paper_position(**scope) is None
    assert store.load_latest(**scope) == state


def test_persistent_opening_concurrent(proposal, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from uuid import uuid4
    from Core.paper_trading_engine import PaperTradingEngine

    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)

    second = PaperTradingEngine(
        persistent_store=engine.persistent_store
    )
    second.get_balance = engine.get_balance
    second.get_equity = engine.get_equity

    other = dict(inputs)
    other["identity"] = replace(
        inputs["identity"],
        position_id=str(uuid4()),
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_job = pool.submit(
            engine.open_persistent_ftmo_trade, **inputs
        )
        second_job = pool.submit(
            second.open_persistent_ftmo_trade, **other
        )
        results = [first_job.result(), second_job.result()]

    accepted = [r for r in results if r is not None]
    assert len(accepted) == 1

    stored = engine.persistent_store.load_active_paper_position(**scope)
    assert stored["identity"] == accepted[0]["identity"]
    assert engine.persistent_store.load_latest(**scope) == state


def test_persistent_opening_currency_conflict(proposal, tmp_path):
    from dataclasses import replace

    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)

    inputs["identity"] = replace(
        inputs["identity"], account_currency="EUR"
    )

    assert engine.open_persistent_ftmo_trade(**inputs) is None
    assert engine.persistent_store.load_active_paper_position(**scope) is None
    assert engine.persistent_store.load_latest(**scope) == state


def test_persistent_opening_restart(proposal, tmp_path):
    from Core.paper_trading_engine import PaperTradingEngine

    engine, inputs, scope, state = persistent_opening_inputs(proposal, tmp_path)

    result = engine.open_persistent_ftmo_trade(**inputs)
    assert result is not None

    restarted = PaperTradingEngine(
        persistent_store=engine.persistent_store
    )

    stored = restarted.persistent_store.load_active_paper_position(**scope)

    assert stored["identity"] == inputs["identity"]
    assert stored["payload_digest"] == result["payload_digest"]
    assert restarted.open_persistent_ftmo_trade(**inputs) is None
    assert restarted.persistent_store.load_latest(**scope) == state


def activation_inputs(proposal, tmp_path):
    from Core.paper_trading_engine import PaperTradingEngine

    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    result = engine.open_persistent_ftmo_trade(**inputs)
    assert result is not None

    active = PaperTradingEngine(
        persistent_store=engine.persistent_store
    )

    active.get_balance = engine.get_balance
    active.get_equity = engine.get_equity

    return active, inputs, scope, state, result


def test_persistent_activation_valid(proposal, tmp_path):
    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    position = engine.activate_persistent_position(
        identity=inputs["identity"]
    )

    assert position is not None
    assert engine.has_position()
    assert position["paper_identity"] == inputs["identity"]
    assert position["paper_payload_digest"] == result["payload_digest"]
    assert position["paper_quantity_unit"] == "lots"
    assert position["paper_monetary_verified"] is False
    assert position["paper_lifecycle"] == "PERSISTENT_ACTIVE"
    assert position["symbol"] == result["payload"]["symbol"]
    assert position["side"] == result["payload"]["side"]
    assert position["size"] == float(result["payload"]["volume"])
    assert engine.portfolio.count() == 1
    assert engine.persistent_store.load_latest(**scope) == state


def test_persistent_activation_duplicate(proposal, tmp_path):
    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    identity = inputs["identity"]

    first = engine.activate_persistent_position(identity=identity)
    assert first is not None
    assert engine.activate_persistent_position(identity=identity) is None
    assert engine.get_position() == first
    assert engine.portfolio.count() == 1


def test_persistent_activation_wrong_identity(proposal, tmp_path):
    from dataclasses import replace
    from uuid import uuid4

    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    identity = replace(
        inputs["identity"], position_id=str(uuid4())
    )

    assert engine.activate_persistent_position(identity=identity) is None
    assert not engine.has_position()
    assert engine.portfolio.count() == 0


def test_persistent_activation_balance_conflict(proposal, tmp_path):
    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    engine.get_balance = lambda: 9999.0

    assert engine.activate_persistent_position(
        identity=inputs["identity"]
    ) is None

    assert not engine.has_position()
    assert engine.portfolio.count() == 0
    assert engine.persistent_store.load_latest(**scope) == state


def test_persistent_activation_recovery(proposal, tmp_path):
    from Core.paper_trading_engine import PaperTradingEngine

    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    recovered = PaperTradingEngine(
        persistent_store=engine.persistent_store
    )

    recovered.get_balance = engine.get_balance
    recovered.get_equity = engine.get_equity

    position = recovered.activate_persistent_position(
        identity=inputs["identity"]
    )

    assert position is not None
    assert position["paper_identity"] == inputs["identity"]
    assert position["paper_payload_digest"] == result["payload_digest"]
    assert recovered.portfolio.count() == 1


def test_persistent_activation_rollback(proposal, tmp_path, monkeypatch):
    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    original = engine.portfolio.add

    def fail_after_add(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("SIMULATED_ACTIVATION_FAILURE")

    monkeypatch.setattr(engine.portfolio, "add", fail_after_add)

    assert engine.activate_persistent_position(
        identity=inputs["identity"]
    ) is None

    assert not engine.has_position()
    assert engine.portfolio.count() == 0

    stored = engine.persistent_store.load_active_paper_position(**scope)
    assert stored["identity"] == inputs["identity"]
    assert engine.persistent_store.load_latest(**scope) == state

    monkeypatch.setattr(engine.portfolio, "add", original)

    assert engine.activate_persistent_position(
        identity=inputs["identity"]
    ) is not None


def test_persistent_activation_legacy_update_blocked(proposal, tmp_path):
    import pytest

    engine, inputs, scope, state, result = activation_inputs(
        proposal, tmp_path
    )

    assert engine.activate_persistent_position(
        identity=inputs["identity"]
    ) is not None

    with pytest.raises(
        RuntimeError, match="PERSISTENT_LIFECYCLE_REQUIRED"
    ):
        engine.update_price(1.1020)

    assert engine.has_position()
    assert engine.persistent_store.load_latest(**scope) == state


def settlement_inputs(proposal, tmp_path):
    from datetime import timedelta
    from decimal import Decimal
    from Core.economic_model import (
        EconomicTrade, Evidence, InstrumentTerms,
        PriceObservation, MoneyObservation, TradeCosts,
    )

    engine, inputs, scope, state, opening = activation_inputs(
        proposal, tmp_path
    )

    identity = inputs["identity"]

    assert engine.activate_persistent_position(
        identity=identity
    ) is not None

    payload = opening["payload"]
    opened = opening["opened_at"]
    closed = opened + timedelta(minutes=1)

    def proof(reference):
        return Evidence(
            source="synthetic settlement test",
            reference=reference,
            verified=True,
            valid_from=opened - timedelta(minutes=1),
            valid_until=closed + timedelta(minutes=1),
        )

    trade = EconomicTrade(
        symbol=payload["symbol"],
        side=payload["side"],
        entry_price=Decimal(payload["entry"]),
        exit_price=Decimal(payload["entry"]),
        quantity=Decimal(payload["volume"]),
        quantity_unit="lots",
        opened_at=opened,
        closed_at=closed,
    )

    instrument = InstrumentTerms(
        symbol=trade.symbol,
        quantity_unit="lots",
        price_value_per_quantity=Decimal("100000"),
        profit_currency="USD",
        account_currency="USD",
        evidence=proof("instrument"),
    )

    zero = Decimal("0")

    costs = TradeCosts(
        spread_entry=PriceObservation(
            zero, opened, proof("spread-entry")
        ),
        spread_exit=PriceObservation(
            zero, closed, proof("spread-exit")
        ),
        slippage_entry=PriceObservation(
            zero, opened, proof("slippage-entry")
        ),
        slippage_exit=PriceObservation(
            zero, closed, proof("slippage-exit")
        ),
        commission_entry=MoneyObservation(
            zero, "USD", opened, proof("commission-entry")
        ),
        commission_exit=MoneyObservation(
            zero, "USD", closed, proof("commission-exit")
        ),
        financing=(
            MoneyObservation(
                zero, "USD", closed, proof("financing")
            ),
        ),
    )

    args = {
        "identity": identity,
        "trade": trade,
        "instrument": instrument,
        "costs": costs,
        "conversions": {},
    }

    return engine, args, scope, state


import pytest


@pytest.mark.parametrize(
    "movement, streak",
    [
        ("0.0010", 0),
        ("-0.0010", 1),
        ("0", 0),
    ],
)
def test_persistent_settlement_pnl(
    proposal, tmp_path, movement, streak
):
    from dataclasses import replace
    from decimal import Decimal

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    trade = args["trade"]
    delta = Decimal(movement)

    args["trade"] = replace(
        trade,
        exit_price=trade.entry_price + delta,
    )

    expected = delta * trade.quantity * Decimal("100000")

    result = engine.settle_persistent_position(**args)

    assert result is not None
    assert result["net_pnl"] == expected

    latest = engine.persistent_store.load_latest(**scope)

    assert latest.daily_pnl == state.daily_pnl + expected
    assert latest.consecutive_losses == streak
    assert latest.revision == state.revision + 1

    assert engine.persistent_store.load_active_paper_position(
        **scope
    ) is None

    assert result["status"] == (
        "PERSISTED_CLOSE_PENDING_RECONCILIATION"
    )


@pytest.mark.parametrize(
    "field",
    ["entry_price", "quantity", "symbol", "side", "opened_at"],
)
def test_persistent_settlement_trade_conflict(
    proposal, tmp_path, field
):
    from dataclasses import replace
    from datetime import timedelta
    from decimal import Decimal

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    trade = args["trade"]

    invalid = {
        "entry_price": trade.entry_price + Decimal("0.01"),
        "quantity": trade.quantity + Decimal("0.01"),
        "symbol": "GBPUSD",
        "side": "SELL",
        "opened_at": trade.opened_at - timedelta(seconds=1),
    }

    args["trade"] = replace(
        trade, **{field: invalid[field]}
    )

    assert engine.settle_persistent_position(**args) is None
    assert engine.persistent_store.load_latest(**scope) == state
    assert engine.has_position()


@pytest.mark.parametrize("failure", ["costs", "conversion"])
def test_persistent_settlement_missing_evidence(
    proposal, tmp_path, failure
):
    from dataclasses import replace

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    if failure == "costs":
        args["costs"] = replace(
            args["costs"], commission_exit=None
        )
    else:
        args["instrument"] = replace(
            args["instrument"], profit_currency="JPY"
        )

    assert engine.settle_persistent_position(**args) is None
    assert engine.persistent_store.load_latest(**scope) == state

    assert engine.persistent_store.load_active_paper_position(
        **scope
    ) is not None


def test_persistent_settlement_duplicate(proposal, tmp_path):
    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    assert engine.settle_persistent_position(**args) is not None

    latest = engine.persistent_store.load_latest(**scope)

    assert engine.settle_persistent_position(**args) is None
    assert engine.persistent_store.load_latest(**scope) == latest


def test_persistent_settlement_store_failure(
    proposal, tmp_path, monkeypatch
):
    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    def fail(*args, **kwargs):
        raise RuntimeError("SIMULATED_STORE_FAILURE")

    monkeypatch.setattr(
        engine.persistent_store, "register_paper_close", fail
    )

    assert engine.settle_persistent_position(**args) is None
    assert engine.persistent_store.load_latest(**scope) == state

    assert engine.persistent_store.load_active_paper_position(
        **scope
    ) is not None

    assert engine.get_position()["paper_lifecycle"] == (
        "PERSISTENT_ACTIVE"
    )


@pytest.mark.parametrize("movement", ["0.0010", "-0.0010", "0"])
def test_persistent_reconciliation_balance(
    proposal, tmp_path, movement
):
    from dataclasses import replace
    from decimal import Decimal

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    trade = args["trade"]
    args["trade"] = replace(
        trade,
        exit_price=trade.entry_price + Decimal(movement),
    )

    settled = engine.settle_persistent_position(**args)
    assert settled is not None

    identity = args["identity"]

    expected = (
        state.day_start_balance
        + state.daily_pnl
        + settled["net_pnl"]
    )

    result = engine.reconcile_persistent_close(
        identity=identity
    )

    assert result is not None
    assert result["balance"] == expected
    assert result["status"] == "CLOSE_RECONCILED"

    assert Decimal(
        str(engine.portfolio.get_balance())
    ) == expected

    assert not engine.has_position()
    assert engine.portfolio.count() == 0

    latest = engine.persistent_store.load_latest(**scope)

    assert latest == settled["accounting_state"]

    assert engine.reconcile_persistent_close(
        identity=identity
    ) is None

    assert Decimal(
        str(engine.portfolio.get_balance())
    ) == expected


def test_persistent_reconciliation_before_close(
    proposal, tmp_path
):
    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    assert engine.reconcile_persistent_close(
        identity=args["identity"]
    ) is None

    assert engine.has_position()
    assert engine.portfolio.count() == 1
    assert engine.persistent_store.load_latest(**scope) == state


def test_persistent_reconciliation_precision(
    proposal, tmp_path
):
    from dataclasses import replace
    from decimal import Decimal

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    trade = args["trade"]

    args["trade"] = replace(
        trade,
        exit_price=trade.entry_price + Decimal("0.000000001"),
    )

    settled = engine.settle_persistent_position(**args)
    assert settled is not None

    previous = engine.portfolio.balance

    assert engine.reconcile_persistent_close(
        identity=args["identity"]
    ) is None

    assert engine.portfolio.balance == previous
    assert engine.has_position()
    assert engine.portfolio.count() == 1

    assert engine.persistent_store.load_latest(
        **scope
    ) == settled["accounting_state"]


def test_persistent_reconciliation_rollback(
    proposal, tmp_path, monkeypatch
):
    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    settled = engine.settle_persistent_position(**args)
    assert settled is not None

    previous = engine.portfolio.balance
    position = engine.get_position()
    original = engine.portfolio.remove

    def fail_after_remove(symbol):
        original(symbol)
        raise RuntimeError("SIMULATED_RECONCILIATION_FAILURE")

    monkeypatch.setattr(
        engine.portfolio, "remove", fail_after_remove
    )

    assert engine.reconcile_persistent_close(
        identity=args["identity"]
    ) is None

    assert engine.portfolio.balance == previous
    assert engine.get_position() is position
    assert engine.portfolio.count() == 1

    assert engine.persistent_store.load_latest(
        **scope
    ) == settled["accounting_state"]

    monkeypatch.setattr(
        engine.portfolio, "remove", original
    )

    assert engine.reconcile_persistent_close(
        identity=args["identity"]
    ) is not None

    assert not engine.has_position()
    assert engine.portfolio.count() == 0


def recovery_engine(engine):
    from Core.paper_trading_engine import PaperTradingEngine

    return PaperTradingEngine(
        persistent_store=engine.persistent_store
    )


def test_recovery_empty_account(proposal, tmp_path):
    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    recovered = recovery_engine(engine)

    result = recovered.recover_persistent_account(
        account_currency=state.account_currency, **scope
    )

    assert result is not None
    assert result["balance"] == state.day_start_balance
    assert result["opening_count"] == 0
    assert result["closure_count"] == 0
    assert result["active_identity"] is None
    assert not recovered.has_position()


def test_recovery_active_position(proposal, tmp_path):
    engine, inputs, scope, state, opening = activation_inputs(
        proposal, tmp_path
    )

    recovered = recovery_engine(engine)

    result = recovered.recover_persistent_account(
        account_currency=state.account_currency, **scope
    )

    assert result is not None
    assert result["active_identity"] == inputs["identity"]
    assert result["opening_count"] == 1
    assert result["closure_count"] == 0
    assert recovered.has_position()
    assert recovered.portfolio.count() == 1

    assert recovered.get_position()["paper_payload_digest"] == (
        opening["payload_digest"]
    )

    assert recovered.recover_persistent_account(
        account_currency=state.account_currency, **scope
    ) is None


@pytest.mark.parametrize("movement", ["0.0010", "-0.0010", "0"])
def test_recovery_after_close(proposal, tmp_path, movement):
    from dataclasses import replace
    from decimal import Decimal

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    trade = args["trade"]

    args["trade"] = replace(
        trade,
        exit_price=trade.entry_price + Decimal(movement),
    )

    settled = engine.settle_persistent_position(**args)
    assert settled is not None

    expected = (
        state.day_start_balance
        + state.daily_pnl
        + settled["net_pnl"]
    )

    for _ in range(2):
        recovered = recovery_engine(engine)

        result = recovered.recover_persistent_account(
            account_currency=state.account_currency, **scope
        )

        assert result is not None
        assert result["balance"] == expected
        assert result["opening_count"] == 1
        assert result["closure_count"] == 1
        assert result["active_identity"] is None
        assert not recovered.has_position()

        assert result["consecutive_losses"] == (
            settled["accounting_state"].consecutive_losses
        )

        assert recovered.persistent_store.load_latest(
            **scope
        ) == settled["accounting_state"]


def test_recovery_currency_conflict(proposal, tmp_path):
    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    recovered = recovery_engine(engine)
    previous = recovered.portfolio.balance

    assert recovered.recover_persistent_account(
        account_currency="JPY", **scope
    ) is None

    assert recovered.portfolio.balance == previous
    assert not recovered.has_position()


def test_recovery_unknown_account(proposal, tmp_path):
    from uuid import uuid4

    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    recovered = recovery_engine(engine)

    assert recovered.recover_persistent_account(
        account_scope_id=str(uuid4()),
        server_id=scope["server_id"],
        account_currency=state.account_currency,
    ) is None


def test_recovery_history_unavailable(
    proposal, tmp_path, monkeypatch
):
    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    recovered = recovery_engine(engine)
    previous = recovered.portfolio.balance

    def fail(**kwargs):
        raise RuntimeError("SIMULATED_HISTORY_FAILURE")

    monkeypatch.setattr(
        recovered.persistent_store,
        "verify_paper_history",
        fail,
    )

    assert recovered.recover_persistent_account(
        account_currency=state.account_currency, **scope
    ) is None

    assert recovered.portfolio.balance == previous
    assert not recovered.has_position()


def test_recovery_activation_rollback(
    proposal, tmp_path, monkeypatch
):
    engine, inputs, scope, state, opening = activation_inputs(
        proposal, tmp_path
    )

    recovered = recovery_engine(engine)
    previous = recovered.portfolio.balance

    monkeypatch.setattr(
        recovered,
        "activate_persistent_position",
        lambda **kwargs: None,
    )

    assert recovered.recover_persistent_account(
        account_currency=state.account_currency, **scope
    ) is None

    assert recovered.portfolio.balance == previous
    assert not recovered.has_position()
    assert recovered.portfolio.count() == 0

    assert recovered.persistent_store.load_active_paper_position(
        **scope
    )["identity"] == inputs["identity"]


def test_recovery_orphan_paper_closure(proposal, tmp_path):
    import sqlite3
    from Database.trading_guard_state_store import TradingGuardStoreError

    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    identity = inputs["identity"]
    store = engine.persistent_store

    db = sqlite3.connect(store._path)

    try:
        db.execute("PRAGMA foreign_keys=OFF")

        db.execute(
            "INSERT INTO paper_closures VALUES (?,?,?,?,?,?,?,?)",
            (
                identity.account_scope_id,
                identity.server_id,
                identity.position_id,
                2,
                state.observed_at.isoformat(),
                "0",
                "{}",
                "invalid",
            ),
        )

        db.commit()
    finally:
        db.close()

    with pytest.raises(TradingGuardStoreError):
        store.verify_paper_history(**scope)

    recovered = recovery_engine(engine)

    assert recovered.recover_persistent_account(
        account_currency=state.account_currency, **scope
    ) is None

    assert not recovered.has_position()

def v5_engine_inputs(proposal, tmp_path):
    from uuid import uuid4
    from Core.paper_trading_engine import PaperTradingEngine
    from Database.trading_guard_state_store import TradingGuardStateStore

    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    store = TradingGuardStateStore.provision(
        tmp_path / "engine-v5.trading-guard.sqlite",
        archive_id=str(uuid4()),
        schema_version=5,
    )

    store.append(state)
    engine.persistent_store = store

    opening = engine.open_persistent_ftmo_trade(**inputs)
    assert opening is not None

    active = PaperTradingEngine(persistent_store=store)
    active.get_balance = engine.get_balance
    active.get_equity = engine.get_equity

    position = active.activate_persistent_position(
        identity=inputs["identity"]
    )

    assert position is not None

    return active, inputs, scope, state, opening


def test_v5_engine_activation(proposal, tmp_path):
    engine, inputs, _, _, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    position = engine.position_controller.get_position()

    saved = engine.persistent_store.load_paper_protection(
        identity=inputs["identity"]
    )

    assert position["paper_protection"] == saved
    assert saved["sequence"] == 0
    assert saved["break_even"] is False
    assert saved["payload_digest"] == opening["payload_digest"]


def test_v5_engine_protection_recovery(proposal, tmp_path):
    from datetime import timedelta
    from decimal import Decimal

    engine, inputs, scope, state, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    identity = inputs["identity"]
    store = engine.persistent_store

    previous = store.load_paper_protection(identity=identity)

    saved = store.register_paper_protection(
        identity=identity,
        expected_sequence=previous["sequence"],
        expected_digest=previous["payload_digest"],
        evaluated_at=opening["opened_at"] + timedelta(minutes=1),
        stop_loss=Decimal("1.1000"),
        break_even=True,
    )

    recovered = recovery_engine(engine)

    result = recovered.recover_persistent_account(
        account_currency=state.account_currency,
        **scope,
    )

    assert result is not None

    position = recovered.position_controller.get_position()

    assert position["paper_protection"] == saved
    assert position["break_even"] is True
    assert Decimal(str(position["stop_loss"])) == Decimal("1.1000")


def test_v5_engine_stale_protection_blocked(proposal, tmp_path):
    from datetime import timedelta
    from decimal import Decimal

    engine, inputs, _, _, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    identity = inputs["identity"]
    store = engine.persistent_store

    previous = store.load_paper_protection(identity=identity)

    store.register_paper_protection(
        identity=identity,
        expected_sequence=previous["sequence"],
        expected_digest=previous["payload_digest"],
        evaluated_at=opening["opened_at"] + timedelta(minutes=1),
        stop_loss=Decimal("1.1000"),
        break_even=True,
    )

    result = engine.update_persistent_protection(
        identity=identity,
        current_price=Decimal("1.1010"),
        evaluated_at=opening["opened_at"] + timedelta(minutes=2),
    )

    assert result is None


@pytest.mark.parametrize(
    "price, reason",
    [
        ("1.0980", "STOP LOSS"),
        ("1.1030", "TAKE PROFIT"),
    ],
)
def test_v5_engine_close_request(
    proposal, tmp_path, price, reason
):
    from datetime import timedelta
    from decimal import Decimal

    engine, inputs, scope, state, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    identity = inputs["identity"]

    result = engine.update_persistent_protection(
        identity=identity,
        current_price=Decimal(price),
        evaluated_at=opening["opened_at"] + timedelta(minutes=1),
    )

    assert result is not None
    assert result["action"] == "CLOSE_REQUEST"
    assert result["reason"] == reason
    assert result["execution_authorized"] is False
    assert result["exit_price"] is None

    assert engine.has_position()

    assert engine.persistent_store.load_latest(**scope) == state


def test_v5_engine_old_observation_blocked(proposal, tmp_path):
    from decimal import Decimal

    engine, inputs, _, _, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    result = engine.update_persistent_protection(
        identity=inputs["identity"],
        current_price=Decimal("1.1010"),
        evaluated_at=opening["opened_at"],
    )

    assert result is None

def v5_automatic_update(engine, inputs, opening, price, minutes):
    from datetime import timedelta
    from decimal import Decimal

    return engine.update_persistent_protection(
        identity=inputs["identity"],
        current_price=Decimal(price),
        evaluated_at=opening["opened_at"] + timedelta(minutes=minutes),
    )


@pytest.mark.parametrize("restart", [False, True])
def test_v5_automatic_break_even(proposal, tmp_path, monkeypatch, restart):
    from decimal import Decimal

    monkeypatch.setattr(
        "Core.position_controller.BREAK_EVEN_BUFFER_PERCENT",
        0.01,
    )

    engine, inputs, scope, state, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    result = v5_automatic_update(
        engine, inputs, opening, "1.1003", 1
    )

    assert result is not None
    assert result["action"] == "UPDATE"
    assert result["status"] == "PROTECTION_PERSISTED"

    saved = engine.persistent_store.load_paper_protection(
        identity=inputs["identity"]
    )

    assert saved["sequence"] == 1
    assert saved["break_even"] is True
    assert saved["stop_loss"] == Decimal("1.1000")

    if restart:
        engine = recovery_engine(engine)

        assert engine.recover_persistent_account(
            account_currency=state.account_currency,
            **scope,
        ) is not None

    position = engine.position_controller.get_position()

    assert position["paper_protection"] == saved
    assert position["break_even"] is True
    assert Decimal(str(position["stop_loss"])) == Decimal("1.1000")


@pytest.mark.parametrize("restart", [False, True])
def test_v5_automatic_trailing(proposal, tmp_path, monkeypatch, restart):
    from decimal import Decimal

    monkeypatch.setattr(
        "Core.position_controller.BREAK_EVEN_BUFFER_PERCENT",
        0.01,
    )

    engine, inputs, scope, state, opening = v5_engine_inputs(
        proposal, tmp_path
    )

    first = v5_automatic_update(
        engine, inputs, opening, "1.1003", 1
    )

    assert first is not None
    assert first["status"] == "PROTECTION_PERSISTED"

    second = v5_automatic_update(
        engine, inputs, opening, "1.1010", 2
    )

    assert second is not None
    assert second["status"] == "PROTECTION_PERSISTED"

    saved = engine.persistent_store.load_paper_protection(
        identity=inputs["identity"]
    )

    assert saved["sequence"] == 2
    assert saved["stop_loss"] == Decimal("1.1005")
    assert saved["break_even"] is True

    if restart:
        engine = recovery_engine(engine)

        assert engine.recover_persistent_account(
            account_currency=state.account_currency,
            **scope,
        ) is not None

    retracement = v5_automatic_update(
        engine, inputs, opening, "1.1008", 3
    )

    assert retracement is not None
    assert retracement["action"] == "HOLD"

    assert engine.persistent_store.load_paper_protection(
        identity=inputs["identity"]
    ) == saved

    position = engine.position_controller.get_position()

    assert Decimal(str(position["stop_loss"])) == Decimal("1.1005")

    close = v5_automatic_update(
        engine, inputs, opening, "1.1004", 4
    )

    assert close is not None
    assert close["action"] == "CLOSE_REQUEST"
    assert close["reason"] == "STOP LOSS"
    assert close["execution_authorized"] is False
    assert engine.has_position()

    assert engine.persistent_store.load_latest(**scope) == state

@pytest.mark.parametrize("restart", [False, True])
def test_v5_automatic_sell(proposal, tmp_path, monkeypatch, restart):
    from decimal import Decimal
    from uuid import uuid4
    from Core.paper_trading_engine import PaperTradingEngine
    from Database.trading_guard_state_store import TradingGuardStateStore

    monkeypatch.setattr(
        "Core.position_controller.BREAK_EVEN_BUFFER_PERCENT",
        0.01,
    )

    engine, inputs, scope, state = persistent_opening_inputs(
        proposal, tmp_path
    )

    store = TradingGuardStateStore.provision(
        tmp_path / "sell-v5.trading-guard.sqlite",
        archive_id=str(uuid4()),
        schema_version=5,
    )

    store.append(state)
    engine.persistent_store = store

    inputs["monetary_context"]["side"] = "SELL"
    inputs["monetary_context"]["stop_loss"] = Decimal("1.1010")
    inputs["take_profit"] = Decimal("1.0980")

    opening = engine.open_persistent_ftmo_trade(**inputs)
    assert opening is not None

    active = PaperTradingEngine(persistent_store=store)
    active.get_balance = engine.get_balance
    active.get_equity = engine.get_equity

    identity = inputs["identity"]

    assert active.activate_persistent_position(
        identity=identity
    ) is not None

    first = v5_automatic_update(
        active, inputs, opening, "1.0997", 1
    )

    assert first is not None
    assert first["status"] == "PROTECTION_PERSISTED"

    saved = store.load_paper_protection(identity=identity)

    assert saved["sequence"] == 1
    assert saved["stop_loss"] == Decimal("1.1000")
    assert saved["break_even"] is True

    second = v5_automatic_update(
        active, inputs, opening, "1.0990", 2
    )

    assert second is not None
    assert second["status"] == "PROTECTION_PERSISTED"

    saved = store.load_paper_protection(identity=identity)

    assert saved["sequence"] == 2
    assert saved["stop_loss"] == Decimal("1.0995")

    if restart:
        active = recovery_engine(active)

        assert active.recover_persistent_account(
            account_currency=state.account_currency,
            **scope,
        ) is not None

    hold = v5_automatic_update(
        active, inputs, opening, "1.0992", 3
    )

    assert hold is not None
    assert hold["action"] == "HOLD"

    assert store.load_paper_protection(
        identity=identity
    ) == saved

    close = v5_automatic_update(
        active, inputs, opening, "1.0996", 4
    )

    assert close is not None
    assert close["action"] == "CLOSE_REQUEST"
    assert close["reason"] == "STOP LOSS"
    assert close["execution_authorized"] is False

    assert active.has_position()
    assert store.load_latest(**scope) == state

@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("scenario", ["BREAKEVEN", "PROFIT", "LOSS"])
def test_v5_monetary_settlement(proposal, tmp_path, monkeypatch, restart, scenario):
    from decimal import Decimal
    from dataclasses import replace
    from Core.paper_trading_engine import PaperTradingEngine

    original = activation_inputs

    def v5_activation(proposal, tmp_path):
        from uuid import uuid4
        from Database.trading_guard_state_store import TradingGuardStateStore

        engine, inputs, scope, state = persistent_opening_inputs(
            proposal, tmp_path
        )

        store = TradingGuardStateStore.provision(
            tmp_path / "settlement-v5.trading-guard.sqlite",
            archive_id=str(uuid4()),
            schema_version=5,
        )

        store.append(state)
        engine.persistent_store = store

        opening = engine.open_persistent_ftmo_trade(**inputs)
        assert opening is not None

        active = PaperTradingEngine(persistent_store=store)
        active.get_balance = engine.get_balance
        active.get_equity = engine.get_equity

        return active, inputs, scope, state, opening

    monkeypatch.setitem(
        globals(), "activation_inputs", v5_activation
    )

    engine, args, scope, state = settlement_inputs(
        proposal, tmp_path
    )

    monkeypatch.setitem(
        globals(), "activation_inputs", original
    )

    identity = args["identity"]

    saved = engine.persistent_store.load_paper_protection(
        identity=identity
    )

    assert saved["sequence"] == 0

    from datetime import timedelta

    trade = args["trade"]
    expected_pnl = Decimal("0")

    if scenario == "PROFIT":
        saved = engine.persistent_store.register_paper_protection(
            identity=identity,
            expected_sequence=saved["sequence"],
            expected_digest=saved["payload_digest"],
            evaluated_at=trade.opened_at + timedelta(seconds=10),
            stop_loss=Decimal("1.1005"),
            break_even=True,
        )

        position = engine.position_controller.get_position()
        position["paper_protection"] = saved
        position["stop_loss"] = float(saved["stop_loss"])
        position["break_even"] = True

        exit_price = Decimal("1.1005")

    elif scenario == "LOSS":
        exit_price = Decimal("1.0990")

    else:
        exit_price = trade.entry_price

    args["trade"] = replace(trade, exit_price=exit_price)

    expected_pnl = (
        (exit_price - trade.entry_price)
        * trade.quantity
        * args["instrument"].price_value_per_quantity
    )

    result = engine.settle_persistent_position(**args)

    assert result is not None
    assert result["net_pnl"] == expected_pnl
    assert result["accounting_state"].revision == state.revision + 1

    history = engine.persistent_store.verify_paper_history(**scope)

    assert history["closure_count"] == 1
    assert history["active_identity"] is None

    if restart:
        engine = recovery_engine(engine)

        recovered = engine.recover_persistent_account(
            account_currency=state.account_currency,
            **scope,
        )

        assert recovered is not None
        assert recovered["balance"] == state.day_start_balance + expected_pnl
    else:
        reconciled = engine.reconcile_persistent_close(
            identity=identity
        )

        assert reconciled is not None
        assert reconciled["status"] == "CLOSE_RECONCILED"

    assert not engine.has_position()

    latest = engine.persistent_store.load_latest(**scope)

    assert latest.revision == state.revision + 1
    assert latest.daily_pnl == expected_pnl
