import ast
from dataclasses import FrozenInstanceError, replace
import json
from pathlib import Path

import pytest

from Core import mt5_account_scope_binding as binding_module
from Core.mt5_account_context import MT5AccountContext
from Core.mt5_account_scope_binding import MT5AccountScopeBinding, SyntheticBrokerSession


SCOPE = "00000000-0000-4000-8000-000000000001"
SESSION = "00000000-0000-4000-8000-000000000002"
OTHER = "00000000-0000-4000-8000-000000000003"
SERVER = "Synthetic-Demo"


@pytest.fixture
def binding():
    return MT5AccountScopeBinding(
        context=MT5AccountContext(
            account_scope_id=SCOPE, server_id=SERVER, phoenix_symbol="EURUSD",
            broker_symbol="EURUSD.demo", magic=12, position_mode="HEDGING",
        ),
        expected_session_id=SESSION,
    )


@pytest.fixture
def session():
    return SyntheticBrokerSession(
        account_scope_id=SCOPE, server_id=SERVER, session_id=SESSION,
        position_mode="HEDGING",
    )


def test_matching_step9_context_only_attests_structural_consistency(binding, session):
    result = binding.check(session)
    assert result.status == "SYNTHETIC_MATCH"
    assert result.to_dict() == {
        "status": "SYNTHETIC_MATCH", "issues": [],
        "broker_session_verification": "NOT_VERIFIED",
    }
    assert binding.context.to_dict()["scope_provisioning"] == "NOT_IMPLEMENTED"


@pytest.mark.parametrize("field,value,issue", [
    ("account_scope_id", None, "ACCOUNT_SCOPE_ID_MISSING"),
    ("account_scope_id", OTHER, "ACCOUNT_SCOPE_ID_MISMATCH"),
    ("server_id", None, "SERVER_ID_MISSING"),
    ("server_id", "synthetic-demo", "SERVER_ID_MISMATCH"),
    ("session_id", None, "SESSION_ID_MISSING"),
    ("session_id", OTHER, "SESSION_ID_MISMATCH"),
    ("position_mode", None, "POSITION_MODE_MISSING"),
    ("position_mode", "NETTING", "POSITION_MODE_MISMATCH"),
])
def test_binding_blocks_missing_and_discordant_claims(binding, session, field, value, issue):
    result = binding.check(replace(session, **{field: value}))
    assert result.status == "BLOCKED"
    assert result.issues == (issue,)
    assert binding.check(session).status == "SYNTHETIC_MATCH"


def test_unknown_mode_is_allowed_when_the_context_has_no_expectation(binding, session):
    no_mode = replace(binding, context=replace(binding.context, position_mode=None))
    for mode in (None, "NETTING"):
        result = no_mode.check(replace(session, position_mode=mode))
        assert result.status == "SYNTHETIC_MATCH"
        assert result.to_dict()["broker_session_verification"] == "NOT_VERIFIED"


def test_missing_complete_or_untrusted_session_objects_are_not_substituted(binding):
    assert binding.check(None).issues == ("SESSION_MISSING",)
    assert binding.check({"session_id": SESSION}).issues == ("SESSION_NOT_SYNTHETIC",)
    missing = SyntheticBrokerSession(account_scope_id=None, server_id=None, session_id=None)
    assert binding.check(missing).issues == (
        "ACCOUNT_SCOPE_ID_MISSING", "SERVER_ID_MISSING", "SESSION_ID_MISSING",
        "POSITION_MODE_MISSING",
    )


@pytest.mark.parametrize("field,value", [
    ("account_scope_id", "malformed"),
    ("server_id", "invalid server"),
    ("session_id", 123),
    ("session_id", "12345"),
    ("position_mode", "UNKNOWN"),
])
def test_malformed_claims_are_rejected_at_construction(session, field, value):
    with pytest.raises(ValueError, match=field):
        replace(session, **{field: value})


def test_scope_and_expected_session_id_must_be_supplied(binding):
    with pytest.raises(TypeError, match="expected_session_id"):
        MT5AccountScopeBinding(context=binding.context)
    with pytest.raises(ValueError, match="expected_session_id"):
        replace(binding, expected_session_id=None)
    with pytest.raises(ValueError, match="account_scope_id"):
        replace(binding.context, account_scope_id=None)
    with pytest.raises(TypeError, match="MT5AccountContext"):
        replace(binding, context=None)


def test_contracts_are_immutable_and_accept_no_credential_fields(binding, session):
    for obj, field in (
        (binding, "expected_session_id"), (session, "session_id"),
        (binding.check(session), "issues"),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, OTHER)
    with pytest.raises(TypeError, match="login"):
        replace(session, login="synthetic")


def test_serialization_has_a_fixed_allowlist(binding):
    assert json.loads(json.dumps(binding.to_dict())) == {
        "account_scope_id": SCOPE,
        "server_id": SERVER,
        "expected_session_id": SESSION,
        "position_mode": "HEDGING",
        "session_source": "DECLARED_SYNTHETIC",
        "broker_session_verification": "NOT_VERIFIED",
    }


def test_module_has_no_operational_imports_or_protected_state_outputs():
    source = Path(binding_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module)
    assert imports <= {
        "__future__", "dataclasses", "typing",
        "Core.mt5_account_context", "Core.mt5_position_identity",
    }
    literals = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                and isinstance(node.value, str)}
    assert literals.isdisjoint({"PARTIALLY_CLOSED", "BROKER_CLOSED_VERIFIED", "COMMITTED", "VALIDATED"})
