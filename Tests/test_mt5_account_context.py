import ast
from dataclasses import FrozenInstanceError, replace
import json
from pathlib import Path

import pytest

from Core import mt5_account_context
from Core.mt5_account_context import MT5AccountContext
from Core.mt5_identity_journal_adapter import to_journal_identity
from Core.mt5_position_identity import MT5PositionIdentity
from Database.mt5_close_journal import MT5CloseJournal


SCOPE = "00000000-0000-4000-8000-000000000001"
OTHER_SCOPE = "00000000-0000-4000-8000-000000000002"


@pytest.fixture
def context():
    return MT5AccountContext(
        account_scope_id=SCOPE,
        server_id="Synthetic-Demo",
        phoenix_symbol="EURUSD",
        broker_symbol="EURUSD.demo",
        magic=260813,
    )


@pytest.fixture
def identity():
    return MT5PositionIdentity(
        account_scope_id=SCOPE,
        server_id="Synthetic-Demo",
        position_identifier=801,
        position_ticket=901,
        symbol="EURUSD.demo",
        magic=260813,
    )


def test_valid_context_serializes_only_contract_fields(context):
    payload = context.to_dict()
    assert json.loads(json.dumps(payload)) == {
        "account_scope_id": SCOPE,
        "server_id": "Synthetic-Demo",
        "phoenix_symbol": "EURUSD",
        "broker_symbol": "EURUSD.demo",
        "magic": 260813,
        "position_mode": None,
        "scope_status": "STRUCTURALLY_VALID",
        "scope_provisioning": "NOT_IMPLEMENTED",
        "broker_session_verification": "NOT_VERIFIED",
        "position_mode_verification": "NOT_VERIFIED",
    }


@pytest.mark.parametrize("field,value", [
    ("account_scope_id", None),
    ("account_scope_id", "invalid-uuid"),
    ("account_scope_id", "00000000-0000-0000-0000-000000000000"),
    ("server_id", None),
    ("server_id", "Synthetic Demo"),
    ("phoenix_symbol", None),
    ("phoenix_symbol", "EUR/USD"),
    ("broker_symbol", None),
    ("broker_symbol", ""),
    ("magic", None),
    ("magic", True),
    ("magic", -1),
    ("magic", "260813"),
    ("position_mode", "UNKNOWN"),
])
def test_invalid_or_missing_context_fields_are_rejected(context, field, value):
    with pytest.raises(ValueError, match=field):
        replace(context, **{field: value})


@pytest.mark.parametrize("mode", ["NETTING", "HEDGING"])
def test_explicit_position_mode_remains_unverified(context, mode):
    payload = replace(context, position_mode=mode).to_dict()
    assert payload["position_mode"] == mode
    assert payload["position_mode_verification"] == "NOT_VERIFIED"
    assert payload["broker_session_verification"] == "NOT_VERIFIED"


@pytest.mark.parametrize("identity_field,value,context_field", [
    ("account_scope_id", OTHER_SCOPE, "account_scope_id"),
    ("server_id", "synthetic-demo", "server_id"),
    ("symbol", "EURUSD", "broker_symbol"),
    ("magic", 260814, "magic"),
])
def test_mismatch_blocks_preparation(context, identity, identity_field, value, context_field):
    different = replace(identity, **{identity_field: value})
    with pytest.raises(ValueError, match=f"mismatch: {context_field}"):
        context.to_journal_identity(different)


@pytest.mark.parametrize("changes", [
    {"position_ticket": None}, {"resolver_status": "AMBIGUOUS"},
    {"resolver_status": "UNRESOLVED"},
])
def test_matching_context_cannot_promote_incomplete_identity(context, identity, changes):
    with pytest.raises(ValueError, match="complete MT5"):
        context.require_matching_identity(replace(identity, **changes))


def test_context_is_immutable(context):
    with pytest.raises(FrozenInstanceError):
        context.magic = 0


def test_matching_context_feeds_step8_with_explicit_phoenix_symbol(context, identity):
    context.require_matching_identity(identity)
    fields = context.to_journal_identity(identity)
    assert fields == to_journal_identity(identity, phoenix_symbol="EURUSD")
    assert fields["broker_symbol"] == "EURUSD.demo"

    # The canonical symbol comes directly from the caller, even for aliases.
    other = replace(context, phoenix_symbol="EUR-USD").to_journal_identity(identity)
    assert other == {**fields, "symbol": "EUR-USD"}

    # Check the V10 identity key without creating a workflow.
    key = (fields["account_scope_id"], fields["server_id"], fields["position_identifier"])
    assert MT5CloseJournal.make_close_id(*key) == MT5CloseJournal.make_close_id(*identity.stable_key)


def test_context_imports_only_offline_contracts_and_standard_library():
    source = Path(mt5_account_context.__file__).read_text(encoding="utf-8")
    imports = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module)
    assert imports <= {
        "__future__", "dataclasses", "typing",
        "Core.mt5_identity_journal_adapter", "Core.mt5_position_identity",
    }
