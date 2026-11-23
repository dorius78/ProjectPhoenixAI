
"""PROJECT PHOENIX AI - V10.4.6 offline provenance tests."""

from datetime import datetime, timedelta, timezone

import pytest

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
    ProvenanceStatus,
    assess_broker_provenance,
)


def valid_evidence(**overrides):
    data = {
        "source_id": "DECLARED_SOURCE",
        "account_scope_id": "synthetic-account",
        "server_id": "synthetic-server",
        "session_id": "synthetic-session",
        "evidence_digest": "declared-local-digest",
        "acquired_at": datetime(2026, 11, 23, tzinfo=timezone.utc),
        "unique_reference": "synthetic-reference-001",
    }
    data.update(overrides)
    return BrokerProvenanceEvidence(**data)


def test_missing_evidence_is_blocked():
    result = assess_broker_provenance(None)
    assert result.status is ProvenanceStatus.BLOCKED
    assert result.issues == ("EVIDENCE_MISSING_OR_INVALID",)


def test_declared_fields_do_not_authenticate_broker():
    result = assess_broker_provenance(valid_evidence())
    assert result.status is ProvenanceStatus.REQUIREMENTS_DECLARED
    assert result.issues == ()
    assert result.broker_verified is False
    assert result.release_authorized is False


@pytest.mark.parametrize(
    "field_name",
    (
        "source_id",
        "account_scope_id",
        "server_id",
        "session_id",
        "evidence_digest",
        "unique_reference",
    ),
)
@pytest.mark.parametrize("invalid_value", (None, "", "   ", 123))
def test_missing_or_invalid_fields_are_blocked(field_name, invalid_value):
    result = assess_broker_provenance(
        valid_evidence(**{field_name: invalid_value})
    )
    assert result.status is ProvenanceStatus.BLOCKED
    assert f"{field_name.upper()}_MISSING_OR_INVALID" in result.issues
    assert result.broker_verified is False
    assert result.release_authorized is False


@pytest.mark.parametrize(
    "invalid_timestamp",
    (
        None,
        "2026-11-23T00:00:00Z",
        datetime(2026, 11, 23),
        datetime(2026, 11, 23, tzinfo=timezone(timedelta(hours=1))),
    ),
)
def test_invalid_or_non_utc_timestamps_are_blocked(invalid_timestamp):
    result = assess_broker_provenance(
        valid_evidence(acquired_at=invalid_timestamp)
    )
    assert result.status is ProvenanceStatus.BLOCKED
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_multiple_invalid_fields_are_reported():
    result = assess_broker_provenance(
        valid_evidence(source_id=None, server_id="", unique_reference=None)
    )
    assert len(result.issues) == 3
    assert result.status is ProvenanceStatus.BLOCKED


def test_untrusted_object_is_blocked():
    result = assess_broker_provenance(object())
    assert result.status is ProvenanceStatus.BLOCKED
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_no_result_can_grant_operational_authority():
    for evidence in (
        None,
        valid_evidence(),
        valid_evidence(source_id=None),
        valid_evidence(acquired_at=None),
    ):
        result = assess_broker_provenance(evidence)
        assert result.broker_verified is False
        assert result.release_authorized is False
