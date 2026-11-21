import ast
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from Core import mt5_session_attestation as module
from Core.mt5_account_context import MT5AccountContext
from Core.mt5_account_scope_binding import MT5AccountScopeBinding, SyntheticBrokerSession
from Core.mt5_session_attestation import SyntheticAttestation, evaluate_attestations


SCOPE, SESSION, RECORD, OTHER = (
    f"00000000-0000-4000-8000-{i:012d}" for i in range(1, 5)
)
T = datetime(2026, 11, 21, tzinfo=timezone.utc)
DAY = timedelta(days=1)
CONTEXT = MT5AccountContext(account_scope_id=SCOPE, server_id="Demo", magic=1,
                            phoenix_symbol="EURUSD", broker_symbol="EURUSD.demo")
BINDING = MT5AccountScopeBinding(context=CONTEXT, expected_session_id=SESSION)
CLAIM = SyntheticAttestation(
    attestation_id=RECORD, origin="SYNTHETIC_FIXTURE",
    session=SyntheticBrokerSession(account_scope_id=SCOPE, session_id=SESSION, server_id="Demo"),
    acquired_at=T-DAY, valid_from=T, valid_until=T+DAY,
)


def check(*records, at=T):
    return evaluate_attestations(BINDING, records, evaluated_at=at).value


@pytest.mark.parametrize("at,status", [
    (T-2*DAY, "FUTURE_ACQUISITION"), (T-DAY, "NOT_YET_VALID"),
    (T, "SYNTHETIC_MATCH"), (T+DAY, "EXPIRED"), (T+2*DAY, "EXPIRED"),
])
def test_utc_boundaries(at, status):
    assert check(CLAIM, at=at) == status


def test_missing():
    assert check() == "MISSING"
    assert check(None) == "INCONSISTENT"


@pytest.mark.parametrize("field,value", [
    ("account_scope_id", OTHER), ("server_id", "demo"), ("session_id", OTHER),
    ("session_id", None),
])
def test_step10_binding_required(field, value):
    assert check(replace(CLAIM, session=replace(CLAIM.session, **{field: value}))) == "INCONSISTENT"


@pytest.mark.parametrize("field,value", [
    ("acquired_at", T.replace(tzinfo=None)), ("valid_from", "yesterday"),
    ("valid_until", T), ("acquired_at", T+DAY), ("origin", "TRUSTED"),
    ("valid_from", T.astimezone(timezone(timedelta(hours=1)))),
])
def test_invalid_claim(field, value):
    with pytest.raises(ValueError):
        replace(CLAIM, **{field: value})


def test_evaluation_time_required_and_utc():
    with pytest.raises(TypeError):
        evaluate_attestations(BINDING, (CLAIM,))
    with pytest.raises(ValueError):
        check(CLAIM, at=T.replace(tzinfo=None))


@pytest.mark.parametrize("status", ["REVOKED", "REPLACED"])
def test_terminal_events_block_later_declarations_in_any_order(status):
    event = replace(CLAIM, disposition=status)
    later = replace(CLAIM, attestation_id=OTHER, valid_until=T+4*DAY)
    assert check(event, later, at=T+2*DAY) == status
    assert check(later, event, at=T+2*DAY) == status


def test_duplicates_and_conflicts_block():
    assert check(CLAIM, replace(CLAIM)) == "DUPLICATE"
    assert check(CLAIM, replace(CLAIM, valid_until=T+2*DAY)) == "CONFLICT"
    assert check(CLAIM, replace(CLAIM, attestation_id=OTHER)) == "CONFLICT"


def test_immutable_allowlisted_claim():
    with pytest.raises(FrozenInstanceError):
        CLAIM.disposition = "AUTHENTICATED"
    assert CLAIM.to_dict() == {
        "attestation_id": RECORD, "session_id": SESSION, "account_scope_id": SCOPE,
        "server_id": "Demo", "position_mode": None, "origin": "SYNTHETIC_FIXTURE",
        "acquired_at": (T-DAY).isoformat(), "valid_from": T.isoformat(),
        "valid_until": (T+DAY).isoformat(), "disposition": "DECLARED",
        "broker_session_verification": "NOT_VERIFIED",
    }


def test_offline_dependencies_only():
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module)
    assert imports <= {"dataclasses", "datetime", "enum", "Core.mt5_account_scope_binding",
                       "Core.mt5_position_identity"}
