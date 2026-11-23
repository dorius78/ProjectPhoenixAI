"""Offline safety tests for opening reconciliation."""

from Core.mt5_account_context import MT5AccountContext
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
