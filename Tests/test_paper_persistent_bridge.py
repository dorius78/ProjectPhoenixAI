from unittest.mock import Mock
from uuid import uuid4

import pytest

from Core.paper_decision_bridge import PaperDecisionBridge
from Core.paper_position_identity import PaperPositionIdentity


@pytest.fixture
def bridge():
    obj = PaperDecisionBridge.__new__(PaperDecisionBridge)
    obj._persistent_scope = {
        "account_scope_id": str(uuid4()),
        "server_id": "PAPER-TEST",
        "account_currency": "USD",
    }
    obj.paper_engine = Mock()
    obj.provider = Mock()
    return obj


@pytest.fixture
def identity(bridge):
    return PaperPositionIdentity(
        **bridge._persistent_scope,
        position_id=str(uuid4()),
    )


@pytest.mark.parametrize("method", [
    "run_once",
    "run_loop",
    "_open_paper_trade",
])
def test_legacy_paths_blocked(bridge, method):
    args = ({},) if method == "_open_paper_trade" else ()
    with pytest.raises(RuntimeError, match="PERSISTENT_OFFLINE_PATH_REQUIRED"):
        getattr(bridge, method)(*args)
    assert not bridge.provider.mock_calls
    assert not bridge.paper_engine.mock_calls


@pytest.mark.parametrize("field,value", [
    ("account_scope_id", None),
    ("server_id", "OTHER-SERVER"),
    ("account_currency", "EUR"),
])
def test_foreign_identity_blocked(bridge, field, value):
    scope = dict(bridge._persistent_scope)
    scope[field] = value if value is not None else str(uuid4())
    foreign = PaperPositionIdentity(
        **scope, position_id=str(uuid4()),
    )
    assert bridge.update_persistent_trade(
        identity=foreign, current_price=None, evaluated_at=None,
    ) is None
    assert bridge.open_persistent_trade(
        identity=foreign, ftmo_context={},
        monetary_context={}, take_profit=None,
    ) is None
    assert bridge.settle_persistent_trade(
        identity=foreign, trade=None,
        instrument=None, costs=None, conversions=None,
    ) is None
    assert not bridge.paper_engine.mock_calls


@pytest.mark.parametrize("activation", [True, False])
def test_opening_activation(bridge, identity, activation):
    engine = bridge.paper_engine
    engine.open_persistent_ftmo_trade.return_value = {"opening": True}
    engine.activate_persistent_position.return_value = (
        {"position": True} if activation else None
    )
    result = bridge.open_persistent_trade(
        identity=identity, ftmo_context={},
        monetary_context={}, take_profit=None,
    )
    assert result["status"] == (
        "PERSISTENT_ACTIVE" if activation else "RECOVERY_REQUIRED"
    )
    assert result["execution_authorized"] is False
    engine.activate_persistent_position.assert_called_once_with(
        identity=identity,
    )


def test_rejected_opening(bridge, identity):
    engine = bridge.paper_engine
    engine.open_persistent_ftmo_trade.return_value = None
    assert bridge.open_persistent_trade(
        identity=identity, ftmo_context={},
        monetary_context={}, take_profit=None,
    ) is None
    engine.activate_persistent_position.assert_not_called()


@pytest.mark.parametrize("action", ["HOLD", "UPDATE", "CLOSE_REQUEST"])
def test_protection_delegation(bridge, identity, action):
    engine = bridge.paper_engine
    engine.update_persistent_protection.return_value = {"action": action}
    result = bridge.update_persistent_trade(
        identity=identity, current_price="price", evaluated_at="time",
    )
    assert result["action"] == action
    engine.update_persistent_protection.assert_called_once_with(
        identity=identity, current_price="price", evaluated_at="time",
    )


@pytest.mark.parametrize("reconciled", [True, False])
def test_settlement_reconciliation(bridge, identity, reconciled):
    engine = bridge.paper_engine
    engine.settle_persistent_position.return_value = {"settled": True}
    engine.reconcile_persistent_close.return_value = (
        {"balance": 10000} if reconciled else None
    )
    result = bridge.settle_persistent_trade(
        identity=identity, trade=None,
        instrument=None, costs=None, conversions=None,
    )
    assert result["status"] == (
        "CLOSE_RECONCILED" if reconciled else "RECOVERY_REQUIRED"
    )
    assert result["execution_authorized"] is False
    engine.reconcile_persistent_close.assert_called_once_with(
        identity=identity,
    )


def test_rejected_settlement(bridge, identity):
    engine = bridge.paper_engine
    engine.settle_persistent_position.return_value = None
    assert bridge.settle_persistent_trade(
        identity=identity, trade=None,
        instrument=None, costs=None, conversions=None,
    ) is None
    engine.reconcile_persistent_close.assert_not_called()


def test_rollover_delegation(bridge):
    engine = bridge.paper_engine
    event = object()
    bridge.rollover_persistent_account(event=event)
    engine.reconcile_persistent_rollover.assert_called_once_with(
        store=engine.persistent_store,
        event=event,
        **bridge._persistent_scope,
    )
