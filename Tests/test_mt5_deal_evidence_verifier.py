from decimal import Decimal
import ast

import pytest

from Core.mt5_deal_evidence_verifier import (
    CloseEvidence,
    DealEvidence,
    MT5DealEvidenceVerifier,
)


SCOPE = "91f183ca-71e8-4fb2-9eec-8774ca10e1bd"
SERVER = "Synthetic-Demo-Server"
POSITION_ID = "70001"
POSITION_TICKET = "70002"
ORDER_TICKET = "70003"
DEAL_TICKET = "70004"
HASH_A = "a" * 64
HASH_B = "b" * 64


def deal(*, ticket=DEAL_TICKET, position_id=POSITION_ID, scope=SCOPE, server=SERVER,
         volume="1", entry="OUT", pos_ticket=POSITION_TICKET, order_ticket=ORDER_TICKET,
         source_hash=HASH_A, evidence_status="SYNTHETIC_UNVERIFIED", symbol="EURUSD"):
    return DealEvidence(
        account_scope_id=scope,
        server_id=server,
        position_identifier=position_id,
        deal_ticket=ticket,
        volume=volume,
        entry_type=entry,
        source_hash=source_hash,
        evidence_status=evidence_status,
        position_ticket=pos_ticket,
        order_ticket=order_ticket,
        symbol=symbol,
    )


def bundle(*, deals=None, scope=SCOPE, server=SERVER, position_id=POSITION_ID,
           symbol="EURUSD", initial="1", closed="1", remaining="0",
           position_ticket=POSITION_TICKET, order_ticket=ORDER_TICKET,
           request_id=None, ticket_present=True, retcode=None):
    normalized_id = str(position_id) if position_id is not None else POSITION_ID
    return CloseEvidence(
        close_id=MT5DealEvidenceVerifier.make_close_id(scope, server, normalized_id)
        if scope and server and position_id else "",
        account_scope_id=scope,
        server_id=server,
        position_identifier=position_id,
        symbol=symbol,
        initial_volume=initial,
        deals=tuple(deals if deals is not None else (
            deal(position_id=normalized_id, scope=scope, server=server),
        )),
        expected_position_ticket=position_ticket,
        expected_order_ticket=order_ticket,
        request_id=request_id,
        declared_closed_volume=closed,
        declared_remaining_volume=remaining,
        position_ticket_present=ticket_present,
        broker_retcode=retcode,
    )


def test_valid_identity_and_distinct_mt5_identifier_domains():
    result = MT5DealEvidenceVerifier().verify(bundle())
    assert result.status == "CONSISTENT_FULL"
    assert result.unique_deal_tickets == (DEAL_TICKET,)
    assert result.broker_close_verified is False
    assert result.accounting_committable is False
    assert result.economic_validated is False
    assert result.source_authenticity == "NOT_AUTHENTICATED_OFFLINE"


@pytest.mark.parametrize("evidence", [
    bundle(deals=(deal(scope="e4085923-ec23-46be-84f4-324a47fe79b8"),)),
    bundle(deals=(deal(server="Other-Synthetic-Server"),)),
    bundle(deals=(deal(position_id="99999"),)),
    bundle(position_id=None),
    bundle(scope=None),
    bundle(server=None),
])
def test_scope_server_or_position_identity_divergence_blocks(evidence):
    result = MT5DealEvidenceVerifier().verify(evidence)
    assert result.status == "CONFLICTING_EVIDENCE"
    assert result.broker_close_verified is False


def test_missing_position_ticket_is_not_replaced_by_order_or_deal_ticket():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(pos_ticket=None),), position_ticket=POSITION_TICKET,
    ))
    assert result.status == "INCOMPLETE_EVIDENCE"
    assert "POSITION_TICKET_MISSING:70004" in result.issues


@pytest.mark.parametrize(
    "evidence,issue",
    [
        (bundle(deals=(deal(pos_ticket="79999"),)), "POSITION_TICKET_MISMATCH:70004"),
        (bundle(deals=(deal(order_ticket="79998"),)), "ORDER_TICKET_MISMATCH:70004"),
    ],
)
def test_distinct_ticket_domains_are_checked_without_fallback(evidence, issue):
    result = MT5DealEvidenceVerifier().verify(evidence)
    assert result.status == "CONFLICTING_EVIDENCE"
    assert issue in result.issues


def test_request_order_position_and_deal_tickets_are_not_substituted():
    result = MT5DealEvidenceVerifier().verify(bundle(request_id="req-77"))
    assert result.unique_deal_tickets == (DEAL_TICKET,)
    assert result.request_id_correlation == "NOT_REPRESENTED_IN_V10_DEAL_HISTORY"
    assert result.status == "CONSISTENT_FULL"


def test_missing_request_order_or_deal_identity_is_not_fallback_matched():
    missing_order = MT5DealEvidenceVerifier().verify(bundle(deals=(deal(order_ticket=None),)))
    assert missing_order.status == "INCOMPLETE_EVIDENCE"
    assert "ORDER_TICKET_MISSING:70004" in missing_order.issues
    missing_deal = MT5DealEvidenceVerifier().verify(bundle(deals=(deal(ticket=None),)))
    assert missing_deal.status == "CONFLICTING_EVIDENCE"
    assert "DEAL_TICKET_MISSING_OR_INVALID" in missing_deal.issues


def test_identical_duplicate_deal_is_counted_once():
    duplicate = deal()
    result = MT5DealEvidenceVerifier().verify(bundle(deals=(duplicate, duplicate)))
    assert result.status == "CONSISTENT_FULL"
    assert result.closed_volume == Decimal("1")
    assert result.unique_deal_tickets == (DEAL_TICKET,)
    assert result.deduplicated_deal_tickets == (DEAL_TICKET,)


def test_divergent_duplicate_deal_is_conflicting():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(), deal(volume="0.5", source_hash=HASH_B)),
    ))
    assert result.status == "CONFLICTING_EVIDENCE"
    assert "DIVERGENT_DUPLICATE_DEAL:70004" in result.issues


def test_partial_volume_is_exactly_reconstructed():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(volume="0.4", ticket="70101"), deal(volume="0.35", ticket="70102")),
        initial="1", closed="0.75", remaining="0.25",
    ))
    assert result.status == "CONSISTENT_PARTIAL"
    assert result.closed_volume == Decimal("0.75")
    assert result.reconstructed_remaining_volume == Decimal("0.25")


def test_full_volume_is_consistent_but_not_broker_authenticated():
    result = MT5DealEvidenceVerifier().verify(bundle())
    assert result.status == "CONSISTENT_FULL"
    assert result.reconstructed_remaining_volume == Decimal("0")
    assert not result.broker_close_verified


def test_residual_disagreement_and_overclose_are_conflicts():
    wrong_residual = MT5DealEvidenceVerifier().verify(bundle(remaining="0.01"))
    assert wrong_residual.status == "CONFLICTING_EVIDENCE"
    assert "DECLARED_REMAINING_VOLUME_MISMATCH" in wrong_residual.issues
    overclose = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(volume="1.1"),), initial="1", closed="1.1", remaining="0",
    ))
    assert overclose.status == "CONFLICTING_EVIDENCE"
    assert "CLOSED_VOLUME_EXCEEDS_INITIAL_VOLUME" in overclose.issues


def test_missing_deals_positive_retcode_and_absent_ticket_are_incomplete():
    empty = bundle(deals=(), retcode=10009, ticket_present=False)
    result = MT5DealEvidenceVerifier().verify(empty)
    assert result.status == "INCOMPLETE_EVIDENCE"
    assert "POSITION_TICKET_ABSENT_IS_NOT_CLOSE_EVIDENCE" in result.issues
    assert "POSITIVE_RETCODE_WITHOUT_DEALS_IS_INCOMPLETE" in result.issues
    assert result.closed_volume is None
    assert not result.broker_close_verified


def test_multiple_close_deals_are_aggregated_by_unique_deal_ticket():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(volume="0.25", ticket="70201"), deal(volume="0.75", ticket="70202")),
    ))
    assert result.status == "CONSISTENT_FULL"
    assert result.closed_volume == Decimal("1")
    assert result.unique_deal_tickets == ("70201", "70202")


@pytest.mark.parametrize("entry", ["IN", "INOUT", "OUT_BY", "REVERSAL", "REVERSE", "UNKNOWN"])
def test_reversal_inout_and_unsupported_entries_are_not_assumed_to_be_exits(entry):
    result = MT5DealEvidenceVerifier().verify(bundle(deals=(deal(entry=entry),)))
    assert result.status == "UNSUPPORTED_DEAL_SEMANTICS"
    assert not result.broker_close_verified


@pytest.mark.parametrize("volume", ["-0.1", "NaN", "Infinity", float("nan"), float("inf"), 0])
def test_invalid_or_nonpositive_deal_volumes_are_rejected(volume):
    result = MT5DealEvidenceVerifier().verify(bundle(deals=(deal(volume=volume),)))
    assert result.status == "CONFLICTING_EVIDENCE"


def test_decimal_precision_is_preserved_without_float_conversion():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(volume=Decimal("0.1"), ticket="70301"),
               deal(volume=Decimal("0.2"), ticket="70302")),
        initial=Decimal("0.3"), closed=Decimal("0.3"), remaining=Decimal("0"),
    ))
    assert result.status == "CONSISTENT_FULL"
    assert result.closed_volume == Decimal("0.3")


def test_same_symbol_does_not_override_different_position_identifier():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(position_id="99999", symbol="EURUSD"),),
    ))
    assert result.status == "CONFLICTING_EVIDENCE"
    assert "DEAL_IDENTITY_MISMATCH:70004" in result.issues


def test_symbol_must_match_declared_identity_and_deals_must_agree():
    mismatched = MT5DealEvidenceVerifier().verify(bundle(
        symbol="GBPUSD", deals=(deal(symbol="EURUSD"),),
    ))
    assert mismatched.status == "CONFLICTING_EVIDENCE"
    contradictory = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(ticket="70401", volume="0.5", symbol="EURUSD"),
               deal(ticket="70402", volume="0.5", symbol="GBPUSD")),
    ))
    assert contradictory.status == "CONFLICTING_EVIDENCE"
    assert "DEAL_SYMBOLS_CONTRADICT_EACH_OTHER" in contradictory.issues


def test_synthetic_source_and_claimed_retcode_never_promote_state():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(evidence_status="SYNTHETIC_UNVERIFIED"),), retcode=10009,
    ))
    assert result.status == "CONSISTENT_FULL"
    assert result.source_authenticity == "NOT_AUTHENTICATED_OFFLINE"
    assert result.broker_close_verified is False
    assert result.accounting_committable is False
    assert result.economic_validated is False


def test_unsupported_provenance_status_is_not_trusted():
    result = MT5DealEvidenceVerifier().verify(bundle(
        deals=(deal(evidence_status="HISTORICAL_VERIFIED"),),
    ))
    assert result.status == "UNSUPPORTED_DEAL_SEMANTICS"
    assert result.source_authenticity == "NOT_AUTHENTICATED_OFFLINE"


def test_verifier_module_has_no_mt5_broker_or_database_side_effect_imports():
    source = ast.parse(open("Core/mt5_deal_evidence_verifier.py", encoding="utf-8").read())
    imported = set()
    for node in ast.walk(source):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(
        name.startswith(("MetaTrader5", "Execution.mt5_broker", "Core.core_system", "Database."))
        for name in imported
    )
