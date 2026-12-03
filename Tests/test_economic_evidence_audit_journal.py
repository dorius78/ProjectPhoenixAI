import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from Database.economic_evidence_audit_journal import (
    DuplicateAuditJournalRecordError,
    EconomicEvidenceAuditJournal,
    EconomicEvidenceAuditJournalError,
)


UTC = timezone.utc
EVIDENCE_ID = "evidence-fixture-01"
EVIDENCE_HASH = "a" * 64
PROTOCOL = "ECONOMIC_EVIDENCE_VERIFICATION_V1"
T0 = datetime(2026, 2, 1, tzinfo=UTC)


def _report(state="FORMALLY_CHECKED", *, marker="one"):
    return {
        "protocol": PROTOCOL,
        "reviewed_at_utc": (T0 + timedelta(minutes=len(marker))).isoformat(),
        "target_period": None,
        "results": [
            {
                "evidence_id": EVIDENCE_ID,
                "record_sha256": EVIDENCE_HASH,
                "workflow_state": state,
                "model_eligible": False,
                "marker": marker,
            }
        ],
        "model_eligible": False,
    }


def _store_report(journal, report_id="report-1", state="FORMALLY_CHECKED"):
    return journal.record_report(
        report_id,
        _report(state, marker=report_id),
        recorded_at_utc=T0,
    )


def test_uuid_evidence_id_with_numeric_groups_is_accepted(tmp_path):
    report = _report()
    report["results"][0]["evidence_id"] = "12345678-1234-4234-8234-123456789012"
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        report_ref = journal.record_report(
            "report-numeric-uuid", report, recorded_at_utc=T0
        )
    assert report_ref["report_id"] == "report-numeric-uuid"


def _append(journal, report_id, report_ref, decision, at, state="FORMALLY_CHECKED"):
    return journal.append_event(
        evidence_id=EVIDENCE_ID,
        evidence_sha256=EVIDENCE_HASH,
        report_id=report_id,
        report_sha256=report_ref["report_sha256"],
        formal_verification_result=state,
        decision_type=decision,
        reviewer_id="reviewer-synthetic",
        document_reference=f"review-doc-{report_id}",
        decision_at_utc=at,
        reason=f"synthetic {decision.lower()} decision",
    )


def test_report_event_persist_and_reopen_database(tmp_path):
    path = tmp_path / "audit.sqlite"
    with EconomicEvidenceAuditJournal(path) as journal:
        report_ref = _store_report(journal)
        event = _append(journal, "report-1", report_ref, "REVIEW", T0 + timedelta(hours=1))
        assert event["report_sha256"] == report_ref["report_sha256"]
        assert len(journal.list_reports()) == 1
        assert len(journal.list_events(EVIDENCE_ID)) == 1
        assert journal.verify_integrity()["valid"] is True

    with EconomicEvidenceAuditJournal(path) as reopened:
        assert reopened.get_event(event["event_id"])["event_sha256"] == event["event_sha256"]
        assert reopened.audit_evidence(EVIDENCE_ID, EVIDENCE_HASH)["model_eligible"] is False
        assert reopened.verify_integrity()["valid"] is True


def test_events_keep_append_order_and_reject_backdated_decision(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        first_report = _store_report(journal, "report-first")
        second_report = _store_report(journal, "report-second")
        _append(journal, "report-first", first_report, "REVIEW", T0 + timedelta(hours=2))
        with pytest.raises(EconomicEvidenceAuditJournalError, match="nondecreasing"):
            _append(journal, "report-second", second_report, "REVIEW", T0 + timedelta(hours=1))
        later = _append(journal, "report-second", second_report, "REVIEW", T0 + timedelta(hours=3))
        events = journal.list_events(EVIDENCE_ID)
    assert [item["event_id"] for item in events] == [events[0]["event_id"], later["event_id"]]
    assert events[1]["previous_event_sha256"] == events[0]["event_sha256"]


def test_duplicate_report_and_decision_are_rejected(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        report_ref = _store_report(journal)
        with pytest.raises(DuplicateAuditJournalRecordError):
            journal.record_report(
                "report-1", _report(marker="report-1"), recorded_at_utc=T0
            )
        _append(journal, "report-1", report_ref, "REVIEW", T0 + timedelta(hours=1))
        with pytest.raises(DuplicateAuditJournalRecordError):
            _append(journal, "report-1", report_ref, "REVIEW", T0 + timedelta(hours=1))


def test_approval_without_formal_verification_is_rejected(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        report_ref = _store_report(journal, state="FORMAL_CHECK_INCOMPLETE")
        with pytest.raises(EconomicEvidenceAuditJournalError, match="FORMALLY_CHECKED"):
            _append(
                journal, "report-1", report_ref, "APPROVE", T0 + timedelta(hours=1),
                state="FORMAL_CHECK_INCOMPLETE",
            )


def test_historical_approval_report_can_be_linked_without_promoting_evidence(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        report_ref = _store_report(
            journal, "report-historical-approval", state="HISTORICAL_APPROVED"
        )
        event = _append(
            journal,
            "report-historical-approval",
            report_ref,
            "APPROVE",
            T0 + timedelta(hours=1),
            state="HISTORICAL_APPROVED",
        )
        integrity = journal.verify_integrity()
        audit = journal.audit_evidence(EVIDENCE_ID, EVIDENCE_HASH)

    assert event["formal_verification_result"] == "HISTORICAL_APPROVED"
    assert integrity["valid"] is True
    assert audit["model_eligible"] is False


def test_approval_then_revocation_is_a_new_non_promoting_event(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        approval_report = _store_report(journal, "report-approve")
        _append(journal, "report-approve", approval_report, "APPROVE", T0 + timedelta(hours=1))
        revoke_report = _store_report(journal, "report-revoke", state="REVOKED")
        _append(
            journal, "report-revoke", revoke_report, "REVOKE", T0 + timedelta(hours=2),
            state="REVOKED",
        )
        summary = journal.audit_evidence(EVIDENCE_ID, EVIDENCE_HASH)
    assert summary["decision_sequence"] == ("APPROVE", "REVOKE")
    assert summary["consistency_issues"] == ()
    assert summary["model_eligible"] is False
    assert [event["decision_type"] for event in summary["events"]] == ["APPROVE", "REVOKE"]


def test_incoherent_decision_sequence_is_reported_not_promoted(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        approval_report = _store_report(journal, "report-approve")
        _append(journal, "report-approve", approval_report, "APPROVE", T0 + timedelta(hours=1))
        reject_report = _store_report(journal, "report-reject", state="REJECTED")
        _append(
            journal, "report-reject", reject_report, "REJECT", T0 + timedelta(hours=2),
            state="REJECTED",
        )
        summary = journal.audit_evidence(EVIDENCE_ID, EVIDENCE_HASH)
    assert "REJECTION_AFTER_APPROVAL" in summary["consistency_issues"]
    assert summary["model_eligible"] is False


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"report_id": "missing-report"}, "report is missing"),
        ({"report_sha256": "b" * 64}, "hash does not match"),
        ({"evidence_sha256": "c" * 64}, "does not contain"),
        ({"document_reference": "account-123456"}, "potentially sensitive"),
    ],
)
def test_missing_or_invalid_references_are_rejected(tmp_path, overrides, message):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        report_ref = _store_report(journal)
        args = dict(
            evidence_id=EVIDENCE_ID,
            evidence_sha256=EVIDENCE_HASH,
            report_id="report-1",
            report_sha256=report_ref["report_sha256"],
            formal_verification_result="FORMALLY_CHECKED",
            decision_type="REVIEW",
            reviewer_id="reviewer-synthetic",
            document_reference="review-document-01",
            decision_at_utc=T0 + timedelta(hours=1),
            reason="synthetic review",
        )
        args.update(overrides)
        with pytest.raises(EconomicEvidenceAuditJournalError, match=message):
            journal.append_event(**args)


def test_sqlite_triggers_block_update_delete_and_replace(tmp_path):
    path = tmp_path / "audit.sqlite"
    with EconomicEvidenceAuditJournal(path) as journal:
        report_ref = _store_report(journal)
        event = _append(journal, "report-1", report_ref, "REVIEW", T0 + timedelta(hours=1))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute(
                "UPDATE verification_events SET reason = 'changed' WHERE event_id = ?",
                (event["event_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute(
                "DELETE FROM verification_events WHERE event_id = ?", (event["event_id"],)
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute(
                "INSERT OR REPLACE INTO verification_reports "
                "(report_id, report_sha256, protocol_version, recorded_at_utc, payload_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    "report-1", report_ref["report_sha256"], PROTOCOL,
                    T0.isoformat(), json.dumps(_report(marker="report-1")),
                ),
            )


def test_journal_refuses_a_non_isolated_database(tmp_path):
    path = tmp_path / "foreign.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE trades (id INTEGER)")
    with pytest.raises(EconomicEvidenceAuditJournalError, match="not isolated"):
        EconomicEvidenceAuditJournal(path)


def test_hash_chain_detects_database_admin_tampering(tmp_path):
    path = tmp_path / "audit.sqlite"
    with EconomicEvidenceAuditJournal(path) as journal:
        report_ref = _store_report(journal)
        event = _append(journal, "report-1", report_ref, "REVIEW", T0 + timedelta(hours=1))

    # SQLite triggers prevent ordinary application writes; an administrator can
    # alter the file and remove triggers, which the integrity check should flag.
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER events_no_update")
        connection.execute(
            "UPDATE verification_events SET reason = 'tampered' WHERE event_id = ?",
            (event["event_id"],),
        )
        connection.execute(
            "CREATE TRIGGER events_no_update BEFORE UPDATE ON verification_events "
            "BEGIN SELECT RAISE(ABORT, 'verification events are append-only'); END"
        )
    with EconomicEvidenceAuditJournal(path) as journal:
        integrity = journal.verify_integrity()
    assert integrity["valid"] is False
    assert any(item.startswith("DECISION_HASH_MISMATCH") for item in integrity["issues"])


def test_report_and_decision_hashes_are_stable_and_not_eligibility_flags(tmp_path):
    with EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal:
        report_ref = _store_report(journal)
        event = _append(journal, "report-1", report_ref, "REVIEW", T0 + timedelta(hours=1))
    assert report_ref["report_sha256"] == hashlib.sha256(
        json.dumps(_report(marker="report-1"), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    assert len(event["decision_sha256"]) == 64
    assert len(event["event_sha256"]) == 64
    assert "model_eligible" not in event
