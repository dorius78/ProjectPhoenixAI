
from Core.mt5_opening_evidence_contract import (
    OpeningEvidenceOrigin,
    assess_opening_evidence,
)


def test_synthetic_evidence_never_authorizes_release():
    result = assess_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE
    )
    assert result.status == "SYNTHETIC_ONLY"
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_unverified_external_evidence_is_blocked():
    result = assess_opening_evidence(
        OpeningEvidenceOrigin.UNVERIFIED_EXTERNAL
    )
    assert result.status == "BLOCKED"
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_invalid_evidence_origin_is_blocked():
    result = assess_opening_evidence("BROKER_VERIFIED")
    assert result.status == "BLOCKED"
    assert result.reason == "INVALID_EVIDENCE_ORIGIN"
    assert result.broker_verified is False
    assert result.release_authorized is False

from Core.mt5_opening_evidence_contract import (
    assess_combined_opening_evidence,
)


def test_combined_rejects_external_evidence():
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.UNVERIFIED_EXTERNAL,
        None,
        None,
        None,
    )

    assert result.status == "BLOCKED"
    assert result.reason == "EXTERNAL_EVIDENCE_NOT_AUTHENTICATED"
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_combined_rejects_missing_session():
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE,
        None,
        None,
        None,
    )

    assert result.status == "BLOCKED"
    assert result.reason == "SESSION_BINDING_NOT_MATCHED"
    assert result.broker_verified is False
    assert result.release_authorized is False

from Core.mt5_account_scope_binding import SessionBindingCheck


def test_combined_rejects_missing_attestation():
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE,
        SessionBindingCheck(issues=()),
        None,
        None,
    )

    assert result.status == "BLOCKED"
    assert result.reason == "SESSION_ATTESTATION_NOT_MATCHED"
    assert result.broker_verified is False
    assert result.release_authorized is False

from Core.mt5_session_attestation import AttestationStatus


def test_combined_rejects_missing_history():
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE,
        SessionBindingCheck(issues=()),
        AttestationStatus.SYNTHETIC_MATCH,
        None,
    )

    assert result.status == "BLOCKED"
    assert result.reason == "OPENING_HISTORY_NOT_MATCHED"
    assert result.broker_verified is False
    assert result.release_authorized is False

from Core.mt5_opening_reconciliation import OpeningHistoryResult


def test_combined_synthetic_match_never_authorizes_release():
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE,
        SessionBindingCheck(issues=()),
        AttestationStatus.SYNTHETIC_MATCH,
        OpeningHistoryResult(
            status="SYNTHETIC_MATCH",
            reason="BROKER_AUTHENTICITY_NOT_VERIFIED",
        ),
    )

    assert result.status == "SYNTHETIC_ONLY"
    assert result.reason == (
        "ALL_SYNTHETIC_CHECKS_PASSED_BROKER_NOT_VERIFIED"
    )
    assert result.broker_verified is False
    assert result.release_authorized is False

import pytest


@pytest.mark.parametrize(
    "attestation_status",
    [
        AttestationStatus.MISSING,
        AttestationStatus.EXPIRED,
        AttestationStatus.REVOKED,
        AttestationStatus.REPLACED,
        AttestationStatus.CONFLICT,
        AttestationStatus.DUPLICATE,
        AttestationStatus.FUTURE_ACQUISITION,
        AttestationStatus.NOT_YET_VALID,
        AttestationStatus.INCONSISTENT,
    ],
)
def test_combined_rejects_invalid_attestations(attestation_status):
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE,
        SessionBindingCheck(issues=()),
        attestation_status,
        OpeningHistoryResult(
            status="SYNTHETIC_MATCH",
            reason="BROKER_AUTHENTICITY_NOT_VERIFIED",
        ),
    )

    assert result.status == "BLOCKED"
    assert result.reason == "SESSION_ATTESTATION_NOT_MATCHED"
    assert result.broker_verified is False
    assert result.release_authorized is False

@pytest.mark.parametrize(
    "history_status",
    [
        "BLOCKED",
        "AMBIGUOUS",
        "INCOMPLETE",
        "NOT_VERIFIED",
        "",
    ],
)
def test_combined_rejects_invalid_history_status(history_status):
    result = assess_combined_opening_evidence(
        OpeningEvidenceOrigin.SYNTHETIC_FIXTURE,
        SessionBindingCheck(issues=()),
        AttestationStatus.SYNTHETIC_MATCH,
        OpeningHistoryResult(
            status=history_status,
            reason="TEST_INVALID_HISTORY",
        ),
    )

    assert result.status == "BLOCKED"
    assert result.reason == "OPENING_HISTORY_NOT_MATCHED"
    assert result.broker_verified is False
    assert result.release_authorized is False
