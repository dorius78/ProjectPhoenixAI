"""Offline-only tests for synthetic MT5 history normalization."""

from decimal import Decimal
import ast
from pathlib import Path

import pytest

from Core.mt5_deal_evidence_verifier import MT5DealEvidenceVerifier
from Core.mt5_history_evidence_adapter import (
    MT5HistoryEvidenceAdapter,
    MT5HistorySnapshot,
)


SCOPE = "9bd1e18c-bf77-48da-a562-9f5038a6f321"
SERVER = "Synthetic-Demo-Server"
POSITION_ID = "81001"
POSITION_TICKET = "81002"
ORDER_TICKET = "81003"
DEAL_TICKET = "81004"
STAMP = "2026-11-21T10:00:00Z"
_DEFAULT = object()


def raw_deal(*, ticket=DEAL_TICKET, order=ORDER_TICKET,
             position_id=POSITION_ID, position_ticket=POSITION_TICKET,
             volume=0.6, entry="OUT", symbol="EURUSD", time=1795255200,
             **extra):
    row = {
        "ticket": ticket,
        "order": order,
        "position_id": position_id,
        "position_ticket": position_ticket,
        "volume": volume,
        "entry": entry,
        "type": "SELL",
        "symbol": symbol,
        "time": time,
        "time_msc": time * 1000,
    }
    row.update(extra)
    return row


def snapshot(*, deals=_DEFAULT, positions=_DEFAULT, initial=1, closed=0.6, remaining=0.4,
             scope=SCOPE, server=SERVER, position_id=POSITION_ID,
             symbol="EURUSD", snapshot_at=STAMP, history_through=STAMP,
             position_at=STAMP, expected_position_ticket=POSITION_TICKET,
             expected_order_ticket=ORDER_TICKET, request_id=None):
    if deals is _DEFAULT:
        deals = (raw_deal(),)
    if positions is _DEFAULT:
        positions = ({
            "identifier": POSITION_ID,
            "ticket": POSITION_TICKET,
            "symbol": "EURUSD",
            "volume": 0.4,
            "time": 1795255200,
        },)
    close_id = (
        MT5DealEvidenceVerifier.make_close_id(scope, server, str(position_id))
        if scope and server and position_id else None
    )
    return MT5HistorySnapshot(
        close_id=close_id,
        account_scope_id=scope,
        server_id=server,
        position_identifier=position_id,
        symbol=symbol,
        initial_volume=initial,
        history_deals=tuple(deals) if deals is not None else None,
        positions=tuple(positions) if positions is not None else None,
        snapshot_at_utc=snapshot_at,
        history_complete_through_utc=history_through,
        position_snapshot_at_utc=position_at,
        expected_position_ticket=expected_position_ticket,
        expected_order_ticket=expected_order_ticket,
        request_id=request_id,
        declared_closed_volume=closed,
        declared_remaining_volume=remaining,
        broker_retcode=10009,
    )


def test_valid_snapshot_adapts_to_step3_verifier_without_promoting_state():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot())

    assert result.adapter_status == "ADAPTED"
    assert result.verification.status == "CONSISTENT_PARTIAL"
    assert result.verification.closed_volume == Decimal("0.6")
    assert result.close_evidence.deals[0].evidence_status == "SYNTHETIC_UNVERIFIED"
    assert result.source_authenticity == "NOT_AUTHENTICATED_OFFLINE"
    assert result.broker_close_verified is False
    assert result.accounting_committable is False
    assert result.economic_validated is False


def test_empty_or_unavailable_history_is_incomplete():
    adapter = MT5HistoryEvidenceAdapter()
    empty = adapter.adapt(snapshot(deals=()))
    unavailable = adapter.adapt(snapshot(deals=None))
    assert empty.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert unavailable.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert "HISTORY_SNAPSHOT_EMPTY" in empty.issues
    assert "HISTORY_SNAPSHOT_UNAVAILABLE" in unavailable.issues


def test_multiple_out_deals_aggregate_exact_decimal_volumes():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        deals=(raw_deal(ticket="81101", volume=0.25),
               raw_deal(ticket="81102", volume=0.35)),
        closed=Decimal("0.6"), remaining=Decimal("0.4"),
    ))
    assert result.verification.status == "CONSISTENT_PARTIAL"
    assert result.verification.closed_volume == Decimal("0.60")
    assert result.verification.unique_deal_tickets == ("81101", "81102")


def test_identical_duplicate_deal_is_deduplicated():
    row = raw_deal()
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(deals=(row, row)))
    assert result.verification.status == "CONSISTENT_PARTIAL"
    assert result.verification.closed_volume == Decimal("0.6")
    assert result.verification.deduplicated_deal_tickets == (DEAL_TICKET,)


def test_divergent_duplicate_deal_blocks_adaptation():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        deals=(raw_deal(), raw_deal(volume=0.5)), closed=1.1, remaining=0,
    ))
    assert result.adapter_status == "CONFLICTING_SNAPSHOT"
    assert result.verification.status == "CONFLICTING_EVIDENCE"
    assert any("DIVERGENT_DUPLICATE_DEAL" in issue for issue in result.issues)


@pytest.mark.parametrize("override", [
    {"account_scope_id": "other-synthetic-scope"},
    {"server_id": "Other-Synthetic-Server"},
])
def test_deal_scope_or_server_mismatch_is_rejected(override):
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(deals=(raw_deal(**override),)))
    assert result.adapter_status == "CONFLICTING_SNAPSHOT"
    assert "DEAL_ENVELOPE_IDENTITY_MISMATCH:0" in result.issues


def test_missing_position_identifier_is_not_replaced_by_symbol_or_ticket():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        deals=(raw_deal(position_id=None),),
    ))
    assert result.adapter_status == "CONFLICTING_SNAPSHOT"
    assert "DEAL_POSITION_IDENTIFIER_MISSING_OR_INVALID:0" in result.issues


def test_ticket_domains_are_normalized_without_substitution():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot())
    normalized = result.normalized_deals[0]
    assert normalized.deal_ticket == DEAL_TICKET
    assert normalized.order_ticket == ORDER_TICKET
    assert normalized.position_identifier == POSITION_ID
    assert normalized.position_ticket == POSITION_TICKET
    assert result.close_evidence.request_id is None


def test_partial_and_full_volume_are_structurally_distinguished():
    adapter = MT5HistoryEvidenceAdapter()
    partial = adapter.adapt(snapshot())
    full = adapter.adapt(snapshot(
        deals=(raw_deal(volume=1),), positions=(), closed=1, remaining=0,
        expected_position_ticket=None, expected_order_ticket=None,
    ))
    assert partial.verification.status == "CONSISTENT_PARTIAL"
    assert full.verification.status == "CONSISTENT_FULL"
    assert full.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert full.remaining_volume_source == "CALLER_DECLARED"
    assert not full.broker_close_verified


def test_conflicting_remaining_volume_is_not_reconciled_away():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(remaining=0.3))
    assert result.adapter_status == "CONFLICTING_SNAPSHOT"
    assert result.verification.status == "CONFLICTING_EVIDENCE"
    assert "DECLARED_REMAINING_VOLUME_MISMATCH" in result.issues


def test_absent_position_never_implies_zero_remaining_volume():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        deals=(raw_deal(volume=1),), positions=(), closed=1, remaining=None,
        expected_position_ticket=None, expected_order_ticket=None,
    ))
    assert result.position_snapshot_status == "ABSENT"
    assert result.remaining_volume_source == "MISSING"
    assert result.close_evidence.declared_remaining_volume is None
    assert result.verification.status == "INCOMPLETE_EVIDENCE"
    assert result.adapter_status == "INCOMPLETE_SNAPSHOT"


def test_same_symbol_with_different_position_identifier_does_not_match():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(positions=(
        {"identifier": "99999", "ticket": POSITION_TICKET,
         "symbol": "EURUSD", "volume": 0.4},
    ), remaining=None))
    assert result.position_snapshot_status == "ABSENT"
    assert result.remaining_volume_source == "MISSING"
    assert result.adapter_status == "INCOMPLETE_SNAPSHOT"


def test_duplicate_position_identity_or_ticket_mismatch_is_conflicting():
    duplicate = {"identifier": POSITION_ID, "ticket": "81999", "symbol": "EURUSD", "volume": 0.4}
    ambiguous = MT5HistoryEvidenceAdapter().adapt(snapshot(positions=(duplicate, duplicate)))
    mismatch = MT5HistoryEvidenceAdapter().adapt(snapshot(positions=(duplicate,)))
    assert ambiguous.position_snapshot_status == "AMBIGUOUS"
    assert ambiguous.adapter_status == "CONFLICTING_SNAPSHOT"
    assert mismatch.position_snapshot_status == "IDENTITY_CONFLICT"
    assert mismatch.adapter_status == "CONFLICTING_SNAPSHOT"


@pytest.mark.parametrize("entry", ["IN", "INOUT", "OUT_BY", "REVERSAL", 1])
def test_unsupported_deal_entry_semantics_are_not_guessed(entry):
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(deals=(raw_deal(entry=entry),)))
    assert result.adapter_status == "UNSUPPORTED_SNAPSHOT"
    assert result.verification.status == "UNSUPPORTED_DEAL_SEMANTICS"
    assert not result.broker_close_verified


@pytest.mark.parametrize("volume", [0, -0.1, float("nan"), float("inf"), "NaN", "Infinity"])
def test_invalid_deal_volumes_are_rejected(volume):
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(deals=(raw_deal(volume=volume),)))
    assert result.adapter_status == "CONFLICTING_SNAPSHOT"
    assert "DEAL_VOLUME_MISSING_OR_INVALID:0" in result.issues


def test_float_volumes_are_normalized_once_to_decimal_without_float_arithmetic():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        deals=(raw_deal(volume=0.1), raw_deal(ticket="81102", volume=0.2)),
        initial=0.3, closed=0.3, remaining=0,
    ))
    assert result.verification.status == "CONSISTENT_FULL"
    assert result.verification.closed_volume == Decimal("0.3")
    assert all(isinstance(item.volume, Decimal) for item in result.normalized_deals)


@pytest.mark.parametrize("raw_time", [
    "2026-11-21T10:00:00", "2026-11-21T10:00:00+02:00", "bad-time", 0,
])
def test_invalid_or_non_utc_deal_timestamps_are_rejected(raw_time):
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        deals=(raw_deal(time=raw_time, time_msc=1795255200000),),
    ))
    assert result.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert "DEAL_TIMESTAMP_INVALID_OR_MISSING:0" in result.issues


def test_conflicting_time_fields_or_deal_after_cutoff_are_rejected():
    adapter = MT5HistoryEvidenceAdapter()
    mismatch = adapter.adapt(snapshot(deals=(raw_deal(time_msc=1795255201000),)))
    after_cutoff = adapter.adapt(snapshot(
        deals=(raw_deal(time=1795255201, time_msc=1795255201000),),
    ))
    assert mismatch.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert after_cutoff.adapter_status == "CONFLICTING_SNAPSHOT"
    assert "DEAL_AFTER_HISTORY_COVERAGE_CUTOFF:0" in after_cutoff.issues


def test_missing_coverage_or_invalid_snapshot_time_fails_closed():
    adapter = MT5HistoryEvidenceAdapter()
    no_coverage = adapter.adapt(snapshot(history_through=None))
    invalid_snapshot = adapter.adapt(snapshot(snapshot_at="not-a-timestamp"))
    assert no_coverage.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert "HISTORY_COVERAGE_TIMESTAMP_MISSING" in no_coverage.issues
    assert invalid_snapshot.adapter_status == "INCOMPLETE_SNAPSHOT"


def test_missing_tickets_are_not_filled_from_other_ticket_domains():
    adapter = MT5HistoryEvidenceAdapter()
    result = adapter.adapt(snapshot(deals=(raw_deal(
        ticket=None, order=ORDER_TICKET, position_ticket=POSITION_TICKET,
    ),)))
    assert result.adapter_status in {"INCOMPLETE_SNAPSHOT", "CONFLICTING_SNAPSHOT"}
    assert "DEAL_TICKET_MISSING_OR_INVALID:0" in result.issues
    assert result.normalized_deals[0].deal_ticket is None
    missing_order = adapter.adapt(snapshot(deals=(raw_deal(order=None),)))
    missing_position_ticket = adapter.adapt(snapshot(
        deals=(raw_deal(position_ticket=None),),
    ))
    assert missing_order.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert "DEAL_ORDER_TICKET_MISSING_OR_INVALID:0" in missing_order.issues
    assert missing_position_ticket.adapter_status == "INCOMPLETE_SNAPSHOT"
    assert "POSITION_TICKET_MISSING:81004" in missing_position_ticket.issues


def test_malformed_expected_ticket_is_not_silently_dropped():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(
        expected_position_ticket="not-a-ticket",
    ))
    assert result.adapter_status == "CONFLICTING_SNAPSHOT"
    assert "EXPECTED_POSITION_TICKET_INVALID" in result.issues


def test_request_id_is_never_invented_and_hash_is_not_authentication():
    result = MT5HistoryEvidenceAdapter().adapt(snapshot(request_id=None))
    normalized = result.normalized_deals[0]
    assert result.close_evidence.request_id is None
    assert result.verification.request_id_correlation == "NOT_PROVIDED"
    assert len(normalized.content_hash) == 64
    assert normalized.content_hash_origin == "ADAPTER_GENERATED_CONTENT_DIGEST_NOT_AUTHENTICATION"
    assert result.source_authenticity == "NOT_AUTHENTICATED_OFFLINE"


def test_adapter_has_no_broker_mt5_live_journal_or_database_imports():
    source_path = Path("Core/mt5_history_evidence_adapter.py")
    source = ast.parse(source_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(source):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = ("MetaTrader5", "Execution.mt5_broker", "Core.live_trading_engine",
                 "Core.core_system", "Core.mt5_close_state_machine",
                 "Database.mt5_close_journal", "Database.database_manager")
    assert not any(name == prefix or name.startswith(prefix + ".")
                   for name in imported for prefix in forbidden)
    assert imported == {
        "__future__", "dataclasses", "datetime", "decimal", "hashlib",
        "json", "re", "typing", "Core.mt5_deal_evidence_verifier",
    }
