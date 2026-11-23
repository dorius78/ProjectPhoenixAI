"""Offline safety tests for opening reconciliation."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_opening_reconciliation import (
    OpeningArchiveBinding, SyntheticOpeningFill, SyntheticOpeningHistory, correlate_opening_history,
)
from Core.mt5_opening_reconciliation import MT5OpeningReconciliation


def make_context():
    return MT5AccountContext(
        account_scope_id="00000000-0000-4000-8000-000000000001",
        server_id="fixture-server",
        phoenix_symbol="EURUSD",
        broker_symbol="EURUSD.fixture",
        magic=260813,
    )


def make_intent(**changes):
    context = make_context()
    return {
        "state": "SUBMISSION_UNKNOWN",
        "account_scope_id": context.account_scope_id,
        "server_id": context.server_id,
        "phoenix_symbol": context.phoenix_symbol,
        "broker_symbol": context.broker_symbol,
        "magic": str(context.magic),
        **changes,
    }


def test_missing_intent_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), None, None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "MISSING_INTENT"
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_missing_position_identity_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), make_intent(), None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "MISSING_POSITION_IDENTITY"
    assert result.release_authorized is False


def test_account_mismatch_is_blocked():
    intent = make_intent(
        account_scope_id="00000000-0000-4000-8000-000000000099"
    )
    result = MT5OpeningReconciliation.evaluate(
        make_context(), intent, None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "INTENT_CONTEXT_MISMATCH"
    assert result.release_authorized is False


def test_invalid_intent_state_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), make_intent(state="NOT_SENT"), None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "INVALID_INTENT_STATE"


def test_server_mismatch_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), make_intent(server_id="other-server"), None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "INTENT_CONTEXT_MISMATCH"


def test_magic_mismatch_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), make_intent(magic="999999"), None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "INTENT_MAGIC_MISMATCH"


def test_invalid_intent_type_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), [], None
    )
    assert result.status == "BLOCKED"
    assert result.reason == "MISSING_INTENT"


from Core.mt5_position_identity import MT5PositionIdentity


def make_identity(**changes):
    context = make_context()
    values = {
        "account_scope_id": context.account_scope_id,
        "server_id": context.server_id,
        "position_identifier": 700,
        "position_ticket": 701,
        "order_ticket": 702,
        "deal_ticket": 703,
        "symbol": context.broker_symbol,
        "magic": context.magic,
        "resolver_status": "RESOLVED",
    }
    values.update(changes)
    return MT5PositionIdentity(**values)


def test_complete_synthetic_match_never_authorizes_release():
    result = MT5OpeningReconciliation.evaluate(
        make_context(), make_intent(), make_identity()
    )
    assert result.status == "SYNTHETIC_MATCH"
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_incomplete_identity_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(),
        make_intent(),
        make_identity(position_ticket=None),
    )
    assert result.status == "BLOCKED"
    assert result.reason == "INCOMPLETE_POSITION_IDENTITY"


def test_ambiguous_identity_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(),
        make_intent(),
        make_identity(resolver_status="AMBIGUOUS"),
    )
    assert result.status == "BLOCKED"
    assert result.release_authorized is False


def test_order_ticket_mismatch_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(),
        make_intent(order_ticket="999"),
        make_identity(),
    )
    assert result.status == "BLOCKED"
    assert result.reason == "IDENTIFIER_MISMATCH"


def test_position_identifier_mismatch_is_blocked():
    result = MT5OpeningReconciliation.evaluate(
        make_context(),
        make_intent(position_identifier="999"),
        make_identity(),
    )
    assert result.status == "BLOCKED"
    assert result.reason == "IDENTIFIER_MISMATCH"


T = datetime(2026, 11, 23, tzinfo=timezone.utc)
STEP = timedelta(seconds=1)
ARCHIVE = "00000000-0000-4000-8000-000000000011"
INTENT = "00000000-0000-4000-8000-000000000012"


def opening_case():
    context = make_context()
    binding = OpeningArchiveBinding(ARCHIVE, context.account_scope_id, context.server_id)
    position = make_identity()
    fill = SyntheticOpeningFill(702, 703, 700, context.broker_symbol, context.magic,
                                "IN", "BUY", 2, T + STEP)
    history = SyntheticOpeningHistory(binding, INTENT, T, T+3*STEP, T+3*STEP,
                                      True, 5, (fill, replace(fill, deal_ticket=704, volume_steps=3)),
                                      (position,))
    intent = make_intent(intent_id=INTENT, prepared_at=T.isoformat(), observed_at=(T+2*STEP).isoformat(),
                         order_ticket="702", deal_ticket=None, position_ticket=None, position_identifier="700")
    return context, binding, intent, history


def test_history_multifill_and_replay_are_deterministic():
    ctx, binding, intent, h = opening_case()
    first, second = h.fills
    result = correlate_opening_history(ctx, binding, intent, h)
    assert result.status == "SYNTHETIC_MATCH"
    assert result.deal_tickets == (703, 704)
    assert not result.broker_verified and not result.release_authorized
    assert correlate_opening_history(ctx, binding, intent, replace(h, fills=(second, first, second))) == result
    assert correlate_opening_history(ctx, binding, dict(intent, order_ticket=None, deal_ticket="704"), h) == result


@pytest.mark.parametrize("change", [
    lambda h: replace(h, positions=()), lambda h: replace(h, fills=()),
    lambda h: replace(h, positions=h.positions*2), lambda h: replace(h, all_pages_read=False),
    lambda h: replace(h, history_from=T+STEP), lambda h: replace(h, complete_through=T+STEP),
    lambda h: replace(h, snapshot_at=T.replace(tzinfo=None)),
    lambda h: replace(h, intent_id=ARCHIVE),
    lambda h: replace(h, binding=replace(h.binding, archive_id=INTENT)),
    lambda h: replace(h, binding=replace(h.binding, server_id="other")),
    lambda h: replace(h, binding=replace(h.binding, account_scope_id=INTENT)),
    lambda h: replace(h, fills=h.fills+(replace(h.fills[0], volume_steps=3),)),
    lambda h: replace(h, fills=(h.fills[0], replace(h.fills[1], order_ticket=999))),
    lambda h: replace(h, fills=(replace(h.fills[0], entry="INOUT"), h.fills[1])),
    lambda h: replace(h, fills=(replace(h.fills[0], at=T-STEP), h.fills[1])),
    lambda h: replace(h, fills=(replace(h.fills[0], magic=0), h.fills[1])),
    lambda h: replace(h, order_volume_steps=6),
    lambda h: replace(h, positions=(replace(h.positions[0], position_identifier=999),)),
    lambda h: replace(h, positions=(replace(h.positions[0], deal_ticket=999),)),
])
def test_inconclusive_history_never_releases(change):
    ctx, binding, intent, h = opening_case()
    result = correlate_opening_history(ctx, binding, intent, change(h))
    assert result.status == "BLOCKED"
    assert not result.broker_verified and not result.release_authorized


@pytest.mark.parametrize("changes", [
    {"order_ticket": None}, {"order_ticket": "999"}, {"deal_ticket": "999"},
    {"position_ticket": "700"}, {"position_identifier": "701"}, {"intent_id": None},
    {"observed_at": None}, {"observed_at": (T-STEP).isoformat()}, {"server_id": "other"},
])
def test_recovered_intent_needs_consistent_execution_anchor(changes):
    ctx, binding, intent, h = opening_case()
    result = correlate_opening_history(ctx, binding, dict(intent, **changes), h)
    assert result.status == "BLOCKED"
    assert not result.release_authorized and not result.broker_verified


@pytest.mark.parametrize("state", ["PREPARED", "ACCEPTED", "SUBMISSION_UNKNOWN"])
def test_recovery_keeps_sqlite_balance_and_guard_unchanged(tmp_path, state):
    from Core.portfolio_manager import PortfolioManager
    from Core.trading_guard import TradingGuard
    from Database.mt5_opening_intent_store import MT5OpeningIntentStore

    ctx, binding, _, h = opening_case()
    path = tmp_path / "fixture.mt5-openings.sqlite"
    kwargs = dict(archive_id=ARCHIVE, account_scope_id=ctx.account_scope_id, server_id=ctx.server_id)
    store = MT5OpeningIntentStore.provision(path, **kwargs)
    store.prepare(ctx, intent_id=INTENT)
    if state != "PREPARED":
        store.record_outcome(INTENT, state, order_ticket=702)
    reopened = MT5OpeningIntentStore(path, **kwargs)
    intent = reopened.recover()
    original = deepcopy(intent)
    start = datetime.fromisoformat(intent["prepared_at"])
    end = datetime.fromisoformat(intent["observed_at"] or intent["prepared_at"]) + STEP
    history = replace(h, history_from=start, snapshot_at=end, complete_through=end,
                      fills=tuple(replace(fill, at=start) for fill in h.fills))
    portfolio = PortfolioManager()
    balance = portfolio.get_balance()
    guard = TradingGuard(balance)
    guard.register_trade(-1, balance)
    counters = deepcopy(vars(guard))
    for observation in (replace(history, positions=()), replace(history, all_pages_read=False), history):
        result = correlate_opening_history(ctx, binding, intent, observation)
        matched = observation is history and state != "PREPARED"
        assert result.status == ("SYNTHETIC_MATCH" if matched else "BLOCKED")
        assert not result.broker_verified and not result.release_authorized
        assert intent == original == reopened.recover()
        assert portfolio.get_balance() == balance and vars(guard) == counters
