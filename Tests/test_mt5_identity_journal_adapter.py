import ast
from dataclasses import replace
import json
from pathlib import Path

import pytest

from Core import mt5_identity_journal_adapter as adapter
from Core.mt5_deal_evidence_verifier import MT5DealEvidenceVerifier
from Core.mt5_position_identity import MT5PositionIdentity
from Database.mt5_close_journal import MT5CloseJournal


@pytest.fixture
def identity():
    return MT5PositionIdentity(
        account_scope_id="00000000-0000-4000-8000-000000000001",
        server_id="Synthetic-Demo",
        position_identifier=2**64 - 1,
        position_ticket=903,
        order_ticket=701,
        deal_ticket=702,
        symbol="EURUSD.demo",
        magic=260813,
        resolver_status="RESOLVED",
    )


def test_complete_identity_exports_only_v10_workflow_identity_fields(identity):
    result = adapter.to_journal_identity(identity, phoenix_symbol="EURUSD")
    expected = {
        "account_scope_id": identity.account_scope_id,
        "server_id": "Synthetic-Demo",
        "position_identifier": "18446744073709551615",
        "position_ticket": "903",
        "opening_order_ticket": "701",
        "opening_deal_ticket": "702",
        "symbol": "EURUSD",
        "broker_symbol": "EURUSD.demo",
        "magic": 260813,
    }
    assert json.loads(json.dumps(result)) == expected


@pytest.mark.parametrize("field", [
    "account_scope_id", "server_id", "position_identifier", "position_ticket",
    "magic", "symbol",
])
def test_missing_required_identity_field_blocks_conversion(identity, field):
    with pytest.raises(ValueError, match="complete MT5"):
        adapter.to_journal_identity(replace(identity, **{field: None}), phoenix_symbol="EURUSD")


@pytest.mark.parametrize("status", ["AMBIGUOUS", "UNRESOLVED"])
def test_unresolved_identity_with_full_fields_still_blocks_conversion(identity, status):
    with pytest.raises(ValueError, match="complete MT5"):
        adapter.to_journal_identity(
            replace(identity, resolver_status=status), phoenix_symbol="EURUSD"
        )


@pytest.mark.parametrize("field,key", [
    ("order_ticket", "opening_order_ticket"), ("deal_ticket", "opening_deal_ticket"),
])
def test_missing_optional_ticket_stays_none(identity, field, key):
    fields = adapter.to_journal_identity(
        replace(identity, **{field: None}), phoenix_symbol="EURUSD"
    )
    assert fields[key] is None


@pytest.mark.parametrize("symbol", [None, "", " EURUSD", "EUR/USD", "a" * 129, 42])
def test_invalid_phoenix_symbol_is_rejected(identity, symbol):
    with pytest.raises(ValueError, match="phoenix_symbol"):
        adapter.to_journal_identity(identity, phoenix_symbol=symbol)


def test_phoenix_symbol_argument_is_required(identity):
    with pytest.raises(TypeError, match="phoenix_symbol"):
        adapter.to_journal_identity(identity)


def test_magic_outside_storage_range_is_rejected(identity):
    with pytest.raises(ValueError, match="SQLite INTEGER"):
        adapter.to_journal_identity(replace(identity, magic=2**63), phoenix_symbol="EURUSD")


def test_stable_key_is_shared_by_journal_and_verifier(identity):
    def parts(item):
        fields = adapter.to_journal_identity(item, phoenix_symbol="EURUSD")
        return fields["account_scope_id"], fields["server_id"], fields["position_identifier"]

    key = parts(identity)
    assert (key[0], key[1], int(key[2])) == identity.stable_key
    close_id = MT5CloseJournal.make_close_id(*key)
    assert close_id == MT5DealEvidenceVerifier.make_close_id(*key)
    assert parts(replace(identity, position_ticket=999)) == key
    assert MT5CloseJournal.make_close_id(*parts(replace(
        identity, account_scope_id="00000000-0000-4000-8000-000000000002"
    ))) != close_id
    assert MT5CloseJournal.make_close_id(*parts(replace(identity, server_id="Other"))) != close_id


def test_synthetic_workflow_is_accepted_by_v10_without_promotion(identity):
    fields = adapter.to_journal_identity(identity, phoenix_symbol="EURUSD")
    with MT5CloseJournal(":memory:") as journal:
        close_id = journal.create_workflow(
            **fields, initial_volume="1", created_at_utc="2026-11-21T10:00:00Z"
        )
        workflow = journal.get_workflow(close_id)
        assert {key: workflow[key] for key in fields} == fields
        assert workflow["workflow_state"] == "OPEN"
        assert workflow["accounting_status"] == "NOT_READY"
        assert workflow["economic_validation"] == "NOT_VALIDATED"
        evidence_status = journal.connection.execute(
            "SELECT evidence_status FROM mt5_close_events WHERE close_id = ?", (close_id,)
        ).fetchone()[0]
        assert evidence_status == "SYNTHETIC_UNVERIFIED"


def test_adapter_imports_only_identity_model_and_standard_library():
    source = Path(adapter.__file__).read_text(encoding="utf-8")
    imports = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module)
    assert imports <= {"__future__", "re", "typing", "Core.mt5_position_identity"}
