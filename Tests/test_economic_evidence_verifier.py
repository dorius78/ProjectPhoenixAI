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
