"""Offline safety tests for broker authentication requirements V10.4.7."""

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from Core.mt5_broker_provenance_contract import BrokerProvenanceEvidence
from Core.mt5_broker_authentication_requirements import (
    AuthenticationRequirements,
    AuthenticationStatus,
    assess_authentication_requirements,
)


def evidence():
    return BrokerProvenanceEvidence(
        source_id="SYNTHETIC_SOURCE",
        account_scope_id="synthetic-account",
        server_id="synthetic-server",
        session_id="synthetic-session",
        evidence_digest="synthetic-digest",
        acquired_at=datetime(2026, 11, 23, tzinfo=timezone.utc),
        unique_reference="synthetic-reference",
    )


def declared_requirements():
    return AuthenticationRequirements(
        authoritative_source_defined=True,
        trusted_identity_verification_defined=True,
        authenticated_integrity_defined=True,
        session_binding_defined=True,
        freshness_policy_defined=True,
        anti_replay_policy_defined=True,
    )


def test_missing_evidence_blocks():
    result = assess_authentication_requirements(None, declared_requirements())
    assert result.status is AuthenticationStatus.BLOCKED
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_missing_requirements_blocks():
    result = assess_authentication_requirements(evidence(), None)
    assert result.status is AuthenticationStatus.BLOCKED
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_default_requirements_are_incomplete():
    result = assess_authentication_requirements(evidence(), AuthenticationRequirements())
    assert result.status is AuthenticationStatus.REQUIREMENTS_INCOMPLETE
    assert len(result.issues) == 6
    assert result.broker_verified is False
    assert result.release_authorized is False


@pytest.mark.parametrize("field_name", tuple(AuthenticationRequirements.__dataclass_fields__))
def test_each_missing_requirement_is_reported(field_name):
    requirements = replace(declared_requirements(), **{field_name: False})
    result = assess_authentication_requirements(evidence(), requirements)
    assert result.status is AuthenticationStatus.REQUIREMENTS_INCOMPLETE
    assert f"{field_name.upper()}_NOT_DEFINED" in result.issues
    assert result.broker_verified is False
    assert result.release_authorized is False


@pytest.mark.parametrize("invalid_value", (None, 1, "true", [], {}))
def test_invalid_requirement_values_are_not_accepted(invalid_value):
    requirements = replace(
        declared_requirements(),
        anti_replay_policy_defined=invalid_value,
    )
    result = assess_authentication_requirements(evidence(), requirements)
    assert result.status is AuthenticationStatus.REQUIREMENTS_INCOMPLETE
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_all_declared_requirements_never_authorize_trading():
    result = assess_authentication_requirements(evidence(), declared_requirements())
    assert result.status is AuthenticationStatus.REQUIREMENTS_DECLARED
    assert result.issues == ()
    assert result.broker_verified is False
    assert result.release_authorized is False


def test_invalid_provenance_remains_blocked():
    result = assess_authentication_requirements(
        replace(evidence(), session_id=""),
        declared_requirements(),
    )
    assert result.status is AuthenticationStatus.BLOCKED
    assert result.broker_verified is False
    assert result.release_authorized is False