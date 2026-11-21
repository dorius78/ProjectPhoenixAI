import ast
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

import Core.mt5_position_identity as identity_module
from Core.mt5_position_identity import MT5PositionIdentity


SCOPE_A = "00000000-0000-4000-8000-000000000001"
SCOPE_B = "00000000-0000-4000-8000-000000000002"


def complete_identity(**overrides):
    values = {
        "account_scope_id": SCOPE_A,
        "server_id": "Demo-Server-1",
        "position_identifier": 801,
        "position_ticket": 901,
        "order_ticket": 701,
        "deal_ticket": 702,
        "symbol": "EURUSD",
        "magic": 260813,
    }
    values.update(overrides)
    return MT5PositionIdentity(**values)


def test_complete_identity_has_separate_domains_and_stable_key():
    identity = complete_identity()

    assert UUID(identity.account_scope_id).int != 0
    assert identity.state == "COMPLETE"
    assert identity.is_complete is True
    assert identity.position_identifier == 801
    assert identity.position_ticket == 901
    assert identity.order_ticket == 701
    assert identity.deal_ticket == 702
    assert identity.stable_key == (SCOPE_A, "Demo-Server-1", 801)


def test_order_and_deal_tickets_are_optional_and_never_substituted():
    identity = complete_identity(order_ticket=None, deal_ticket=None)

    assert identity.is_complete is True
    assert identity.position_identifier == 801
    assert identity.position_ticket == 901
    assert identity.order_ticket is None
    assert identity.deal_ticket is None


@pytest.mark.parametrize(
    "field",
    [
        "account_scope_id",
        "server_id",
        "position_identifier",
        "position_ticket",
        "symbol",
        "magic",
    ],
)
def test_missing_required_field_makes_identity_incomplete(field):
    identity = complete_identity(**{field: None})

    assert identity.state == "INCOMPLETE"
    assert identity.is_complete is False
    assert field in identity.missing_fields


def test_missing_position_identifier_has_no_stable_key():
    identity = complete_identity(position_identifier=None)

    assert identity.state == "INCOMPLETE"
    assert identity.stable_key is None


def test_missing_position_ticket_keeps_stable_key_but_not_operational_completeness():
    identity = complete_identity(position_ticket=None)

    assert identity.state == "INCOMPLETE"
    assert identity.stable_key == (SCOPE_A, "Demo-Server-1", 801)
    assert "position_ticket" in identity.missing_fields


@pytest.mark.parametrize(
    "field,value",
    [
        ("position_identifier", 0),
        ("position_identifier", -1),
        ("position_identifier", True),
        ("position_identifier", 801.0),
        ("position_identifier", "801"),
        ("position_ticket", 0),
        ("position_ticket", False),
        ("order_ticket", -1),
        ("order_ticket", "701"),
        ("deal_ticket", 0),
        ("deal_ticket", 702.0),
    ],
)
def test_invalid_ticket_or_identifier_is_rejected(field, value):
    with pytest.raises(ValueError):
        complete_identity(**{field: value})


@pytest.mark.parametrize(
    "value",
    ["not-a-uuid", "00000000-0000-0000-0000-000000000000", 7],
)
def test_account_scope_must_be_an_explicit_canonical_opaque_uuid(value):
    with pytest.raises(ValueError):
        complete_identity(account_scope_id=value)


@pytest.mark.parametrize("field", ["server_id", "symbol"])
@pytest.mark.parametrize("value", ["", "has space", "bad/path"])
def test_server_and_symbol_require_safe_explicit_tokens(field, value):
    with pytest.raises(ValueError):
        complete_identity(**{field: value})


@pytest.mark.parametrize("value", [True, -1, 260813.0, "260813"])
def test_magic_must_be_a_nonnegative_integer(value):
    with pytest.raises(ValueError):
        complete_identity(magic=value)


def test_ticket_change_does_not_change_position_identifier_or_stable_key():
    before = complete_identity(position_ticket=901)
    after = replace(before, position_ticket=999)

    assert before.position_identifier == after.position_identifier == 801
    assert before.position_ticket != after.position_ticket
    assert before.stable_key == after.stable_key


def test_equal_or_changed_ticket_values_do_not_define_position_identity():
    left = complete_identity(position_identifier=801, position_ticket=801)
    right = complete_identity(position_identifier=802, position_ticket=801)

    assert left.position_ticket == right.position_ticket
    assert left.stable_key != right.stable_key


def test_equal_symbol_with_different_position_identifier_is_not_same_identity():
    first = complete_identity(symbol="EURUSD", position_identifier=801)
    second = complete_identity(symbol="EURUSD", position_identifier=802)

    assert first.symbol == second.symbol
    assert first.stable_key != second.stable_key


def test_scope_and_server_are_part_of_the_stable_key():
    base = complete_identity()
    other_scope = replace(base, account_scope_id=SCOPE_B)
    other_server = replace(base, server_id="Demo-Server-2")

    assert base.stable_key != other_scope.stable_key
    assert base.stable_key != other_server.stable_key


def test_step6_resolver_result_is_adapted_without_guessing_context():
    resolution = SimpleNamespace(
        status="RESOLVED",
        position_identifier=801,
        position_ticket=901,
        order_ticket=701,
        deal_ticket=702,
        reason=None,
    )

    identity = MT5PositionIdentity.from_resolution(
        resolution,
        account_scope_id=SCOPE_A,
        server_id="Demo-Server-1",
        symbol="EURUSD",
        magic=260813,
    )

    assert identity.is_complete is True
    assert identity.position_identifier == resolution.position_identifier
    assert identity.position_ticket == resolution.position_ticket
    assert identity.order_ticket == resolution.order_ticket
    assert identity.deal_ticket == resolution.deal_ticket


def test_step6_unresolved_and_ambiguous_statuses_are_not_promoted():
    unresolved = SimpleNamespace(
        status="UNRESOLVED", position_identifier=801, position_ticket=901,
        order_ticket=701, deal_ticket=702, reason="OPEN_POSITION_NOT_FOUND",
    )
    ambiguous = SimpleNamespace(
        status="AMBIGUOUS", position_identifier=801, position_ticket=901,
        order_ticket=701, deal_ticket=702, reason="DUPLICATE_POSITION_IDENTIFIER",
    )

    incomplete = MT5PositionIdentity.from_resolution(
        unresolved, account_scope_id=SCOPE_A, server_id="Demo-Server-1",
        symbol="EURUSD", magic=260813,
    )
    conflicted = MT5PositionIdentity.from_resolution(
        ambiguous, account_scope_id=SCOPE_A, server_id="Demo-Server-1",
        symbol="EURUSD", magic=260813,
    )

    assert incomplete.state == "INCOMPLETE"
    assert conflicted.state == "AMBIGUOUS"


def test_incomplete_resolver_result_does_not_fill_context_or_generate_scope():
    identity = MT5PositionIdentity.from_resolution(
        None, account_scope_id=None, server_id=None, symbol=None, magic=None,
    )

    assert identity.account_scope_id is None
    assert identity.server_id is None
    assert identity.position_identifier is None
    assert identity.state == "INCOMPLETE"


def test_model_is_immutable():
    identity = complete_identity()

    with pytest.raises(FrozenInstanceError):
        identity.position_ticket = 902


def test_safe_serialization_is_allowlisted_and_deterministic():
    identity = complete_identity()
    payload = identity.to_dict()
    serialized = identity.to_json()

    assert payload["schema_version"] == 1
    assert payload["identity_state"] == "COMPLETE"
    assert payload["position_identifier"] == 801
    assert payload["position_ticket"] == 901
    assert payload["order_ticket"] == 701
    assert payload["deal_ticket"] == 702
    assert set(payload) == {
        "schema_version", "identity_state", "account_scope_id", "server_id",
        "position_identifier", "position_ticket", "order_ticket", "deal_ticket",
        "symbol", "magic", "resolver_status", "resolver_reason", "missing_fields",
    }
    assert identity.to_json() == serialized
    assert '"account_number"' not in serialized
    assert '"password"' not in serialized
    assert '"token"' not in serialized


def test_identity_module_has_no_operational_or_database_imports():
    module_path = Path(identity_module.__file__)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)

    prohibited = (
        "MetaTrader5", "Execution", "Database", "Core.live_trading_engine",
        "Core.core_system", "Core.position_controller",
    )
    assert not any(
        name == prefix or name.startswith(prefix + ".")
        for name in imported for prefix in prohibited
    )
    assert "MT5Broker" not in module_path.read_text(encoding="utf-8")
