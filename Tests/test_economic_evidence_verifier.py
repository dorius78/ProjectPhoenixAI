from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from Core.economic_evidence_verifier import (
    EconomicEvidenceVerifier,
    VerificationAction,
    VerificationChecklist,
)
from Database.economic_evidence_store import EconomicEvidenceStore


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
END = datetime(2026, 2, 1, tzinfo=UTC)
ACQUIRED = datetime(2026, 2, 2, tzinfo=UTC)
REVIEWED = datetime(2026, 2, 3, tzinfo=UTC)


def _record(store, *, value="100000", verification="UNVERIFIED", reference="fixture-contract-a"):
    verified_at = REVIEWED if verification == "HISTORICAL_VERIFIED" else None
    verified_by = "reviewer-a" if verification == "HISTORICAL_VERIFIED" else None
    return store.append(
        canonical_symbol="EURUSD",
        broker_symbol="EURUSD.ecn",
        evidence_scope="HISTORICAL",
        evidence_type="contract_size",
        value=value,
        unit="base_currency_units_per_lot",
        currency="EUR",
        source="SYNTHETIC_TEST",
        source_reference=reference,
        acquired_at_utc=ACQUIRED,
        valid_from_utc=START,
        valid_until_utc=END,
        verification_status=verification,
        verified_at_utc=verified_at,
        verified_by=verified_by,
    )


def _checklist(record, *, approve=False, source_authentic=True, reviewed_at=REVIEWED):
    return VerificationChecklist(
        source_authenticity_confirmed=source_authentic,
        source_reference_confirmed=True,
        content_hash_matches=None,
        symbol_mapping_confirmed=True,
        unit_confirmed=True,
        currency_confirmed=True,
        validity_period_confirmed=True,
        economic_method_confirmed=True,
        reviewed_by="reviewer-a",
        reviewed_at_utc=reviewed_at,
        historical_approval=approve,
        approved_by=record.verified_by if approve else None,
        approved_at_utc=record.verified_at_utc if approve else None,
        approval_reference="approval-record-a" if approve else None,
    )


def _report(records, *, checklists=None, actions=(), target=(START, END), reviewed=REVIEWED):
    return EconomicEvidenceVerifier().validate(
        records,
        reviewed_at_utc=reviewed,
        target_period=target,
        checklists=checklists,
        actions=actions,
    )


def test_unverified_record_is_not_promoted_and_report_is_readable(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store)
        before = store.get_record(record.evidence_id)
        report = _report([record])
        after = store.get_record(record.evidence_id)

    result = report.results[0]
    assert result.workflow_state == "ACQUIRED_UNVERIFIED"
    assert result.model_eligible is False
    assert result.target_period_coverage == "COVERED"
    assert before == after
    assert "Model eligible: NO" in report.render_text()


def test_formal_checks_are_distinct_from_historical_approval(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store, verification="SOURCE_VERIFIED")
        checklist = _checklist(record)
        result = _report(
            [record], checklists={record.record_sha256: checklist}
        ).results[0]

    assert result.workflow_state == "FORMALLY_CHECKED"
    assert result.model_eligible is False
    assert any("approval" in item for item in result.reasons)


def test_historical_approval_requires_matching_store_metadata_and_target_period(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store, verification="HISTORICAL_VERIFIED")
        checklist = _checklist(record, approve=True)
        result = _report(
            [record], checklists={record.record_sha256: checklist}
        ).results[0]

    assert result.workflow_state == "HISTORICAL_APPROVED"
    assert result.model_eligible is False


def test_store_verified_flag_without_review_artifact_is_not_trusted(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store, verification="HISTORICAL_VERIFIED")
        result = _report([record]).results[0]

    assert result.workflow_state == "CLAIMED_VERIFIED_UNSUPPORTED"
    assert result.model_eligible is False
    assert any("not independent evidence" in reason for reason in result.reasons)


def test_incomplete_and_failed_source_checks_fail_closed(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store)
        incomplete = replace(
            _checklist(record),
            unit_confirmed=None,
            economic_method_confirmed=None,
        )
        unverifiable = _checklist(record, source_authentic=False)
        incomplete_result = _report(
            [record],
            checklists={
                record.record_sha256: incomplete,
            },
        ).results[0]
        # The first report contains one result; the second invocation reports
        # the explicit source-authenticity failure independently.
        source_result = _report(
            [record], checklists={record.record_sha256: unverifiable}
        ).results[0]

    assert incomplete_result.workflow_state == "FORMAL_CHECK_INCOMPLETE"
    assert source_result.workflow_state == "SOURCE_UNVERIFIABLE"


def test_duplicate_hashes_and_overlapping_disagreements_are_reported(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        first = _record(store)
        duplicate = first
        second = _record(
            store,
            value="125000",
            reference="fixture-contract-b",
        )
        first_result, duplicate_result, second_result = _report(
            [first, duplicate, second]
        ).results

    assert first_result.workflow_state == "DUPLICATE_INPUT"
    assert duplicate_result.workflow_state == "DUPLICATE_INPUT"
    assert second_result.workflow_state == "CONFLICTED"
    assert first.record_sha256 in second_result.conflict_hashes


@pytest.mark.parametrize("action_name, expected", [("REJECT", "REJECTED"), ("REVOKE", "REVOKED")])
def test_rejection_and_revocation_are_explicit_actions(tmp_path, action_name, expected):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store, verification="HISTORICAL_VERIFIED")
        action = VerificationAction(
            record_sha256=record.record_sha256,
            action=action_name,
            actor="reviewer-b",
            action_at_utc=REVIEWED,
            reason="source document superseded",
            action_reference="audit-note-01",
        )
        result = _report([record], actions=[action]).results[0]

    assert result.workflow_state == expected
    assert result.model_eligible is False


def test_expired_record_can_be_identified_without_rewriting_history(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store)
        report = _report(
            [record],
            reviewed=datetime(2026, 3, 1, tzinfo=UTC),
            target=(START, END),
        )
    result = report.results[0]
    assert result.lifecycle_state == "EXPIRED"
    assert result.target_period_coverage == "COVERED"
    assert result.workflow_state == "ACQUIRED_UNVERIFIED"


def test_approval_cannot_promote_store_record_or_ignore_uncovered_period(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        unverified = _record(store)
        checklist = replace(
            _checklist(unverified, approve=True),
            approved_by="reviewer-a",
            approved_at_utc=REVIEWED,
        )
        not_appended = _report(
            [unverified], checklists={unverified.record_sha256: checklist}
        ).results[0]
        verified = _record(
            store,
            verification="HISTORICAL_VERIFIED",
            reference="fixture-contract-c",
        )
        out_of_period = _report(
            [verified],
            checklists={verified.record_sha256: _checklist(verified, approve=True)},
            target=(END + timedelta(days=1), END + timedelta(days=2)),
        ).results[0]

    assert not_appended.workflow_state == "APPROVAL_NOT_APPENDED"
    assert out_of_period.workflow_state == "OUTSIDE_TARGET_PERIOD"


def test_conflicted_record_cannot_be_historically_approved(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store, verification="HISTORICAL_VERIFIED")
        conflicting = _record(
            store,
            value="200000",
            verification="HISTORICAL_VERIFIED",
            reference="fixture-contract-d",
        )
        result = _report(
            [record, conflicting],
            checklists={
                record.record_sha256: _checklist(record, approve=True),
                conflicting.record_sha256: _checklist(conflicting, approve=True),
            },
        ).results[0]
    assert result.workflow_state == "CONFLICTED"


def test_structural_corruption_is_rejected_without_store_mutation(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store)
        corrupted = replace(record, unit="unknown_unit")
        result = _report([corrupted]).results[0]
        assert store.get_record(record.evidence_id) == record
    assert result.workflow_state == "STRUCTURALLY_INVALID"
    assert result.model_eligible is False


def test_record_hash_detects_offline_content_tampering(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store)
        tampered = replace(record, value="999999")
        result = _report([tampered]).results[0]
        assert store.get_record(record.evidence_id) == record
    assert result.workflow_state == "STRUCTURALLY_INVALID"
    assert any("hash does not match" in reason for reason in result.reasons)


def test_review_actor_and_action_are_never_fabricated_or_partially_accepted(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _record(store)
        bad_checklist = replace(_checklist(record), reviewed_by=None)
        result = _report(
            [record], checklists={record.record_sha256: bad_checklist}
        ).results[0]
        bad_action = VerificationAction(
            record_sha256=record.record_sha256,
            action="REVOKE",
            actor="reviewer-b",
            action_at_utc=REVIEWED,
            reason="revoke",
            action_reference="audit-note-02",
        )
        with pytest.raises(ValueError, match="actor"):
            _report([record], actions=[replace(bad_action, actor="token-123456")])

    assert result.workflow_state == "FORMAL_CHECK_INCOMPLETE"
    assert result.model_eligible is False

@pytest.mark.parametrize("case", [
    "valid",
    "missing_approval",
    "revoked",
    "rejected",
    "wrong_reviewer",
    "wrong_reference",
    "wrong_timestamp",
    "tampered_record",
    "tampered_journal",
    "outside_period",
    "missing_checklist",
    "duplicate_record",
    "unverified_record",
    "formal_only",
])
def test_b45b2_journal_bound_historical_review(tmp_path, case):
    from Core.economic_evidence_verifier import (
        assess_journal_bound_historical_review,
    )
    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
    )

    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        with EconomicEvidenceAuditJournal(
            tmp_path / "audit.sqlite"
        ) as journal:

            record = _record(
                store, verification="HISTORICAL_VERIFIED"
            )
            checklist = _checklist(record, approve=True)
            checks = {record.record_sha256: checklist}
            report = _report([record], checklists=checks)

            assert report.results[0].workflow_state == (
                "HISTORICAL_APPROVED"
            )

            def append_decision(
                report_id, payload, decision, state,
                actor="reviewer-a",
                reference="approval-record-a",
                at=REVIEWED,
            ):
                ref = journal.record_report(
                    report_id, payload, recorded_at_utc=at
                )
                return journal.append_event(
                    evidence_id=record.evidence_id,
                    evidence_sha256=record.record_sha256,
                    report_id=report_id,
                    report_sha256=ref["report_sha256"],
                    formal_verification_result=state,
                    decision_type=decision,
                    reviewer_id=actor,
                    document_reference=reference,
                    decision_at_utc=at,
                    reason="synthetic test decision",
                )

            if case not in {"missing_approval", "rejected"}:
                payload = report.to_dict()
                state = "HISTORICAL_APPROVED"

                if case == "formal_only":
                    state = "FORMALLY_CHECKED"
                    payload["results"][0]["workflow_state"] = state

                approval = append_decision(
                    "report-approval", payload, "APPROVE", state,
                    actor=(
                        "reviewer-b" if case == "wrong_reviewer"
                        else "reviewer-a"
                    ),
                    reference=(
                        "different-reference"
                        if case == "wrong_reference"
                        else "approval-record-a"
                    ),
                    at=(
                        REVIEWED + timedelta(minutes=1)
                        if case == "wrong_timestamp"
                        else REVIEWED
                    ),
                )

            if case in {"revoked", "rejected"}:
                decision = (
                    "REVOKE" if case == "revoked" else "REJECT"
                )
                state = (
                    "REVOKED" if case == "revoked" else "REJECTED"
                )
                action = VerificationAction(
                    record_sha256=record.record_sha256,
                    action=decision,
                    actor="reviewer-b",
                    action_at_utc=REVIEWED + timedelta(minutes=2),
                    reason="synthetic source withdrawal",
                    action_reference="withdrawal-reference",
                )
                action_report = _report(
                    [record],
                    checklists=checks,
                    actions=[action],
                    reviewed=REVIEWED + timedelta(minutes=2),
                )
                append_decision(
                    "report-withdrawal",
                    action_report,
                    decision,
                    state,
                    actor="reviewer-b",
                    at=REVIEWED + timedelta(minutes=2),
                )

            rows = [record]
            target = (START, END)

            if case == "tampered_record":
                rows = [replace(record, value="999999")]

            if case == "tampered_journal":
                journal.connection.execute(
                    "DROP TRIGGER events_no_update"
                )
                journal.connection.execute(
                    "UPDATE verification_events SET reason = ?",
                    ("altered synthetic decision",),
                )
                journal.connection.commit()

            if case == "outside_period":
                target = (END, END + timedelta(days=1))

            if case == "missing_checklist":
                checks = {}

            if case == "duplicate_record":
                rows = [record, record]

            if case == "unverified_record":
                rows = [_record(
                    store,
                    reference="fixture-unverified",
                )]

            expected = {
                "missing_approval":
                    "HISTORICAL_JOURNAL_APPROVAL_REQUIRED",
                "revoked":
                    "HISTORICAL_EVIDENCE_REJECTED_OR_REVOKED",
                "rejected":
                    "HISTORICAL_EVIDENCE_REJECTED_OR_REVOKED",
                "wrong_reviewer":
                    "HISTORICAL_JOURNAL_APPROVAL_MISMATCH",
                "wrong_reference":
                    "HISTORICAL_JOURNAL_APPROVAL_MISMATCH",
                "wrong_timestamp":
                    "HISTORICAL_JOURNAL_APPROVAL_MISMATCH",
                "tampered_record":
                    "HISTORICAL_REVIEW_NOT_APPROVED",
                "tampered_journal":
                    "HISTORICAL_JOURNAL_INTEGRITY_FAILED",
                "outside_period":
                    "HISTORICAL_REVIEW_NOT_APPROVED",
                "missing_checklist":
                    "HISTORICAL_REVIEW_NOT_APPROVED",
                "duplicate_record":
                    "HISTORICAL_REVIEW_NOT_APPROVED",
                "unverified_record":
                    "HISTORICAL_REVIEW_NOT_APPROVED",
                "formal_only":
                    "HISTORICAL_JOURNAL_APPROVAL_MISMATCH",
            }

            before = journal.verify_integrity()
            reports_before = journal.list_reports()
            events_before = journal.list_events(record.evidence_id)

            def assess():
                return assess_journal_bound_historical_review(
                    rows,
                    journal=journal,
                    reviewed_at_utc=REVIEWED + timedelta(days=1),
                    target_period=target,
                    checklists=checks,
                )

            if case == "valid":
                result = assess()
                assert result["status"] == "PRELIMINARY"
                assert result["journal_integrity_verified"] is True
                assert result["journal_approval_reconciled"] is True
                assert len(result["records"]) == 1
                assert result["records"][0]["record_sha256"] == (
                    record.record_sha256
                )
                assert result["records"][0]["approval_event_sha256"] == (
                    approval["event_sha256"]
                )
                assert result["records"][0]["approval_report_sha256"] == (
                    approval["report_sha256"]
                )

                for field in (
                    "source_authenticated",
                    "independent_custody_verified",
                    "model_eligible",
                    "execution_authorized",
                    "promotion_authorized",
                ):
                    assert result[field] is False

            else:
                with pytest.raises(ValueError, match=expected[case]):
                    assess()

            assert journal.verify_integrity() == before
            assert journal.list_reports() == reports_before
            assert journal.list_events(record.evidence_id) == events_before
            assert store.get_record(record.evidence_id) == record

@pytest.mark.parametrize("case", [
    "valid_report",
    "insufficient_period",
    "invalid_chronology",
    "altered_content",
    "invalid_protocol",
    "active_transaction",
    "snapshot_success",
    "snapshot_failure",
])
def test_b45b32_approval_report_binding(tmp_path, case):
    from Core.economic_evidence_verifier import (
        assess_journal_bound_historical_review,
    )
    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
        EconomicEvidenceAuditJournalError,
    )

    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        with EconomicEvidenceAuditJournal(
            tmp_path / "audit.sqlite"
        ) as journal:

            record = _record(
                store, verification="HISTORICAL_VERIFIED"
            )

            checklist = _checklist(record, approve=True)
            checks = {record.record_sha256: checklist}

            report = _report(
                [record], checklists=checks
            )

            payload = report.to_dict()
            recorded_at = REVIEWED

            if case == "insufficient_period":
                payload["target_period"] = [
                    (START + timedelta(days=1)).isoformat(),
                    END.isoformat(),
                ]

            if case == "invalid_chronology":
                recorded_at = REVIEWED + timedelta(minutes=1)

            if case == "altered_content":
                payload["results"][0]["synthetic_tampering"] = True

            if case == "invalid_protocol":
                payload["protocol"] = "INVALID_TEST_PROTOCOL"

            protocol_options = {}

            if case == "invalid_protocol":
                integrity_initial = journal.verify_integrity()
                reports_initial = journal.list_reports()
                events_initial = journal.list_events()

                with pytest.raises(
                    EconomicEvidenceAuditJournalError,
                    match="report protocol does not match protocol_version",
                ):
                    journal.record_report(
                        "invalid-protocol-report",
                        payload,
                        recorded_at_utc=recorded_at,
                    )

                assert journal.verify_integrity() == integrity_initial
                assert journal.list_reports() == reports_initial
                assert journal.list_events() == events_initial

                protocol_options = {
                    "protocol_version": payload["protocol"]
                }

            if case != "snapshot_failure":
                ref = journal.record_report(
                    "binding-report",
                    payload,
                    recorded_at_utc=recorded_at,
                    **protocol_options,
                )

                journal.append_event(
                    evidence_id=record.evidence_id,
                    evidence_sha256=record.record_sha256,
                    report_id="binding-report",
                    report_sha256=ref["report_sha256"],
                    formal_verification_result="HISTORICAL_APPROVED",
                    decision_type="APPROVE",
                    reviewer_id="reviewer-a",
                    document_reference="approval-record-a",
                    decision_at_utc=REVIEWED,
                    reason="synthetic binding test",
                    **protocol_options,
                )

            integrity_before = journal.verify_integrity()
            reports_before = journal.list_reports()
            events_before = journal.list_events(record.evidence_id)

            assert integrity_before["valid"] is True

            def assess():
                return assess_journal_bound_historical_review(
                    [record],
                    journal=journal,
                    reviewed_at_utc=REVIEWED + timedelta(days=1),
                    target_period=(START, END),
                    checklists=checks,
                )

            expected = {
                "insufficient_period":
                    "HISTORICAL_APPROVAL_PERIOD_NOT_COVERED",
                "invalid_chronology":
                    "HISTORICAL_APPROVAL_REPORT_CHRONOLOGY",
                "altered_content":
                    "HISTORICAL_APPROVAL_REPORT_CONTENT_MISMATCH",
                "invalid_protocol":
                    "HISTORICAL_APPROVAL_REPORT_INVALID",
                "snapshot_failure":
                    "HISTORICAL_JOURNAL_APPROVAL_REQUIRED",
            }

            if case == "active_transaction":
                journal.connection.execute("BEGIN")

                try:
                    with pytest.raises(
                        ValueError,
                        match="HISTORICAL_JOURNAL_TRANSACTION_ACTIVE",
                    ):
                        assess()

                    assert journal.connection.in_transaction

                finally:
                    journal.connection.rollback()

            elif case in expected:
                with pytest.raises(
                    ValueError, match=expected[case]
                ):
                    assess()

            else:
                result = assess()

                assert result["status"] == "PRELIMINARY"
                assert result["journal_integrity_verified"] is True
                assert result["journal_approval_reconciled"] is True
                assert result["approval_report_content_reconciled"] is True
                assert result["journal_read_snapshot_verified"] is True

                for field in (
                    "source_authenticated",
                    "independent_custody_verified",
                    "model_eligible",
                    "execution_authorized",
                    "promotion_authorized",
                ):
                    assert result[field] is False

            assert not journal.connection.in_transaction
            assert journal.verify_integrity() == integrity_before
            assert journal.list_reports() == reports_before
            assert journal.list_events(record.evidence_id) == events_before
            assert store.get_record(record.evidence_id) == record


@pytest.fixture
def b45b34_journals(tmp_path):
    from Database.economic_evidence_audit_journal import EconomicEvidenceAuditJournal

    path = tmp_path / "synthetic-audit.sqlite"
    with EconomicEvidenceStore(tmp_path / "synthetic-evidence.db") as store:
        record = _record(store, verification="HISTORICAL_VERIFIED")
        checks = {record.record_sha256: _checklist(record, approve=True)}
        with EconomicEvidenceAuditJournal(path) as reader:
            # WAL is local to this fixture; the writer can commit inside a read snapshot.
            assert reader.connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            with EconomicEvidenceAuditJournal(path) as writer:
                assert reader.connection is not writer.connection
                end = REVIEWED + timedelta(minutes=2)
                revoke = VerificationAction(
                    record_sha256=record.record_sha256, action="REVOKE", actor="reviewer-b",
                    action_at_utc=end, reason="synthetic withdrawal", action_reference="withdrawal-reference",
                )

                def event(decision, state, actor, reference, at, actions):
                    report = _report([record], checklists=checks, reviewed=at, actions=actions)
                    stored = writer.record_report("report-" + decision.lower(), report, recorded_at_utc=at)
                    return dict(
                        evidence_id=record.evidence_id, evidence_sha256=record.record_sha256,
                        report_id=stored["report_id"], report_sha256=stored["report_sha256"],
                        formal_verification_result=state, decision_type=decision, reviewer_id=actor,
                        document_reference=reference, decision_at_utc=at, reason="synthetic decision",
                    )

                approval = event("APPROVE", "HISTORICAL_APPROVED", "reviewer-a", "approval-record-a", REVIEWED, ())
                withdrawal = event("REVOKE", "REVOKED", "reviewer-b", "withdrawal-reference", end, (revoke,))
                writer.append_event(**approval)
                yield reader, writer, withdrawal, dict(
                    records=[record], journal=reader, reviewed_at_utc=end,
                    target_period=(START, END), checklists=checks,
                )


def test_b45b34_revocation_commits_inside_consistent_snapshot(b45b34_journals, monkeypatch):
    from Core.economic_evidence_verifier import assess_journal_bound_historical_review

    reader, writer, withdrawal, arguments = b45b34_journals
    verify = reader.verify_integrity
    snapshots = []

    def verify_with_interleaved_revocation():
        integrity = verify()
        if not snapshots:
            assert reader.connection.in_transaction
            writer.append_event(**withdrawal)
            assert not writer.connection.in_transaction
            assert writer.list_events()[-1]["decision_type"] == "REVOKE"
        snapshots.append(integrity)
        return integrity

    monkeypatch.setattr(reader, "verify_integrity", verify_with_interleaved_revocation)
    result = assess_journal_bound_historical_review(**arguments)
    assert len(snapshots) == 2 and snapshots[0] == snapshots[1]
    assert result["status"] == "PRELIMINARY"
    assert result["journal_read_snapshot_verified"] is True
    for key in ("source_authenticated", "independent_custody_verified", "model_eligible",
                "execution_authorized", "promotion_authorized"):
        assert result[key] is False
    assert not reader.connection.in_transaction
    with pytest.raises(ValueError, match="HISTORICAL_EVIDENCE_REJECTED_OR_REVOKED"):
        assess_journal_bound_historical_review(**arguments)
    assert not reader.connection.in_transaction
    assert not writer.connection.in_transaction


def test_b45b34_preserves_caller_transaction(b45b34_journals):
    from Core.economic_evidence_verifier import assess_journal_bound_historical_review

    reader, _, _, arguments = b45b34_journals
    reader.connection.execute("BEGIN")
    try:
        with pytest.raises(ValueError, match="HISTORICAL_JOURNAL_TRANSACTION_ACTIVE"):
            assess_journal_bound_historical_review(**arguments)
        assert reader.connection.in_transaction
    finally:
        reader.connection.rollback()
    assert not reader.connection.in_transaction


def test_b45b34_stale_append_cannot_fork_revoked_chain(b45b34_journals):
    from Database.economic_evidence_audit_journal import EconomicEvidenceAuditJournalError

    reader, writer, withdrawal, _ = b45b34_journals
    committed = []

    def before_insert(sql):
        if not committed and sql.lstrip().startswith("INSERT INTO verification_events "):
            committed.append(writer.append_event(**withdrawal))

    reader.connection.set_trace_callback(before_insert)
    try:
        with pytest.raises(EconomicEvidenceAuditJournalError, match="chain head changed"):
            reader.append_event(**dict(withdrawal, reason="different synthetic decision"))
    finally:
        reader.connection.set_trace_callback(None)
    assert len(committed) == 1
    assert [row["decision_type"] for row in reader.list_events()] == ["APPROVE", "REVOKE"]
    assert reader.verify_integrity()["valid"] is True
    assert not reader.connection.in_transaction
    assert not writer.connection.in_transaction


@pytest.mark.parametrize("case", [
    "valid",
    "wrong_signature",
    "short_signature",
    "wrong_public_key",
    "revoked_key",
    "unknown_key",
    "wrong_server",
    "wrong_broker",
    "wrong_account_profile",
    "wrong_document",
    "missing_document",
    "tampered_record",
    "different_economic_value",
    "different_source",
    "different_validity",
    "expired_key",
    "future_key",
    "signed_after_acquisition",
    "assessment_before_acquisition",
    "invalid_identity",
])
def test_b45c3_historical_economic_signature(tmp_path, case):
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )
    from Core.mt5_broker_trust_registry import (
        BrokerKeyRecord,
        BrokerTrustRegistry,
    )
    from Core.economic_evidence_verifier import (
        canonical_historical_economic_payload,
        assess_historical_economic_signature,
    )

    document = b"SYNTHETIC TEST: EURUSD contract size 100000"
    digest = hashlib.sha256(document).hexdigest()

    private_key = Ed25519PrivateKey.generate()

    public_key = private_key.public_key().public_bytes(
        Encoding.Raw,
        PublicFormat.Raw,
    )

    signed_at = ACQUIRED - timedelta(days=1)

    key_record = BrokerKeyRecord(
        source_id="SYNTHETIC_TEST",
        key_id="historical-key-a",
        server_id="synthetic-server",
        public_key_bytes=public_key,
        valid_from=signed_at - timedelta(days=30),
        valid_until=signed_at + timedelta(days=30),
        revoked=False,
    )

    with EconomicEvidenceStore(
        tmp_path / "historical-signature.sqlite"
    ) as store:

        def make_record(**changes):
            fields = {
                "canonical_symbol": "EURUSD",
                "broker_symbol": "EURUSD.ecn",
                "evidence_scope": "HISTORICAL",
                "evidence_type": "contract_size",
                "value": "100000",
                "unit": "base_currency_units_per_lot",
                "currency": "EUR",
                "source": "SYNTHETIC_TEST",
                "source_reference": "synthetic-document-a",
                "acquired_at_utc": ACQUIRED,
                "valid_from_utc": START,
                "valid_until_utc": END,
                "original_content_sha256": digest,
                "verification_status": "HISTORICAL_VERIFIED",
                "verified_at_utc": REVIEWED,
                "verified_by": "reviewer-a",
            }

            fields.update(changes)
            return store.append(**fields)

        record = make_record()

        scope = {
            "broker_id": "synthetic-broker",
            "server_id": "synthetic-server",
            "account_profile_id": "synthetic-standard",
            "key_id": "historical-key-a",
            "signed_at_utc": signed_at,
            "original_content": document,
        }

        payload = canonical_historical_economic_payload(
            record, **scope
        )

        assert payload == canonical_historical_economic_payload(
            record, **scope
        )

        signature = private_key.sign(payload)
        assessed_at = REVIEWED
        candidate = record

        if case == "wrong_signature":
            signature = bytes([signature[0] ^ 1]) + signature[1:]

        elif case == "short_signature":
            signature = signature[:-1]

        elif case == "wrong_public_key":
            other_key = Ed25519PrivateKey.generate()
            key_record = replace(
                key_record,
                public_key_bytes=other_key.public_key().public_bytes(
                    Encoding.Raw, PublicFormat.Raw
                ),
            )

        elif case == "revoked_key":
            key_record = replace(key_record, revoked=True)

        elif case == "unknown_key":
            scope["key_id"] = "unknown-key"

        elif case == "wrong_server":
            scope["server_id"] = "different-server"

        elif case == "wrong_broker":
            scope["broker_id"] = "different-broker"

        elif case == "wrong_account_profile":
            scope["account_profile_id"] = "different-profile"

        elif case == "wrong_document":
            scope["original_content"] = b"altered document"

        elif case == "missing_document":
            scope["original_content"] = b""

        elif case == "tampered_record":
            candidate = replace(record, value="999999")

        elif case == "different_economic_value":
            candidate = make_record(value="200000")

        elif case == "different_source":
            candidate = make_record(source="OTHER_SYNTHETIC")

        elif case == "different_validity":
            candidate = make_record(
                valid_from_utc=START + timedelta(days=1)
            )

        elif case == "expired_key":
            key_record = replace(
                key_record, valid_until=signed_at
            )

        elif case == "future_key":
            key_record = replace(
                key_record,
                valid_from=signed_at + timedelta(days=1),
            )

        elif case == "signed_after_acquisition":
            scope["signed_at_utc"] = ACQUIRED + timedelta(days=1)

        elif case == "assessment_before_acquisition":
            assessed_at = ACQUIRED - timedelta(days=1)

        elif case == "invalid_identity":
            scope["broker_id"] = ""

        registry = BrokerTrustRegistry([key_record])

        def assess():
            return assess_historical_economic_signature(
                candidate,
                registry=registry,
                assessed_at_utc=assessed_at,
                signature=signature,
                **scope,
            )

        expected = {
            "wrong_signature":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "short_signature":
                "HISTORICAL_SIGNATURE_FORMAT_INVALID",
            "wrong_public_key":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "revoked_key": "KEY_REVOKED",
            "unknown_key": "KEY_NOT_REGISTERED",
            "wrong_server": "SERVER_BINDING_MISMATCH",
            "wrong_broker":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "wrong_account_profile":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "wrong_document":
                "HISTORICAL_ORIGINAL_CONTENT_MISMATCH",
            "missing_document":
                "HISTORICAL_ORIGINAL_CONTENT_REQUIRED",
            "tampered_record":
                "HISTORICAL_SIGNATURE_RECORD_INVALID",
            "different_economic_value":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "different_source": "KEY_NOT_REGISTERED",
            "different_validity":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "expired_key": "KEY_EXPIRED",
            "future_key": "KEY_NOT_YET_VALID",
            "signed_after_acquisition":
                "HISTORICAL_SIGNATURE_CHRONOLOGY_INVALID",
            "assessment_before_acquisition":
                "HISTORICAL_SIGNATURE_CHRONOLOGY_INVALID",
            "invalid_identity":
                "HISTORICAL_SIGNATURE_IDENTITY_INVALID",
        }

        if case == "valid":
            result = assess()

            assert result["status"] == (
                "DECLARED_KEY_SIGNATURE_VALID"
            )
            assert result["record_sha256"] == record.record_sha256
            assert result["original_content_sha256"] == digest
            assert result["payload_sha256"] == (
                hashlib.sha256(payload).hexdigest()
            )
            assert result["signature_sha256"] == (
                hashlib.sha256(signature).hexdigest()
            )
            assert result["key_fingerprint"] == (
                hashlib.sha256(public_key).hexdigest()
            )

            assert result["original_content_hash_verified"] is True
            assert result["declared_key_signature_verified"] is True

            for field in (
                "trusted_signing_time_verified",
                "source_authority_verified",
                "source_authenticated",
                "independent_custody_verified",
                "journal_approval_reconciled",
                "model_eligible",
                "execution_authorized",
                "promotion_authorized",
                "release_authorized",
            ):
                assert result[field] is False

        else:
            with pytest.raises(ValueError, match=expected[case]):
                assess()

        assert store.get_record(record.evidence_id) == record

        if case == "tampered_record":
            assert candidate.evidence_id == record.evidence_id
            assert candidate.record_sha256 == record.record_sha256
            assert candidate.value == "999999"
            assert record.value == "100000"

            persisted = store.get_record(candidate.evidence_id)

            assert persisted == record
            assert persisted != candidate
            assert persisted.value == "100000"
        else:
            assert store.get_record(candidate.evidence_id) == candidate


@pytest.mark.parametrize("case", [
    "valid_full_period",
    "valid_subperiod",
    "wrong_source",
    "wrong_broker",
    "wrong_server",
    "wrong_account",
    "wrong_canonical_symbol",
    "wrong_broker_symbol",
    "wrong_evidence_type",
    "wrong_key_id",
    "wrong_key_pin",
    "substituted_signing_key",
    "invalid_key_pin",
    "invalid_expected_identity",
    "invalid_scope_type",
    "reversed_period",
    "zero_period",
    "period_starts_too_early",
    "period_ends_too_late",
    "future_period",
    "naive_period",
    "revoked_key",
    "altered_signature",
    "altered_document",
    "tampered_record",
])
def test_b45c5_scope_bound_historical_signature(tmp_path, case):
    import hashlib

    from datetime import timedelta
    from dataclasses import replace

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )
    from Core.mt5_broker_trust_registry import (
        BrokerKeyRecord,
        BrokerTrustRegistry,
    )
    from Core.economic_evidence_verifier import (
        HistoricalEconomicExpectedScope,
        canonical_historical_economic_payload,
        assess_historical_economic_signature,
        assess_scope_bound_historical_signature,
    )

    document = b"SYNTHETIC HISTORICAL CONTRACT TERMS"
    digest = hashlib.sha256(document).hexdigest()

    private_key = Ed25519PrivateKey.generate()

    public_key = private_key.public_key().public_bytes(
        Encoding.Raw,
        PublicFormat.Raw,
    )

    fingerprint = hashlib.sha256(public_key).hexdigest()

    signed_at = ACQUIRED - timedelta(days=1)

    key_record = BrokerKeyRecord(
        source_id="SYNTHETIC_TEST",
        key_id="historical-key-a",
        server_id="synthetic-server",
        public_key_bytes=public_key,
        valid_from=signed_at - timedelta(days=30),
        valid_until=signed_at + timedelta(days=30),
        revoked=False,
    )

    with EconomicEvidenceStore(
        tmp_path / "scope-signature.sqlite"
    ) as store:

        record = store.append(
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_scope="HISTORICAL",
            evidence_type="contract_size",
            value="100000",
            unit="base_currency_units_per_lot",
            currency="EUR",
            source="SYNTHETIC_TEST",
            source_reference="synthetic-scope-document",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=START,
            valid_until_utc=END,
            original_content_sha256=digest,
            verification_status="HISTORICAL_VERIFIED",
            verified_at_utc=REVIEWED,
            verified_by="reviewer-a",
        )

        scope = {
            "broker_id": "synthetic-broker",
            "server_id": "synthetic-server",
            "account_profile_id": "synthetic-standard",
            "key_id": "historical-key-a",
            "signed_at_utc": signed_at,
            "original_content": document,
        }

        expected = HistoricalEconomicExpectedScope(
            source_id="SYNTHETIC_TEST",
            broker_id="synthetic-broker",
            server_id="synthetic-server",
            account_profile_id="synthetic-standard",
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_type="contract_size",
            key_id="historical-key-a",
            key_fingerprint=fingerprint,
            target_start_utc=START,
            target_end_utc=END,
        )

        payload = canonical_historical_economic_payload(
            record, **scope
        )

        signature = private_key.sign(payload)
        candidate = record

        changes = {
            "wrong_source": {
                "source_id": "OTHER_SYNTHETIC",
            },
            "wrong_broker": {
                "broker_id": "different-broker",
            },
            "wrong_server": {
                "server_id": "different-server",
            },
            "wrong_account": {
                "account_profile_id": "different-profile",
            },
            "wrong_canonical_symbol": {
                "canonical_symbol": "GBPUSD",
            },
            "wrong_broker_symbol": {
                "broker_symbol": "EURUSD.other",
            },
            "wrong_evidence_type": {
                "evidence_type": "spread",
            },
            "wrong_key_id": {
                "key_id": "different-key",
            },
            "wrong_key_pin": {
                "key_fingerprint": "0" * 64,
            },
            "invalid_key_pin": {
                "key_fingerprint": "invalid-pin",
            },
            "invalid_expected_identity": {
                "broker_id": "",
            },
            "reversed_period": {
                "target_start_utc": END,
                "target_end_utc": START,
            },
            "zero_period": {
                "target_end_utc": START,
            },
            "period_starts_too_early": {
                "target_start_utc": START - timedelta(days=1),
            },
            "period_ends_too_late": {
                "target_end_utc": END + timedelta(days=1),
            },
            "future_period": {
                "target_end_utc": REVIEWED + timedelta(days=1),
            },
            "naive_period": {
                "target_start_utc": START.replace(tzinfo=None),
            },
            "valid_subperiod": {
                "target_start_utc": START + timedelta(days=1),
                "target_end_utc": END - timedelta(days=1),
            },
        }

        if case in changes:
            expected = replace(expected, **changes[case])

        elif case == "invalid_scope_type":
            expected = {}

        elif case == "revoked_key":
            key_record = replace(key_record, revoked=True)

        elif case == "altered_signature":
            signature = bytes([signature[0] ^ 1]) + signature[1:]

        elif case == "altered_document":
            scope["original_content"] = b"ALTERED DOCUMENT"

        elif case == "tampered_record":
            candidate = replace(record, value="999999")

        elif case == "substituted_signing_key":
            replacement_key = Ed25519PrivateKey.generate()

            replacement_public = (
                replacement_key.public_key().public_bytes(
                    Encoding.Raw,
                    PublicFormat.Raw,
                )
            )

            key_record = replace(
                key_record,
                public_key_bytes=replacement_public,
            )

            signature = replacement_key.sign(payload)

        registry = BrokerTrustRegistry([key_record])

        if case == "substituted_signing_key":
            preliminary = assess_historical_economic_signature(
                record,
                registry=registry,
                assessed_at_utc=REVIEWED,
                signature=signature,
                **scope,
            )

            assert preliminary["declared_key_signature_verified"] is True
            assert preliminary["key_fingerprint"] != fingerprint
            assert preliminary["source_authenticated"] is False

        def assess():
            return assess_scope_bound_historical_signature(
                candidate,
                expected_scope=expected,
                registry=registry,
                assessed_at_utc=REVIEWED,
                signature=signature,
                **scope,
            )

        errors = {
            "wrong_source":
                "HISTORICAL_EXPECTED_SOURCE_MISMATCH",
            "wrong_broker":
                "HISTORICAL_EXPECTED_BROKER_MISMATCH",
            "wrong_server":
                "HISTORICAL_EXPECTED_SERVER_MISMATCH",
            "wrong_account":
                "HISTORICAL_EXPECTED_ACCOUNT_PROFILE_MISMATCH",
            "wrong_canonical_symbol":
                "HISTORICAL_EXPECTED_CANONICAL_SYMBOL_MISMATCH",
            "wrong_broker_symbol":
                "HISTORICAL_EXPECTED_BROKER_SYMBOL_MISMATCH",
            "wrong_evidence_type":
                "HISTORICAL_EXPECTED_EVIDENCE_TYPE_MISMATCH",
            "wrong_key_id":
                "HISTORICAL_EXPECTED_KEY_ID_MISMATCH",
            "wrong_key_pin":
                "HISTORICAL_EXPECTED_KEY_PIN_MISMATCH",
            "substituted_signing_key":
                "HISTORICAL_EXPECTED_KEY_PIN_MISMATCH",
            "invalid_key_pin":
                "HISTORICAL_EXPECTED_KEY_PIN_INVALID",
            "invalid_expected_identity":
                "HISTORICAL_EXPECTED_IDENTITY_INVALID",
            "invalid_scope_type":
                "HISTORICAL_EXPECTED_SCOPE_INVALID",
            "reversed_period":
                "HISTORICAL_EXPECTED_PERIOD_INVALID",
            "zero_period":
                "HISTORICAL_EXPECTED_PERIOD_INVALID",
            "period_starts_too_early":
                "HISTORICAL_EXPECTED_PERIOD_NOT_COVERED",
            "period_ends_too_late":
                "HISTORICAL_EXPECTED_PERIOD_NOT_COVERED",
            "future_period":
                "HISTORICAL_EXPECTED_PERIOD_IN_FUTURE",
            "naive_period":
                "target_start_utc must be timezone-aware",
            "revoked_key": "KEY_REVOKED",
            "altered_signature":
                "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            "altered_document":
                "HISTORICAL_ORIGINAL_CONTENT_MISMATCH",
            "tampered_record":
                "HISTORICAL_SIGNATURE_RECORD_INVALID",
        }

        if case in {"valid_full_period", "valid_subperiod"}:
            result = assess()

            assert result["status"] == (
                "DECLARED_SCOPE_SIGNATURE_VALID"
            )

            assert result["target_period"] == (
                expected.target_start_utc.isoformat(),
                expected.target_end_utc.isoformat(),
            )

            assert result["record_sha256"] == record.record_sha256
            assert result["key_fingerprint"] == fingerprint
            assert result["canonical_symbol"] == "EURUSD"
            assert result["broker_symbol"] == "EURUSD.ecn"
            assert result["evidence_type"] == "contract_size"

            for field in (
                "original_content_hash_verified",
                "declared_key_signature_verified",
                "declared_scope_matched",
                "declared_key_pin_matched",
                "target_period_covered",
            ):
                assert result[field] is True

            for field in (
                "independent_scope_authority_verified",
                "independent_key_pin_verified",
                "source_authority_verified",
                "source_authenticated",
                "trusted_signing_time_verified",
                "independent_custody_verified",
                "journal_approval_reconciled",
                "model_eligible",
                "execution_authorized",
                "promotion_authorized",
                "release_authorized",
            ):
                assert result[field] is False

        else:
            with pytest.raises(ValueError, match=errors[case]):
                assess()

        persisted = store.get_record(record.evidence_id)

        assert persisted == record
        assert persisted.value == "100000"

        if case == "tampered_record":
            assert candidate.value == "999999"
            assert persisted != candidate


@pytest.mark.parametrize("case", [
    "valid",
    "deterministic_digest",
    "missing_approval",
    "revoked_approval",
    "invalid_signature",
    "invalid_document",
    "wrong_account",
    "wrong_key_pin",
    "missing_checklist",
    "active_transaction",
])
def test_b45c7_integrated_historical_evidence(tmp_path, case):
    import hashlib
    import json

    from datetime import timedelta
    from dataclasses import replace

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )
    from Core.mt5_broker_trust_registry import (
        BrokerKeyRecord,
        BrokerTrustRegistry,
    )
    from Core.economic_evidence_verifier import (
        HistoricalEconomicExpectedScope,
        canonical_historical_economic_payload,
        assess_integrated_historical_economic_evidence,
    )
    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
    )

    document = b"SYNTHETIC HISTORICAL CONTRACT SIZE 100000"
    digest = hashlib.sha256(document).hexdigest()

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes_raw()
    fingerprint = hashlib.sha256(public_key).hexdigest()

    signed_at = ACQUIRED - timedelta(days=1)
    assessed_at = REVIEWED + timedelta(days=1)

    registry = BrokerTrustRegistry([
        BrokerKeyRecord(
            source_id="SYNTHETIC_TEST",
            key_id="historical-key-a",
            server_id="synthetic-server",
            public_key_bytes=public_key,
            valid_from=signed_at - timedelta(days=30),
            valid_until=signed_at + timedelta(days=30),
            revoked=False,
        )
    ])

    with EconomicEvidenceStore(
        tmp_path / "integrated-evidence.sqlite"
    ) as store:

        record = store.append(
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_scope="HISTORICAL",
            evidence_type="contract_size",
            value="100000",
            unit="base_currency_units_per_lot",
            currency="EUR",
            source="SYNTHETIC_TEST",
            source_reference="synthetic-integrated-document",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=START,
            valid_until_utc=END,
            original_content_sha256=digest,
            verification_status="HISTORICAL_VERIFIED",
            verified_at_utc=REVIEWED,
            verified_by="reviewer-a",
        )

        checklist = replace(
            _checklist(record, approve=True),
            content_hash_matches=True,
        )

        checklists = {
            record.record_sha256: checklist,
        }

        expected = HistoricalEconomicExpectedScope(
            source_id="SYNTHETIC_TEST",
            broker_id="synthetic-broker",
            server_id="synthetic-server",
            account_profile_id="synthetic-standard",
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_type="contract_size",
            key_id="historical-key-a",
            key_fingerprint=fingerprint,
            target_start_utc=START,
            target_end_utc=END,
        )

        scope = {
            "broker_id": "synthetic-broker",
            "server_id": "synthetic-server",
            "account_profile_id": "synthetic-standard",
            "key_id": "historical-key-a",
            "signed_at_utc": signed_at,
            "original_content": document,
        }

        payload = canonical_historical_economic_payload(
            record, **scope
        )

        signature = private_key.sign(payload)

        report = _report(
            [record],
            checklists=checklists,
        )

        journal = EconomicEvidenceAuditJournal(
            tmp_path / "integrated-journal.sqlite"
        )

        try:
            stored = journal.record_report(
                "integrated-report-a",
                report.to_dict(),
                recorded_at_utc=REVIEWED,
            )

            event_fields = {
                "evidence_id": record.evidence_id,
                "evidence_sha256": record.record_sha256,
                "report_id": stored["report_id"],
                "report_sha256": stored["report_sha256"],
                "formal_verification_result": "HISTORICAL_APPROVED",
                "reviewer_id": "reviewer-a",
                "document_reference": "approval-record-a",
            }

            if case != "missing_approval":
                journal.append_event(
                    **event_fields,
                    decision_type="APPROVE",
                    decision_at_utc=REVIEWED,
                    reason="Synthetic historical approval",
                )

            if case == "revoked_approval":
                journal.append_event(
                    **event_fields,
                    decision_type="REVOKE",
                    decision_at_utc=REVIEWED + timedelta(hours=1),
                    reason="Synthetic approval revocation",
                )

            if case == "invalid_signature":
                signature = (
                    bytes([signature[0] ^ 1]) + signature[1:]
                )

            elif case == "invalid_document":
                scope["original_content"] = b"ALTERED DOCUMENT"

            elif case == "wrong_account":
                scope["account_profile_id"] = "different-profile"

            elif case == "wrong_key_pin":
                expected = replace(
                    expected,
                    key_fingerprint="0" * 64,
                )

            elif case == "missing_checklist":
                checklists = {}

            integrity_before = journal.verify_integrity()
            reports_before = journal.list_reports()
            events_before = journal.list_events()

            assert integrity_before["valid"] is True

            def assess():
                return assess_integrated_historical_economic_evidence(
                    record,
                    expected_scope=expected,
                    registry=registry,
                    journal=journal,
                    checklists=checklists,
                    assessed_at_utc=assessed_at,
                    signature=signature,
                    **scope,
                )

            if case in {"valid", "deterministic_digest"}:
                result = assess()

                assert result["protocol"] == (
                    "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V1"
                )
                assert result["status"] == (
                    "PRELIMINARY_INTEGRATED_EVIDENCE"
                )
                assert result["evidence_id"] == record.evidence_id
                assert result["record_sha256"] == record.record_sha256

                assert result["target_period"] == (
                    START.isoformat(),
                    END.isoformat(),
                )

                for field in (
                    "original_content_hash_verified",
                    "declared_key_signature_verified",
                    "declared_scope_matched",
                    "declared_key_pin_matched",
                    "target_period_covered",
                    "journal_approval_reconciled",
                    "journal_read_snapshot_verified",
                ):
                    assert result[field] is True

                for field in (
                    "independent_scope_authority_verified",
                    "independent_key_pin_verified",
                    "source_authority_verified",
                    "source_authenticated",
                    "trusted_signing_time_verified",
                    "independent_custody_verified",
                    "model_eligible",
                    "execution_authorized",
                    "promotion_authorized",
                    "release_authorized",
                ):
                    assert result[field] is False

                unsigned = dict(result)
                assessment_hash = unsigned.pop("assessment_sha256")

                encoded = json.dumps(
                    unsigned,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                    allow_nan=False,
                ).encode("ascii")

                assert assessment_hash == (
                    hashlib.sha256(encoded).hexdigest()
                )

                if case == "deterministic_digest":
                    assert assess() == result

            elif case == "active_transaction":
                journal.connection.execute("BEGIN")

                try:
                    with pytest.raises(
                        ValueError,
                        match="HISTORICAL_JOURNAL_TRANSACTION_ACTIVE",
                    ):
                        assess()

                    assert journal.connection.in_transaction

                finally:
                    journal.connection.rollback()

            else:
                errors = {
                    "invalid_signature":
                        "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
                    "invalid_document":
                        "HISTORICAL_ORIGINAL_CONTENT_MISMATCH",
                    "wrong_account":
                        "HISTORICAL_EXPECTED_ACCOUNT_PROFILE_MISMATCH",
                    "wrong_key_pin":
                        "HISTORICAL_EXPECTED_KEY_PIN_MISMATCH",
                }

                if case in errors:
                    with pytest.raises(
                        ValueError,
                        match=errors[case],
                    ):
                        assess()

                else:
                    with pytest.raises(
                        ValueError,
                        match="HISTORICAL_",
                    ):
                        assess()

            assert not journal.connection.in_transaction
            assert journal.verify_integrity() == integrity_before
            assert journal.list_reports() == reports_before
            assert journal.list_events() == events_before
            assert store.get_record(record.evidence_id) == record

        finally:
            journal.connection.close()


@pytest.mark.parametrize("case", ['valid', 'deterministic_digest', 'wider_period', 'source_id', 'broker_id', 'server_id', 'account_profile_id', 'canonical_symbol', 'broker_symbol', 'evidence_type', 'source_key_id', 'wrong_authority_pin', 'insufficient_period', 'invalid_authority_signature', 'unknown_authority', 'revoked_authority', 'expired_attestation', 'same_authority_key', 'missing_approval', 'revoked_approval', 'invalid_signature', 'active_transaction'])
def test_b45c12b3_authority_integrated_v2(tmp_path, case):
    import hashlib
    import json

    from datetime import timedelta
    from dataclasses import replace

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )
    from Core.mt5_broker_trust_registry import (
        BrokerKeyRecord,
        BrokerTrustRegistry,
    )
    from Core.economic_evidence_verifier import (
        HistoricalEconomicExpectedScope,
        canonical_historical_economic_payload,
        assess_integrated_historical_economic_evidence,
    )
    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
    )

    document = b"SYNTHETIC HISTORICAL CONTRACT SIZE 100000"
    digest = hashlib.sha256(document).hexdigest()

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes_raw()
    fingerprint = hashlib.sha256(public_key).hexdigest()

    signed_at = ACQUIRED - timedelta(days=1)
    assessed_at = REVIEWED + timedelta(days=1)

    registry = BrokerTrustRegistry([
        BrokerKeyRecord(
            source_id="SYNTHETIC_TEST",
            key_id="historical-key-a",
            server_id="synthetic-server",
            public_key_bytes=public_key,
            valid_from=signed_at - timedelta(days=30),
            valid_until=signed_at + timedelta(days=30),
            revoked=False,
        )
    ])

    with EconomicEvidenceStore(
        tmp_path / "integrated-evidence.sqlite"
    ) as store:

        record = store.append(
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_scope="HISTORICAL",
            evidence_type="contract_size",
            value="100000",
            unit="base_currency_units_per_lot",
            currency="EUR",
            source="SYNTHETIC_TEST",
            source_reference="synthetic-integrated-document",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=START,
            valid_until_utc=END,
            original_content_sha256=digest,
            verification_status="HISTORICAL_VERIFIED",
            verified_at_utc=REVIEWED,
            verified_by="reviewer-a",
        )

        checklist = replace(
            _checklist(record, approve=True),
            content_hash_matches=True,
        )

        checklists = {
            record.record_sha256: checklist,
        }

        expected = HistoricalEconomicExpectedScope(
            source_id="SYNTHETIC_TEST",
            broker_id="synthetic-broker",
            server_id="synthetic-server",
            account_profile_id="synthetic-standard",
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_type="contract_size",
            key_id="historical-key-a",
            key_fingerprint=fingerprint,
            target_start_utc=START,
            target_end_utc=END,
        )

        scope = {
            "broker_id": "synthetic-broker",
            "server_id": "synthetic-server",
            "account_profile_id": "synthetic-standard",
            "key_id": "historical-key-a",
            "signed_at_utc": signed_at,
            "original_content": document,
        }

        payload = canonical_historical_economic_payload(
            record, **scope
        )

        signature = private_key.sign(payload)

        report = _report(
            [record],
            checklists=checklists,
        )

        journal = EconomicEvidenceAuditJournal(
            tmp_path / "integrated-journal.sqlite"
        )

        try:
            stored = journal.record_report(
                "integrated-report-a",
                report.to_dict(),
                recorded_at_utc=REVIEWED,
            )

            event_fields = {
                "evidence_id": record.evidence_id,
                "evidence_sha256": record.record_sha256,
                "report_id": stored["report_id"],
                "report_sha256": stored["report_sha256"],
                "formal_verification_result": "HISTORICAL_APPROVED",
                "reviewer_id": "reviewer-a",
                "document_reference": "approval-record-a",
            }

            if case != "missing_approval":
                journal.append_event(
                    **event_fields,
                    decision_type="APPROVE",
                    decision_at_utc=REVIEWED,
                    reason="Synthetic historical approval",
                )

            if case == "revoked_approval":
                journal.append_event(
                    **event_fields,
                    decision_type="REVOKE",
                    decision_at_utc=REVIEWED + timedelta(hours=1),
                    reason="Synthetic approval revocation",
                )

            if case == "invalid_signature":
                signature = (
                    bytes([signature[0] ^ 1]) + signature[1:]
                )

            elif case == "invalid_document":
                scope["original_content"] = b"ALTERED DOCUMENT"

            elif case == "wrong_account":
                scope["account_profile_id"] = "different-profile"

            elif case == "wrong_key_pin":
                expected = replace(
                    expected,
                    key_fingerprint="0" * 64,
                )

            elif case == "missing_checklist":
                checklists = {}

            integrity_before = journal.verify_integrity()
            reports_before = journal.list_reports()
            events_before = journal.list_events()

            assert integrity_before["valid"] is True

            from Core.mt5_broker_trust_registry import (
                HistoricalAuthorityRoot,
                HistoricalAuthorityRegistry,
                HistoricalAuthorityAttestation,
                canonical_historical_authority_attestation,
            )

            from Core.economic_evidence_verifier import (
                assess_integrated_historical_economic_evidence_v2,
            )

            authority_private = Ed25519PrivateKey.generate()

            if case == "same_authority_key":
                authority_private = private_key

            authority_public = (
                authority_private.public_key().public_bytes_raw()
            )

            authority_root = HistoricalAuthorityRoot(
                authority_id="SYNTHETIC_AUTHORITY",
                key_id="authority-root-a",
                public_key_bytes=authority_public,
                expected_fingerprint=hashlib.sha256(
                    authority_public
                ).hexdigest(),
                valid_from_utc=assessed_at - timedelta(days=30),
                valid_until_utc=assessed_at + timedelta(days=30),
                acquisition_reference="SYNTHETIC_TEST_ONLY",
                revoked=(case == "revoked_authority"),
            )

            roots = (
                [] if case == "unknown_authority"
                else [authority_root]
            )

            authority_registry = HistoricalAuthorityRegistry(
                roots
            )

            attestation = HistoricalAuthorityAttestation(
                authority_id=authority_root.authority_id,
                authority_key_id=authority_root.key_id,
                attestation_id="synthetic-attestation-a",
                source_id=expected.source_id,
                broker_id=expected.broker_id,
                server_id=expected.server_id,
                account_profile_id=expected.account_profile_id,
                canonical_symbol=expected.canonical_symbol,
                broker_symbol=expected.broker_symbol,
                evidence_type=expected.evidence_type,
                source_key_id=expected.key_id,
                source_key_fingerprint=expected.key_fingerprint,
                target_start_utc=START,
                target_end_utc=END,
                issued_at_utc=assessed_at - timedelta(days=2),
                expires_at_utc=assessed_at + timedelta(days=2),
            )

            identity_fields = {
                "source_id",
                "broker_id",
                "server_id",
                "account_profile_id",
                "canonical_symbol",
                "broker_symbol",
                "evidence_type",
                "source_key_id",
            }

            if case in identity_fields:
                attestation = replace(
                    attestation,
                    **{case: "different-identity"},
                )

            elif case == "wrong_authority_pin":
                attestation = replace(
                    attestation,
                    source_key_fingerprint="0" * 64,
                )

            elif case == "wider_period":
                attestation = replace(
                    attestation,
                    target_start_utc=START - timedelta(days=1),
                )

            elif case == "insufficient_period":
                attestation = replace(
                    attestation,
                    target_start_utc=(
                        START + (END - START) / 2
                    ),
                )

            elif case == "expired_attestation":
                attestation = replace(
                    attestation,
                    expires_at_utc=assessed_at,
                )

            authority_signature = authority_private.sign(
                canonical_historical_authority_attestation(
                    attestation
                )
            )

            if case == "invalid_authority_signature":
                authority_signature = (
                    bytes([authority_signature[0] ^ 1])
                    + authority_signature[1:]
                )

            def assess():
                return (
                    assess_integrated_historical_economic_evidence_v2(
                        record,
                        expected_scope=expected,
                        registry=registry,
                        journal=journal,
                        checklists=checklists,
                        assessed_at_utc=assessed_at,
                        signature=signature,
                        authority_registry=authority_registry,
                        authority_attestation=attestation,
                        authority_signature=authority_signature,
                        **scope,
                    )
                )

            if case in {
                "valid",
                "deterministic_digest",
                "wider_period",
            }:
                result = assess()

                assert result["protocol"] == (
                    "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V2"
                )

                assert result["status"] == (
                    "PRELIMINARY_AUTHORITY_BOUND_EVIDENCE"
                )

                assert result["evidence_id"] == record.evidence_id
                assert result["record_sha256"] == record.record_sha256

                assert result["target_period"] == (
                    START.isoformat(),
                    END.isoformat(),
                )

                for field in (
                    "declared_authority_signature_verified",
                    "declared_authority_scope_matched",
                    "declared_authority_key_pin_matched",
                    "declared_authority_period_covered",
                ):
                    assert result[field] is True

                for field in (
                    "independent_acquisition_verified",
                    "independent_authority_verified",
                    "independent_scope_authority_verified",
                    "independent_key_pin_verified",
                    "independent_revocation_status_verified",
                    "source_authority_verified",
                    "source_authenticated",
                    "trusted_signing_time_verified",
                    "independent_custody_verified",
                    "model_eligible",
                    "execution_authorized",
                    "promotion_authorized",
                    "release_authorized",
                ):
                    assert result[field] is False

                def digest_of(value):
                    return hashlib.sha256(
                        json.dumps(
                            value,
                            sort_keys=True,
                            separators=(",", ":"),
                            ensure_ascii=True,
                            allow_nan=False,
                        ).encode("ascii")
                    ).hexdigest()

                unsigned = dict(result)
                digest = unsigned.pop("assessment_sha256")

                assert digest == digest_of(unsigned)

                v1 = dict(result["v1_assessment"])
                v1_digest = v1.pop("assessment_sha256")

                assert v1_digest == digest_of(v1)

                assert result[
                    "v1_assessment_sha256"
                ] == v1_digest

                assert result[
                    "authority_assessment_sha256"
                ] == digest_of(
                    result["authority_assessment"]
                )

                assert result[
                    "authority_attestation_sha256"
                ] == hashlib.sha256(
                    canonical_historical_authority_attestation(
                        attestation
                    )
                ).hexdigest()

                assert result["v1_assessment"][
                    "journal_approval_reconciled"
                ] is True

                assert result["v1_assessment"][
                    "journal_read_snapshot_verified"
                ] is True

                if case == "deterministic_digest":
                    assert assess() == result

            elif case == "active_transaction":
                journal.connection.execute("BEGIN")

                try:
                    with pytest.raises(
                        ValueError,
                        match="HISTORICAL_JOURNAL_TRANSACTION_ACTIVE",
                    ):
                        assess()

                    assert journal.connection.in_transaction

                finally:
                    journal.connection.rollback()

            else:
                errors = {
                    "wrong_authority_pin":
                        "HISTORICAL_AUTHORITY_KEY_PIN_MISMATCH",
                    "insufficient_period":
                        "HISTORICAL_AUTHORITY_PERIOD_NOT_COVERED",
                    "invalid_authority_signature":
                        "AUTHORITY_SIGNATURE_VERIFICATION_FAILED",
                    "unknown_authority":
                        "AUTHORITY_ROOT_NOT_REGISTERED",
                    "revoked_authority":
                        "AUTHORITY_ROOT_REVOKED",
                    "expired_attestation":
                        "AUTHORITY_ATTESTATION_EXPIRED",
                    "same_authority_key":
                        "AUTHORITY_SOURCE_KEY_NOT_SEPARATE",
                    "invalid_signature":
                        "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
                    "missing_approval":
                        "HISTORICAL_",
                    "revoked_approval":
                        "HISTORICAL_",
                }

                if case in identity_fields:
                    reason = (
                        "HISTORICAL_AUTHORITY_SCOPE_MISMATCH:"
                        + case
                    )
                else:
                    reason = errors[case]

                with pytest.raises(
                    ValueError, match=reason
                ):
                    assess()

            assert not journal.connection.in_transaction
            assert journal.verify_integrity() == integrity_before
            assert journal.list_reports() == reports_before
            assert journal.list_events() == events_before
            assert store.get_record(record.evidence_id) == record

        finally:
            journal.connection.close()



_N5_ACQUISITION_CASES = {
    "valid": None,
    "optional_without_pin": None,
    "earliest_assessment": None,
    "period_boundary": None,
    "preliminary": None,
    "required_missing": "HISTORICAL_V3_CONTENT_ACQUISITION_REQUIRED",
    "without_archive": "HISTORICAL_V3_ACQUISITION_ARCHIVE_REQUIRED",
    "policy_integer": "HISTORICAL_V3_CONTENT_ACQUISITION_POLICY_INVALID",
    "wrong_type": "HISTORICAL_V3_CONTENT_ACQUISITION_INVALID",
    "invalid_id": "ACQUISITION_ID_INVALID",
    "invalid_content_type": "ACQUISITION_CONTENT_TYPE_INVALID",
    "invalid_time_type": "ACQUISITION_ACQUIRED_TIME_INVALID",
    "forged_digest": "HISTORICAL_V3_ACQUISITION_RESULT_MISMATCH",
    "integer_digest_flag": "HISTORICAL_V3_ACQUISITION_RESULT_MISMATCH",
    "wrong_pin": "ACQUISITION_CONTENT_DIGEST_MISMATCH",
    "other_source": "HISTORICAL_V3_ACQUISITION_SOURCE_MISMATCH",
    "other_reference": "HISTORICAL_V3_ACQUISITION_REFERENCE_MISMATCH",
    "other_document": "HISTORICAL_V3_ACQUISITION_DIGEST_MISMATCH",
    "equal_digest_other_bytes": "HISTORICAL_V3_ACQUISITION_BYTES_MISMATCH",
    "other_acquisition_time": "HISTORICAL_V3_ACQUISITION_TIME_MISMATCH",
    "before_acquisition": "ACQUISITION_TIME_IN_FUTURE",
    "after_assessment": "HISTORICAL_V3_ACQUISITION_CHRONOLOGY_INVALID",
    "signed_after_acquisition": "HISTORICAL_V3_ACQUISITION_CHRONOLOGY_INVALID",
    "future_period": "HISTORICAL_V3_ACQUISITION_PERIOD_INVALID",
    "reversed_period": "HISTORICAL_V3_ACQUISITION_PERIOD_INVALID",
}


@pytest.mark.parametrize("case", [
    "valid",
    "deterministic_digest",
    "b45c24_external_valid",
    "b45c24_external_after_issuance",
    "b45c24_external_tampered_document",
    "b45c24_external_invalid_signature",
    "acquisition_wrong_authority",
    "acquisition_after_issuance",
    "acquisition_tampered_document",
    "revocation_wrong_authority",
    "revocation_revoked",
    "revocation_unknown",
    "revocation_stale",
    "revocation_before_attestation",
    "economic_timestamp_wrong_subject",
    "economic_timestamp_after_acquisition",
    "attestation_timestamp_wrong_subject",
    "revocation_timestamp_wrong_subject",
    "duplicate_timestamp_id",
    "invalid_timestamp_signature",
    "custody_wrong_archive",
    "custody_wrong_object",
    "custody_wrong_evidence",
    "custody_before_signing",
    "custody_tampered_manifest",
    "custody_insufficient_retention",
    "custody_invalid_signature",
    "shared_role_key",
    "missing_journal_approval",
    "revoked_journal_approval",
    "invalid_economic_signature",
    "persistent_valid",
    "persistent_reopen",
    "persistent_wrong_authority",
    "persistent_revoked",
    "persistent_unknown",
    "persistent_rollback",
    "checkpoint_valid",
    "checkpoint_required_missing",
    "checkpoint_invalid_signature",
    "checkpoint_wrong_custodian",
    "checkpoint_pending",
    "checkpoint_replay",
    "checkpoint_missing_store",
    "checkpoint_negative_revocation",
    "n2_archive_required_valid",
    "n2_archive_optional_valid",
    "n2_archive_preliminary",
    "n2_archive_absent",
    "n2_archive_document_missing",
    "n2_archive_document_tampered",
    "n2_archive_input_mismatch",
    "n2_archive_retrieval_mismatch",
    *("n5_" + name for name in _N5_ACQUISITION_CASES),
])
def test_b45c18c_integrated_historical_evidence_v3(
    tmp_path, case
):
    import hashlib
    import json

    from Database.historical_revocation_store import (
        HistoricalRevocationStore,
        HistoricalRevocationStoreError,
    )

    checkpoint_case = case.startswith("checkpoint_")

    persistent_case = (
        case.startswith("persistent_")
        or (
            checkpoint_case
            and case != "checkpoint_missing_store"
        )
    )
    revocation_store = None
    revocation_store_path = (
        tmp_path / "v3-revocation-history.sqlite3"
    )

    if persistent_case:
        HistoricalRevocationStore.initialize(
            revocation_store_path
        )
        revocation_store = HistoricalRevocationStore(
            revocation_store_path
        )

    from dataclasses import replace
    from datetime import timedelta

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from Database.economic_evidence_store import (
        EconomicEvidenceStore,
    )

    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
    )

    from Core.economic_evidence_verifier import (
        HistoricalEconomicExpectedScope,
        canonical_historical_economic_payload,
        assess_integrated_historical_economic_evidence_v3,
    )

    from Core.mt5_broker_trust_registry import (
        BrokerKeyRecord,
        BrokerTrustRegistry,
        HistoricalAuthorityRoot,
        HistoricalAuthorityRegistry,
        HistoricalAuthorityAttestation,
        HistoricalAuthorityAcquisition,
        HistoricalAuthorityRevocationEvidence,
        HistoricalAuthorityTimestampEvidence,
        HistoricalAuthorityCustodyReceipt,
        canonical_historical_authority_key_document,
        canonical_historical_authority_attestation,
        canonical_historical_authority_revocation,
        canonical_historical_authority_timestamp,
        canonical_historical_authority_custody,
        canonical_historical_custody_manifest,
        historical_signed_subject_sha256,
        HistoricalRevocationCheckpointEvidence,
        HistoricalRevocationCheckpointRequest,
        canonical_historical_revocation_checkpoint,
    )

    def digest(content):
        return hashlib.sha256(content).hexdigest()

    def public(private):
        return private.public_key().public_bytes_raw()

    def assessment_digest(result):
        unsigned = dict(result)
        expected = unsigned.pop("assessment_sha256")

        encoded = json.dumps(
            unsigned,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

        assert digest(encoded) == expected

    document = b"SYNTHETIC HISTORICAL CONTRACT SIZE 100000"

    signed_at = ACQUIRED - timedelta(days=1)
    assessed_at = REVIEWED + timedelta(days=1)

    authority_issued = (
        assessed_at - timedelta(seconds=90)
    )

    observed_at = (
        assessed_at - timedelta(seconds=60)
    )

    revocation_issued = (
        assessed_at - timedelta(seconds=30)
    )

    source_private = Ed25519PrivateKey.generate()
    authority_private = Ed25519PrivateKey.generate()
    responder_private = Ed25519PrivateKey.generate()
    timestamp_private = Ed25519PrivateKey.generate()
    custodian_private = Ed25519PrivateKey.generate()
    other_private = Ed25519PrivateKey.generate()

    if case == "shared_role_key":
        custodian_private = authority_private

    source_public = public(source_private)
    fingerprint = digest(source_public)

    registry = BrokerTrustRegistry([
        BrokerKeyRecord(
            source_id="SYNTHETIC_TEST",
            key_id="historical-key-a",
            server_id="synthetic-server",
            public_key_bytes=source_public,
            valid_from=signed_at - timedelta(days=30),
            valid_until=signed_at + timedelta(days=30),
            revoked=False,
        )
    ])

    def make_root(identity, private):
        return HistoricalAuthorityRoot(
            authority_id=identity,
            key_id="KEY_A",
            public_key_bytes=public(private),
            expected_fingerprint=digest(public(private)),
            valid_from_utc=(
                min(signed_at, assessed_at)
                - timedelta(days=365)
            ),
            valid_until_utc=(
                assessed_at + timedelta(days=365)
            ),
            acquisition_reference=identity + "_REFERENCE",
        )

    authority = make_root(
        "TEST_AUTHORITY", authority_private
    )

    responder = make_root(
        "TEST_RESPONDER", responder_private
    )

    timestamp_root = make_root(
        "TEST_TIMESTAMP", timestamp_private
    )

    custodian = make_root(
        "TEST_CUSTODIAN", custodian_private
    )

    other = make_root(
        "OTHER_AUTHORITY", other_private
    )

    authority_registry = HistoricalAuthorityRegistry([
        authority,
        other,
    ])

    responder_registry = HistoricalAuthorityRegistry([
        responder,
    ])

    timestamp_registry = HistoricalAuthorityRegistry([
        timestamp_root,
    ])

    custodian_registry = HistoricalAuthorityRegistry([
        custodian,
    ])

    with EconomicEvidenceStore(
        tmp_path / "v3-evidence.sqlite"
    ) as store:

        record = store.append(
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_scope="HISTORICAL",
            evidence_type="contract_size",
            value="100000",
            unit="base_currency_units_per_lot",
            currency="EUR",
            source="SYNTHETIC_TEST",
            source_reference="synthetic-integrated-document",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=START,
            valid_until_utc=ACQUIRED if case == "n5_period_boundary" else END,
            original_content_sha256=digest(document),
            verification_status="HISTORICAL_VERIFIED",
            verified_at_utc=REVIEWED,
            verified_by="reviewer-a",
        )

        checklist = replace(
            _checklist(record, approve=True),
            content_hash_matches=True,
        )

        checklists = {
            record.record_sha256: checklist,
        }

        expected = HistoricalEconomicExpectedScope(
            source_id="SYNTHETIC_TEST",
            broker_id="synthetic-broker",
            server_id="synthetic-server",
            account_profile_id="synthetic-standard",
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_type="contract_size",
            key_id="historical-key-a",
            key_fingerprint=fingerprint,
            target_start_utc=START,
            target_end_utc=END,
        )

        scope = {
            "broker_id": "synthetic-broker",
            "server_id": "synthetic-server",
            "account_profile_id": "synthetic-standard",
            "key_id": "historical-key-a",
            "signed_at_utc": signed_at,
            "original_content": document,
        }

        economic_payload = (
            canonical_historical_economic_payload(
                record, **scope
            )
        )

        economic_signature = source_private.sign(
            economic_payload
        )

        attestation = HistoricalAuthorityAttestation(
            authority_id=authority.authority_id,
            authority_key_id=authority.key_id,
            attestation_id="ATTESTATION_A",
            source_id=expected.source_id,
            broker_id=expected.broker_id,
            server_id=expected.server_id,
            account_profile_id=expected.account_profile_id,
            canonical_symbol=expected.canonical_symbol,
            broker_symbol=expected.broker_symbol,
            evidence_type=expected.evidence_type,
            source_key_id=expected.key_id,
            source_key_fingerprint=fingerprint,
            target_start_utc=START,
            target_end_utc=END,
            issued_at_utc=authority_issued,
            expires_at_utc=(
                assessed_at + timedelta(days=1)
            ),
        )

        attestation_payload = (
            canonical_historical_authority_attestation(
                attestation
            )
        )

        authority_signature = authority_private.sign(
            attestation_payload
        )

        acquired_root = (
            other
            if case == "acquisition_wrong_authority"
            else authority
        )

        authority_document = (
            canonical_historical_authority_key_document(
                acquired_root
            )
        )

        acquisition = HistoricalAuthorityAcquisition(
            acquisition_id="ACQUISITION_A",
            authority_id=acquired_root.authority_id,
            authority_key_id=acquired_root.key_id,
            authority_key_fingerprint=(
                acquired_root.fingerprint
            ),
            acquisition_reference=(
                acquired_root.acquisition_reference
            ),
            origin=(
                "EXTERNAL_DECLARATION"
                if case.startswith("b45c24_external_")
                else "SYNTHETIC"
            ),
            provider_id="TEST_PROVIDER",
            channel_id="TEST_CHANNEL",
            document_sha256=digest(authority_document),
            acquired_at_utc=(
                authority_issued - timedelta(days=1)
            ),
        )

        if case in (
            "acquisition_after_issuance",
            "b45c24_external_after_issuance",
        ):
            acquisition = replace(
                acquisition,
                acquired_at_utc=(
                    authority_issued + timedelta(seconds=1)
                ),
            )

        if case == "acquisition_tampered_document":
            authority_document += b" altered"

        revocation_root = (
            other
            if case in (
                "revocation_wrong_authority",
                "persistent_wrong_authority",
            )
            else authority
        )

        revocation = HistoricalAuthorityRevocationEvidence(
            evidence_id="REVOCATION_A",
            authority_id=revocation_root.authority_id,
            authority_key_id=revocation_root.key_id,
            authority_key_fingerprint=(
                revocation_root.fingerprint
            ),
            responder_id=responder.authority_id,
            responder_key_id=responder.key_id,
            responder_key_fingerprint=responder.fingerprint,
            status="GOOD",
            observed_at_utc=observed_at,
            issued_at_utc=revocation_issued,
            expires_at_utc=(
                assessed_at + timedelta(minutes=5)
            ),
        )

        if case == "revocation_revoked":
            revocation = replace(
                revocation,
                status="REVOKED",
                revoked_at_utc=observed_at,
            )

        if case == "revocation_unknown":
            revocation = replace(
                revocation,
                status="UNKNOWN",
            )

        if case == "revocation_stale":
            revocation = replace(
                revocation,
                observed_at_utc=(
                    assessed_at - timedelta(seconds=121)
                ),
            )

        if case == "revocation_before_attestation":
            revocation = replace(
                revocation,
                observed_at_utc=(
                    authority_issued - timedelta(seconds=1)
                ),
            )

        revocation_payload = (
            canonical_historical_authority_revocation(
                revocation
            )
        )

        revocation_signature = responder_private.sign(
            revocation_payload
        )

        def make_timestamp(
            identity,
            subject_type,
            subject_id,
            payload,
            signature,
            signer,
            signed_time,
        ):
            return HistoricalAuthorityTimestampEvidence(
                timestamp_id=identity,
                subject_type=subject_type,
                subject_id=subject_id,
                subject_sha256=(
                    historical_signed_subject_sha256(
                        payload,
                        signature,
                    )
                ),
                subject_signer_fingerprint=(
                    digest(public(signer))
                ),
                timestamp_authority_id=(
                    timestamp_root.authority_id
                ),
                timestamp_key_id=timestamp_root.key_id,
                timestamp_key_fingerprint=(
                    timestamp_root.fingerprint
                ),
                timestamped_at_utc=(
                    signed_time + timedelta(seconds=5)
                ),
            )

        economic_time = make_timestamp(
            "TIMESTAMP_ECONOMIC",
            "HISTORICAL_ECONOMIC_SIGNATURE",
            record.evidence_id,
            economic_payload,
            economic_signature,
            source_private,
            signed_at,
        )

        attestation_time = make_timestamp(
            "TIMESTAMP_ATTESTATION",
            "AUTHORITY_ATTESTATION",
            attestation.attestation_id,
            attestation_payload,
            authority_signature,
            authority_private,
            authority_issued,
        )

        revocation_time = make_timestamp(
            "TIMESTAMP_REVOCATION",
            "AUTHORITY_REVOCATION",
            revocation.evidence_id,
            revocation_payload,
            revocation_signature,
            responder_private,
            revocation.issued_at_utc,
        )

        max_delay = 60

        if case == "economic_timestamp_wrong_subject":
            economic_time = replace(
                economic_time,
                subject_id="OTHER_EVIDENCE",
            )

        if case == "economic_timestamp_after_acquisition":
            economic_time = replace(
                economic_time,
                timestamped_at_utc=(
                    ACQUIRED + timedelta(microseconds=1)
                ),
            )

        if case == "attestation_timestamp_wrong_subject":
            attestation_time = replace(
                attestation_time,
                subject_id="OTHER_ATTESTATION",
            )

        if case == "revocation_timestamp_wrong_subject":
            revocation_time = replace(
                revocation_time,
                subject_id="OTHER_REVOCATION",
            )

        if case == "duplicate_timestamp_id":
            revocation_time = replace(
                revocation_time,
                timestamp_id=attestation_time.timestamp_id,
            )

        def sign_timestamp(evidence):
            return timestamp_private.sign(
                canonical_historical_authority_timestamp(
                    evidence
                )
            )

        economic_time_signature = sign_timestamp(
            economic_time
        )

        if case == "invalid_timestamp_signature":
            economic_time_signature = other_private.sign(
                canonical_historical_authority_timestamp(
                    economic_time
                )
            )

        manifest = canonical_historical_custody_manifest(
            evidence_id=record.evidence_id,
            original_content=document,
            subject_payload=economic_payload,
            subject_signature=economic_signature,
            producer_public_key=source_public,
        )

        receipt = HistoricalAuthorityCustodyReceipt(
            receipt_id="RECEIPT_A",
            archive_id="ARCHIVE_A",
            archive_object_id="OBJECT_A",
            evidence_id=record.evidence_id,
            document_sha256=digest(document),
            signed_subject_sha256=(
                historical_signed_subject_sha256(
                    economic_payload,
                    economic_signature,
                )
            ),
            manifest_sha256=digest(manifest),
            producer_key_fingerprint=fingerprint,
            custodian_id=custodian.authority_id,
            custodian_key_id=custodian.key_id,
            custodian_key_fingerprint=custodian.fingerprint,
            deposited_at_utc=(
                signed_at + timedelta(seconds=10)
            ),
            receipt_issued_at_utc=(
                signed_at + timedelta(seconds=20)
            ),
            retain_until_utc=(
                assessed_at + timedelta(days=365)
            ),
        )

        if case == "custody_wrong_archive":
            receipt = replace(
                receipt, archive_id="OTHER_ARCHIVE"
            )

        if case == "custody_wrong_object":
            receipt = replace(
                receipt, archive_object_id="OTHER_OBJECT"
            )

        if case == "custody_wrong_evidence":
            receipt = replace(
                receipt, evidence_id="OTHER_EVIDENCE"
            )

        if case == "custody_before_signing":
            receipt = replace(
                receipt,
                deposited_at_utc=(
                    signed_at - timedelta(seconds=1)
                ),
            )

        if case == "custody_tampered_manifest":
            manifest += b" altered"

        if case == "custody_insufficient_retention":
            receipt = replace(
                receipt,
                retain_until_utc=(
                    assessed_at + timedelta(days=30)
                ),
            )

        custody_signature = custodian_private.sign(
            canonical_historical_authority_custody(
                receipt
            )
        )

        if case == "custody_invalid_signature":
            custody_signature = other_private.sign(
                canonical_historical_authority_custody(
                    receipt
                )
            )

        report = _report(
            [record],
            checklists=checklists,
        )

        journal = EconomicEvidenceAuditJournal(
            tmp_path / "v3-journal.sqlite"
        )

        try:
            stored = journal.record_report(
                "v3-report-a",
                report.to_dict(),
                recorded_at_utc=REVIEWED,
            )

            event_fields = {
                "evidence_id": record.evidence_id,
                "evidence_sha256": record.record_sha256,
                "report_id": stored["report_id"],
                "report_sha256": stored["report_sha256"],
                "formal_verification_result":
                    "HISTORICAL_APPROVED",
                "reviewer_id": "reviewer-a",
                "document_reference": "approval-record-a",
            }

            if case != "missing_journal_approval":
                journal.append_event(
                    **event_fields,
                    decision_type="APPROVE",
                    decision_at_utc=REVIEWED,
                    reason="Synthetic historical approval",
                )

            if case == "revoked_journal_approval":
                journal.append_event(
                    **event_fields,
                    decision_type="REVOKE",
                    decision_at_utc=(
                        REVIEWED + timedelta(hours=1)
                    ),
                    reason="Synthetic approval revocation",
                )

            if case in (
                "invalid_economic_signature",
                "b45c24_external_invalid_signature",
            ):
                economic_signature = other_private.sign(
                    economic_payload
                )

            integrity_before = journal.verify_integrity()
            reports_before = journal.list_reports()
            events_before = journal.list_events()

            checkpoint_options = {}

            def verification_arguments(**options):
                return dict(
                        expected_scope=expected,
                        registry=registry,
                        journal=journal,
                        checklists=checklists,
                        signature=economic_signature,
                        authority_signature=authority_signature,
                        responder_registry=responder_registry,
                        expected_responder_id=responder.authority_id,
                        expected_responder_key_id=responder.key_id,
                        expected_responder_fingerprint=responder.fingerprint,
                        revocation_evidence=revocation,
                        revocation_signature=revocation_signature,
                        revocation_store=revocation_store,
                        max_observation_age_seconds=120,
                        timestamp_registry=timestamp_registry,
                        expected_timestamp_authority_id=timestamp_root.authority_id,
                        expected_timestamp_key_id=timestamp_root.key_id,
                        expected_timestamp_key_fingerprint=timestamp_root.fingerprint,
                        economic_timestamp=economic_time,
                        economic_timestamp_signature=economic_time_signature,
                        attestation_timestamp=attestation_time,
                        attestation_timestamp_signature=sign_timestamp(
                            attestation_time
                        ),
                        revocation_timestamp=revocation_time,
                        revocation_timestamp_signature=sign_timestamp(
                            revocation_time
                        ),
                        max_timestamp_delay_seconds=max_delay,
                        custodian_registry=custodian_registry,
                        expected_custodian_id=custodian.authority_id,
                        expected_custodian_key_id=custodian.key_id,
                        expected_custodian_fingerprint=custodian.fingerprint,
                        expected_archive_id="ARCHIVE_A",
                        expected_archive_object_id="OBJECT_A",
                        custody_receipt=receipt,
                        custody_manifest=manifest,
                        custody_signature=custody_signature,
                        minimum_retain_until_utc=(
                            assessed_at + timedelta(days=180)
                        ),
                        **checkpoint_options,
                        **(scope | options),
                )

            def assess(**options):

                if case.startswith("b45c24_external_"):

                    from Core.historical_evidence_acquisition import (
                        acquire_historical_content,
                        assess_external_authority_economic_evidence_v3,
                    )

                    from Core.mt5_broker_trust_registry import (
                        assess_historical_authority_acquisition,
                    )

                    acquired_authority = acquire_historical_content(
                        acquisition_id=acquisition.acquisition_id,
                        declared_source_id=acquisition.authority_id,
                        source_reference=(
                            "https://authority.example/key.json"
                        ),
                        original_content=authority_document,
                        acquired_at_utc=acquisition.acquired_at_utc,
                        assessed_at_utc=acquisition.acquired_at_utc,
                        expected_content_sha256=(
                            acquisition.document_sha256
                        ),
                        max_content_bytes=65536,
                    )

                    provenance_assessment = (
                        assess_historical_authority_acquisition(
                            acquisition,
                            registry=authority_registry,
                            original_content=authority_document,
                            assessed_at_utc=(
                                acquired_authority.assessed_at_utc
                            ),
                        )
                    )

                    if case == "b45c24_external_tampered_document":
                        acquired_authority = replace(
                            acquired_authority,
                            original_content=(
                                authority_document + b" altered"
                            ),
                        )

                    return (
                        assess_external_authority_economic_evidence_v3(
                            record,
                            acquired=acquired_authority,
                            provenance=acquisition,
                            assessment=provenance_assessment,
                            authority_registry=authority_registry,
                            authority_attestation=attestation,
                            assessed_at_utc=assessed_at,
                            **verification_arguments(**options),
                        )
                    )

                return (
                    assess_integrated_historical_economic_evidence_v3(
                        record,
                        expected_scope=expected,
                        registry=registry,
                        journal=journal,
                        checklists=checklists,
                        assessed_at_utc=assessed_at,
                        signature=economic_signature,
                        authority_registry=authority_registry,
                        authority_attestation=attestation,
                        authority_signature=authority_signature,
                        authority_acquisition=acquisition,
                        authority_key_document=authority_document,
                        responder_registry=responder_registry,
                        expected_responder_id=responder.authority_id,
                        expected_responder_key_id=responder.key_id,
                        expected_responder_fingerprint=responder.fingerprint,
                        revocation_evidence=revocation,
                        revocation_signature=revocation_signature,
                        revocation_store=revocation_store,
                        max_observation_age_seconds=120,
                        timestamp_registry=timestamp_registry,
                        expected_timestamp_authority_id=timestamp_root.authority_id,
                        expected_timestamp_key_id=timestamp_root.key_id,
                        expected_timestamp_key_fingerprint=timestamp_root.fingerprint,
                        economic_timestamp=economic_time,
                        economic_timestamp_signature=economic_time_signature,
                        attestation_timestamp=attestation_time,
                        attestation_timestamp_signature=sign_timestamp(
                            attestation_time
                        ),
                        revocation_timestamp=revocation_time,
                        revocation_timestamp_signature=sign_timestamp(
                            revocation_time
                        ),
                        max_timestamp_delay_seconds=max_delay,
                        custodian_registry=custodian_registry,
                        expected_custodian_id=custodian.authority_id,
                        expected_custodian_key_id=custodian.key_id,
                        expected_custodian_fingerprint=custodian.fingerprint,
                        expected_archive_id="ARCHIVE_A",
                        expected_archive_object_id="OBJECT_A",
                        custody_receipt=receipt,
                        custody_manifest=manifest,
                        custody_signature=custody_signature,
                        minimum_retain_until_utc=(
                            assessed_at + timedelta(days=180)
                        ),
                        **checkpoint_options,
                        **(scope | options),
                    )
                )

            errors = {
                "b45c24_external_after_issuance":
                    "EXTERNAL_V3_CHRONOLOGY_INVALID",
                "b45c24_external_tampered_document":
                    "ACQUISITION_CONTENT_DIGEST_MISMATCH",
                "b45c24_external_invalid_signature":
                    "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
                "acquisition_wrong_authority":
                    "HISTORICAL_V3_ACQUISITION_AUTHORITY_MISMATCH",
                "acquisition_after_issuance":
                    "HISTORICAL_V3_AUTHORITY_ACQUIRED_AFTER_ISSUANCE",
                "acquisition_tampered_document":
                    "AUTHORITY_ACQUISITION_DOCUMENT_HASH_MISMATCH",
                "revocation_wrong_authority":
                    "HISTORICAL_V3_REVOCATION_AUTHORITY_MISMATCH",
                "revocation_revoked":
                    "AUTHORITY_REVOCATION_CONFIRMED_DECLARED",
                "revocation_unknown":
                    "AUTHORITY_REVOCATION_STATUS_UNKNOWN",
                "revocation_stale":
                    "AUTHORITY_REVOCATION_EVIDENCE_STALE",
                "revocation_before_attestation":
                    "HISTORICAL_V3_REVOCATION_PRECEDES_ATTESTATION",
                "economic_timestamp_wrong_subject":
                    "AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH",
                "economic_timestamp_after_acquisition":
                    "AUTHORITY_TIMESTAMP_DELAY_EXCEEDED",
                "attestation_timestamp_wrong_subject":
                    "AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH",
                "revocation_timestamp_wrong_subject":
                    "AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH",
                "duplicate_timestamp_id":
                    "HISTORICAL_V3_DUPLICATE_TIMESTAMP_ID",
                "invalid_timestamp_signature":
                    "AUTHORITY_TIMESTAMP_SIGNATURE_VERIFICATION_FAILED",
                "custody_wrong_archive":
                    "AUTHORITY_CUSTODY_SCOPE_MISMATCH:archive_id",
                "custody_wrong_object":
                    "AUTHORITY_CUSTODY_SCOPE_MISMATCH:archive_object_id",
                "custody_wrong_evidence":
                    "AUTHORITY_CUSTODY_SCOPE_MISMATCH:evidence_id",
                "custody_before_signing":
                    "HISTORICAL_V3_CUSTODY_CHRONOLOGY_INVALID",
                "custody_tampered_manifest":
                    "AUTHORITY_CUSTODY_MANIFEST_HASH_MISMATCH",
                "custody_insufficient_retention":
                    "AUTHORITY_CUSTODY_RETENTION_INSUFFICIENT",
                "custody_invalid_signature":
                    "AUTHORITY_CUSTODY_SIGNATURE_VERIFICATION_FAILED",
                "shared_role_key":
                    "HISTORICAL_V3_ROLE_KEYS_NOT_SEPARATE",
                "invalid_economic_signature":
                    "HISTORICAL_SIGNATURE_VERIFICATION_FAILED",
            }

            if case.startswith("n5_"):
                name = case.removeprefix("n5_")
                if name == "future_period":
                    record = replace(record, valid_until_utc=ACQUIRED + timedelta(microseconds=1))
                elif name == "reversed_period":
                    record = replace(record, valid_from_utc=END + timedelta(microseconds=1))
                _check_v3_content_acquisition(
                    name, tmp_path, assess, record, document, assessed_at, assessment_digest
                )
            elif case.startswith("n2_archive_"):
                _check_v3_local_archive(
                    case, tmp_path, assess, record, document, assessment_digest
                )
            elif checkpoint_case:

                checkpoint_options[
                    "require_revocation_checkpoint"
                ] = True

                if case in (
                    "checkpoint_missing_store",
                    "checkpoint_required_missing",
                ):
                    reason = (
                        "HISTORICAL_V3_CHECKPOINT_STORE_REQUIRED"
                        if case == "checkpoint_missing_store"
                        else "HISTORICAL_V3_CHECKPOINT_INPUTS_REQUIRED"
                    )

                    with pytest.raises(ValueError, match=reason):
                        assess()

                else:
                    checkpoint_options.clear()

                    initial = assess()

                    assert initial["revocation_assessment"][
                        "local_revocation_history_checked"
                    ] is True

                    confirmed = revocation_store.checkpoint()

                    assert confirmed["event_count"] == 1

                    if case == "checkpoint_pending":
                        confirmed = dict(confirmed)
                        confirmed["event_count"] = 0
                        confirmed["chain_head_sha256"] = "0" * 64

                    wrong_custodian = (
                        case == "checkpoint_wrong_custodian"
                    )

                    request_custodian_id = (
                        "WRONG_CUSTODIAN"
                        if wrong_custodian
                        else custodian.authority_id
                    )

                    request = HistoricalRevocationCheckpointRequest(
                        archive_id=confirmed["archive_id"],
                        custodian_id=request_custodian_id,
                        custodian_key_id=custodian.key_id,
                        custodian_key_fingerprint=custodian.fingerprint,
                        max_response_age_seconds=300,
                    )

                    request_payload = request.request_payload()

                    requested = datetime.fromisoformat(
                        request_payload["requested_at_utc"]
                    )

                    checkpoint_evidence = (
                        HistoricalRevocationCheckpointEvidence(
                            checkpoint_id="V3_CHECKPOINT_A",
                            archive_id=confirmed["archive_id"],
                            event_count=confirmed["event_count"],
                            chain_head_sha256=(
                                confirmed["chain_head_sha256"]
                            ),
                            custodian_id=request_custodian_id,
                            custodian_key_id=custodian.key_id,
                            custodian_key_fingerprint=(
                                custodian.fingerprint
                            ),
                            request_nonce=(
                                request_payload["request_nonce"]
                            ),
                            requested_at_utc=requested,
                            issued_at_utc=requested,
                            expires_at_utc=(
                                requested + timedelta(minutes=10)
                            ),
                        )
                    )

                    checkpoint_signature = custodian_private.sign(
                        canonical_historical_revocation_checkpoint(
                            checkpoint_evidence
                        )
                    )

                    if case == "checkpoint_invalid_signature":
                        checkpoint_signature = (
                            bytes([checkpoint_signature[0] ^ 1])
                            + checkpoint_signature[1:]
                        )

                    checkpoint_options.update({
                        "require_revocation_checkpoint": True,
                        "revocation_checkpoint_request": request,
                        "revocation_checkpoint_evidence":
                            checkpoint_evidence,
                        "revocation_checkpoint_signature":
                            checkpoint_signature,
                    })

                    if case == "checkpoint_negative_revocation":
                        revocation = replace(
                            revocation,
                            evidence_id="CHECKPOINT_REVOKED",
                            status="REVOKED",
                            revoked_at_utc=revocation.observed_at_utc,
                        )

                        revocation_signature = responder_private.sign(
                            canonical_historical_authority_revocation(
                                revocation
                            )
                        )

                        with pytest.raises(
                            ValueError,
                            match="AUTHORITY_REVOCATION_CONFIRMED_DECLARED",
                        ):
                            assess()

                        assert revocation_store.checkpoint()[
                            "event_count"
                        ] == 2

                        assert request.consumed is False

                    elif case in (
                        "checkpoint_invalid_signature",
                        "checkpoint_wrong_custodian",
                        "checkpoint_pending",
                    ):
                        reasons = {
                            "checkpoint_invalid_signature":
                                "SIGNATURE_FAILED",
                            "checkpoint_wrong_custodian":
                                "HISTORICAL_V3_CHECKPOINT_CUSTODIAN_MISMATCH",
                            "checkpoint_pending":
                                "HISTORICAL_V3_CHECKPOINT_CONFIRMATION_PENDING",
                        }

                        with pytest.raises(
                            ValueError, match=reasons[case]
                        ):
                            assess()

                        assert request.consumed is (
                            not wrong_custodian
                        )

                    else:
                        result = assess()

                        assert result["status"] == (
                            "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
                        )

                        assert result[
                            "declared_revocation_checkpoint_reconciled"
                        ] is True

                        component = result[
                            "revocation_checkpoint_assessment"
                        ]

                        assert component["local_checkpoint"] == confirmed
                        assert component["declared_checkpoint"] == confirmed

                        assert component[
                            "external_confirmation_pending"
                        ] is False

                        assessment_digest(component)
                        assessment_digest(result)

                        assert result[
                            "revocation_checkpoint_assessment_sha256"
                        ] == component["assessment_sha256"]

                        for field in (
                            "independent_checkpoint_current_verified",
                            "independent_revocation_status_verified",
                            "revocation_rollback_protection_verified",
                            "source_authenticated",
                            "model_eligible",
                            "execution_authorized",
                            "promotion_authorized",
                            "release_authorized",
                        ):
                            assert result[field] is False

                        assert request.consumed is True

                        if case == "checkpoint_replay":
                            with pytest.raises(
                                ValueError,
                                match="ALREADY_CONSUMED",
                            ):
                                assess()

                    if case != "checkpoint_negative_revocation":
                        assert revocation_store.checkpoint()[
                            "event_count"
                        ] == 1

            elif case == "persistent_wrong_authority":
                before = revocation_store.verify_integrity()

                with pytest.raises(
                    ValueError,
                    match="HISTORICAL_V3_REVOCATION_AUTHORITY_MISMATCH",
                ):
                    assess()

                assert revocation_store.verify_integrity() == before

            elif case in (
                "persistent_revoked",
                "persistent_unknown",
                "persistent_rollback",
            ):
                initial = assess()

                assert initial["revocation_assessment"][
                    "local_revocation_history_checked"
                ] is True

                original_revocation = revocation
                original_signature = revocation_signature

                before = revocation_store.verify_integrity()

                if case == "persistent_revoked":
                    revocation = replace(
                        original_revocation,
                        evidence_id="PERSISTENT_REVOKED",
                        status="REVOKED",
                        revoked_at_utc=(
                            original_revocation.observed_at_utc
                        ),
                    )

                    reason = (
                        "AUTHORITY_REVOCATION_CONFIRMED_DECLARED"
                    )

                elif case == "persistent_unknown":
                    revocation = replace(
                        original_revocation,
                        evidence_id="PERSISTENT_UNKNOWN",
                        status="UNKNOWN",
                    )

                    reason = (
                        "AUTHORITY_REVOCATION_STATUS_UNKNOWN"
                    )

                else:
                    revocation = replace(
                        original_revocation,
                        evidence_id="PERSISTENT_NEWER_GOOD",
                        observed_at_utc=(
                            original_revocation.observed_at_utc
                            + timedelta(seconds=1)
                        ),
                        issued_at_utc=(
                            original_revocation.issued_at_utc
                            + timedelta(seconds=1)
                        ),
                    )

                    reason = "AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH"

                revocation_signature = responder_private.sign(
                    canonical_historical_authority_revocation(
                        revocation
                    )
                )

                with pytest.raises(ValueError, match=reason):
                    assess()

                after = revocation_store.verify_integrity()

                assert after != before

                revocation = original_revocation
                revocation_signature = original_signature

                revocation_store = HistoricalRevocationStore(
                    revocation_store_path
                )

                expected_reason = (
                    "REVOCATION_PERMANENT_BLOCK"
                    if case == "persistent_revoked"
                    else "REVOCATION_ROLLBACK_DETECTED"
                )

                with pytest.raises(
                    HistoricalRevocationStoreError,
                    match=expected_reason,
                ):
                    assess()

                assert revocation_store.verify_integrity() == after

            elif case in errors:
                with pytest.raises(
                    ValueError, match=errors[case]
                ):
                    assess()

            elif case in (
                "missing_journal_approval",
                "revoked_journal_approval",
            ):
                with pytest.raises(ValueError):
                    assess()

            else:
                result = assess()

                if persistent_case:
                    component = result["revocation_assessment"]

                    assert component[
                        "local_revocation_history_checked"
                    ] is True

                    revocation_receipt = component[
                        "local_revocation_persistence_receipt"
                    ]

                    assert revocation_receipt["sequence"] == 1
                    assert revocation_receipt["declared_status"] == "GOOD"

                    assert (
                        revocation_receipt["evidence_sha256"]
                        == component["evidence_sha256"]
                    )

                    assert (
                        "idempotent_replay" not in revocation_receipt
                    )

                    assert result[
                        "revocation_rollback_protection_verified"
                    ] is False

                    if case == "persistent_reopen":
                        before = (
                            revocation_store.verify_integrity()
                        )

                        revocation_store = HistoricalRevocationStore(
                            revocation_store_path
                        )

                        assert assess() == result

                        assert (
                            revocation_store.verify_integrity()
                            == before
                        )

                assert result["status"] == (
                    "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
                )

                assert result["evidence_id"] == (
                    record.evidence_id
                )

                assert result["record_sha256"] == (
                    record.record_sha256
                )

                for field in (
                    "declared_authority_provenance_reconciled",
                    "declared_authority_revocation_reconciled",
                    "declared_timestamp_chain_reconciled",
                    "declared_custody_reconciled",
                    "declared_cross_component_chronology_valid",
                    "declared_role_keys_separate",
                    "declared_original_materials_reconciled",
                ):
                    assert result[field] is True

                for field in (
                    "independent_acquisition_verified",
                    "independent_authority_verified",
                    "independent_scope_authority_verified",
                    "independent_key_pin_verified",
                    "independent_revocation_status_verified",
                    "revocation_rollback_protection_verified",
                    "trusted_signing_time_verified",
                    "independent_archive_retrieval_verified",
                    "independent_archive_immutability_verified",
                    "independent_custody_verified",
                    "independent_role_ownership_verified",
                    "source_authority_verified",
                    "source_authenticated",
                    "model_eligible",
                    "execution_authorized",
                    "promotion_authorized",
                    "release_authorized",
                ):
                    assert result[field] is False

                assert len(set(
                    result[
                        "declared_role_key_fingerprints"
                    ].values()
                )) == 5

                assert set(
                    result["timestamp_assessments"]
                ) == {
                    "economic",
                    "attestation",
                    "revocation",
                }

                for component in (
                    "v2",
                    "acquisition",
                    "revocation",
                    "custody",
                ):
                    assessment = result[
                        component + "_assessment"
                    ]

                    assessment_digest(assessment)

                    assert result[
                        component + "_assessment_sha256"
                    ] == assessment["assessment_sha256"]

                for role, assessment in result[
                    "timestamp_assessments"
                ].items():
                    assessment_digest(assessment)

                    assert result[
                        "timestamp_assessment_sha256"
                    ][role] == assessment["assessment_sha256"]

                assert result[
                    "custody_assessment"
                ]["signed_subject_sha256"] == result[
                    "timestamp_assessments"
                ]["economic"]["subject_sha256"]

                assessment_digest(result)

                if case == "b45c24_external_valid":

                    assert result["acquisition_assessment"][
                        "external_origin_claimed"
                    ] is True

                    assert result["acquisition_assessment"][
                        "source_authenticated"
                    ] is False

                    assert result["release_authorized"] is False

                if case == "deterministic_digest":
                    assert result == assess()

            assert journal.verify_integrity() == (
                integrity_before
            )

            assert journal.list_reports() == reports_before
            assert journal.list_events() == events_before

            assert not journal.connection.in_transaction

        finally:
            journal.connection.close()


def _check_v3_local_archive(case, tmp_path, assess, record, document, assessment_digest):
    from unittest.mock import patch
    from Database.historical_content_archive import HistoricalContentArchive

    if case == "n2_archive_absent":
        with pytest.raises(ValueError, match="^HISTORICAL_V3_LOCAL_ARCHIVE_REQUIRED$"):
            assess(require_local_content_archive=True)
        return

    gates = (
        "independent_archive_retrieval_verified", "independent_archive_immutability_verified",
        "independent_custody_verified", "source_authenticated", "model_eligible",
        "execution_authorized", "promotion_authorized", "release_authorized",
    )
    archive_fields = {
        "local_content_archive_assessment", "local_content_archive_assessment_sha256",
        "local_original_content_reconciled",
    }
    if case == "n2_archive_preliminary":
        baseline = assess()
        assert baseline == assess(require_local_content_archive=False, local_content_archive=None)
        assert baseline["status"] == "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
        assert archive_fields.isdisjoint(baseline)
        assert all(baseline[field] is False for field in gates)
        assessment_digest(baseline)
        return

    directory = tmp_path / "synthetic-content"
    archive = HistoricalContentArchive.initialize(directory)
    options = {"local_content_archive": archive}
    if case != "n2_archive_optional_valid":
        options["require_local_content_archive"] = True
    if case == "n2_archive_document_missing":
        with pytest.raises(ValueError, match="^CONTENT_ARCHIVE_OBJECT_MISSING$"):
            assess(**options)
        return

    receipt = archive.store(document, expected_content_sha256=record.original_content_sha256)
    different = document + b" altered"
    if case == "n2_archive_document_tampered":
        (directory / (receipt.content_sha256 + ".bin")).write_bytes(different)
        with pytest.raises(ValueError, match="^CONTENT_ARCHIVE_INTEGRITY_FAILURE$"):
            assess(**options)
        return
    if case == "n2_archive_input_mismatch":
        with pytest.raises(ValueError, match="^HISTORICAL_V3_LOCAL_CONTENT_DIGEST_MISMATCH$"):
            assess(original_content=different, **options)
        return
    if case == "n2_archive_retrieval_mismatch":
        # Exercise the verifier's own byte comparison after an inconsistent retrieval.
        with patch.object(archive, "retrieve", return_value=different) as retrieve:
            with pytest.raises(ValueError, match="^HISTORICAL_V3_LOCAL_ARCHIVED_CONTENT_MISMATCH$"):
                assess(**options)
            retrieve.assert_called_once_with(receipt.content_sha256)
        return

    assert case in {"n2_archive_required_valid", "n2_archive_optional_valid"}
    result = assess(**options)
    component = result["local_content_archive_assessment"]
    assert component["status"] == "PRELIMINARY_LOCAL_CONTENT_RECONCILED"
    assert component["evidence_id"] == record.evidence_id
    assert component["record_sha256"] == record.record_sha256
    assert component["original_content_sha256"] == receipt.content_sha256
    assert component["content_size"] == len(document)
    for field in ("local_content_retrieved", "local_content_digest_matched", "local_original_bytes_matched"):
        assert component[field] is True
    assert result["local_original_content_reconciled"] is True
    assert all(report[field] is False for report in (component, result) for field in gates)
    assessment_digest(component)
    assert result["local_content_archive_assessment_sha256"] == component["assessment_sha256"]
    assessment_digest(result)
    baseline = assess()
    assert baseline["assessment_sha256"] != result["assessment_sha256"]
    excluded = archive_fields | {"assessment_sha256"}
    assert {k: v for k, v in result.items() if k not in excluded} == {
        k: v for k, v in baseline.items() if k != "assessment_sha256"
    }


def _check_v3_content_acquisition(name, tmp_path, assess, record, document, assessed_at, assessment_digest):
    import hashlib
    from types import SimpleNamespace
    from unittest.mock import patch
    from Core import historical_evidence_acquisition as intake
    from Database.historical_content_archive import HistoricalContentArchive

    archive = HistoricalContentArchive.initialize(tmp_path / "synthetic-intake")
    archive.store(document, expected_content_sha256=record.original_content_sha256)
    options = {"local_content_archive": archive}
    binding_fields = {
        "declared_content_acquisition_reconciled", "content_acquisition_assessment",
        "content_acquisition_assessment_sha256", "trusted_acquisition_time_verified",
    }
    if name == "preliminary":
        for previous in ({}, options):
            baseline = assess(**previous)
            assert baseline == assess(**previous, require_content_acquisition=False, content_acquisition=None)
            assert baseline["status"] == "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
            assert binding_fields.isdisjoint(baseline)
            assessment_digest(baseline)
        return

    delta = timedelta(microseconds=1)
    different = document + b" altered"
    pin = record.original_content_sha256
    if name == "optional_without_pin":
        pin = None
    else:
        options["require_content_acquisition"] = True
    acquired = intake.acquire_historical_content(
        acquisition_id="synthetic-intake-n5", declared_source_id=record.source,
        source_reference=record.source_reference, original_content=document,
        acquired_at_utc=ACQUIRED, assessed_at_utc=assessed_at, expected_content_sha256=pin,
    )
    edits = {
        "invalid_id": {"acquisition_id": ""},
        "invalid_content_type": {"original_content": bytearray(document)},
        "invalid_time_type": {"acquired_at_utc": ACQUIRED.replace(tzinfo=None)},
        "forged_digest": {"original_content_sha256": "0" * 64},
        "integer_digest_flag": {"expected_digest_matched": 1},
        "wrong_pin": {"expected_content_sha256": "0" * 64},
        "other_source": {"declared_source_id": "OTHER_SOURCE"},
        "other_reference": {"source_reference": "different-reference"},
        "other_acquisition_time": {"acquired_at_utc": ACQUIRED - delta},
        "before_acquisition": {"assessed_at_utc": ACQUIRED - delta},
        "after_assessment": {"assessed_at_utc": assessed_at + delta},
        "earliest_assessment": {"assessed_at_utc": ACQUIRED},
    }
    acquired = replace(acquired, **edits.get(name, {}))
    if name == "other_document":
        other_hash = hashlib.sha256(different).hexdigest()
        acquired = replace(acquired, original_content=different, original_content_sha256=other_hash,
                           expected_content_sha256=other_hash)
    options["content_acquisition"] = acquired
    if name == "required_missing":
        del options["content_acquisition"]
    elif name == "without_archive":
        del options["local_content_archive"]
    elif name == "wrong_type":
        options["content_acquisition"] = {}
    elif name == "policy_integer":
        options["require_content_acquisition"] = 1
    elif name == "signed_after_acquisition":
        options["signed_at_utc"] = ACQUIRED + delta

    reason = _N5_ACQUISITION_CASES[name]
    if name == "equal_digest_other_bytes":
        # Fault injection confined to intake: reach the byte comparison after
        # digest equality without weakening archive retrieval or V3 comparisons.
        def colliding_sha256(data):
            assert data == different
            return hashlib.sha256(document)

        options["content_acquisition"] = replace(acquired, original_content=different)
        with patch.object(intake, "hashlib", SimpleNamespace(sha256=colliding_sha256)):
            with pytest.raises(ValueError, match=f"^{reason}$"):
                assess(**options)
        return
    if reason is not None:
        with pytest.raises(ValueError, match=f"^{reason}$"):
            assess(**options)
        return

    result = assess(**options)
    component = result["content_acquisition_assessment"]
    assert component["status"] == "PRELIMINARY_DECLARED_CONTENT_ACQUISITION_BOUND"
    assert component["evidence_id"] == record.evidence_id
    assert component["record_sha256"] == record.record_sha256
    assert component["acquisition_id"] == acquired.acquisition_id
    assert component["declared_source_id"] == record.source
    assert component["source_reference"] == record.source_reference
    assert component["original_content_sha256"] == hashlib.sha256(document).hexdigest()
    assert component["content_size"] == len(document)
    assert component["expected_content_sha256"] == pin
    assert component["expected_digest_matched"] is (pin is not None)
    assert component["acquired_at_utc"] == ACQUIRED.isoformat()
    assert component["acquisition_assessed_at_utc"] == acquired.assessed_at_utc.isoformat()
    assert component["assessed_at_utc"] == assessed_at.isoformat()
    for field in ("declared_acquisition_revalidated", "declared_source_matched", "declared_reference_matched",
                  "original_content_matched", "declared_acquisition_time_matched", "declared_chronology_valid"):
        assert component[field] is True
    assert result["declared_content_acquisition_reconciled"] is True
    archive_report = result["local_content_archive_assessment"]
    assessment_digest(archive_report)
    assert component["local_archive_assessment_sha256"] == archive_report["assessment_sha256"]
    assessment_digest(component)
    assert result["content_acquisition_assessment_sha256"] == component["assessment_sha256"]
    assessment_digest(result)

    for report in (result, component, archive_report):
        for field in ("model_eligible", "execution_authorized", "promotion_authorized",
                      "release_authorized", "source_authenticated", "independent_custody_verified"):
            assert report[field] is False
        for field, value in report.items():
            if field.startswith(("independent_", "trusted_")) or field in (
                "source_authority_verified", "revocation_rollback_protection_verified"
            ):
                assert value is False, field
    for report in (result, component):
        assert report["trusted_acquisition_time_verified"] is False
        assert report["independent_acquisition_verified"] is False
    baseline = assess(local_content_archive=archive)
    excluded = binding_fields | {"assessment_sha256"}
    assert {k: v for k, v in result.items() if k not in excluded} == {
        k: v for k, v in baseline.items() if k != "assessment_sha256"
    }
    assert result["assessment_sha256"] != baseline["assessment_sha256"]
