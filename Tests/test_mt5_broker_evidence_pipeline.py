"""Offline integration tests for persistent broker evidence."""

import hashlib

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_signed_payload import (
    canonical_broker_payload,
    canonical_payload_digest,
)

from Core.mt5_broker_trust_registry import (
    BrokerKeyRecord,
    BrokerTrustRegistry,
)

from Core.mt5_broker_evidence_pipeline import (
    EvidencePipelineAssessment,
    EvidencePipelineStatus,
    issue_persistent_broker_challenge,
    assess_and_consume_broker_evidence,
)

from Database.mt5_broker_challenge_store import (
    ChallengeStoreError,
    MT5BrokerChallengeStore,
)


NOW = datetime(
    2026, 11, 24,
    tzinfo=timezone.utc,
)

ARCHIVE_ID = "synthetic-pipeline"
KEY_ID = "synthetic-key"
CONTENT = b"PHOENIX_OFFLINE_EVIDENCE"

IDENTITY = {
    "source_id": "synthetic-source",
    "account_scope_id": "synthetic-account",
    "server_id": "synthetic-server",
    "session_id": "synthetic-session",
}


@pytest.fixture
def context(tmp_path):
    path = tmp_path / "pipeline.mt5-challenges.sqlite"

    store = MT5BrokerChallengeStore.provision(
        path,
        archive_id=ARCHIVE_ID,
    )

    private_key = Ed25519PrivateKey.generate()

    record = BrokerKeyRecord(
        source_id=IDENTITY["source_id"],
        key_id=KEY_ID,
        server_id=IDENTITY["server_id"],
        public_key_bytes=(
            private_key.public_key().public_bytes_raw()
        ),
        valid_from=NOW - timedelta(days=1),
        valid_until=NOW + timedelta(days=1),
    )

    challenge = issue_persistent_broker_challenge(
        store=store,
        **IDENTITY,
        now=NOW,
    )

    evidence = BrokerProvenanceEvidence(
        **IDENTITY,
        evidence_digest=hashlib.sha256(
            CONTENT
        ).hexdigest(),
        acquired_at=NOW,
        unique_reference="synthetic-reference",
    )

    return {
        "path": path,
        "store": store,
        "private_key": private_key,
        "record": record,
        "challenge": challenge,
        "evidence": evidence,
    }


def sign(context, evidence=None, challenge=None):
    if evidence is None:
        evidence = context["evidence"]

    if challenge is None:
        challenge = context["challenge"]

    return context["private_key"].sign(
        canonical_broker_payload(
            evidence,
            key_id=KEY_ID,
            challenge_nonce=challenge.nonce,
        )
    )


def assess(context, **overrides):
    arguments = {
        "evidence": context["evidence"],
        "store": context["store"],
        "registry": BrokerTrustRegistry(
            [context["record"]]
        ),
        "key_id": KEY_ID,
        "response_nonce": context["challenge"].nonce,
        "signature": sign(context),
        "evidence_content": CONTENT,
        "now": NOW,
    }

    arguments.update(overrides)

    result = assess_and_consume_broker_evidence(
        **arguments
    )

    assert result.broker_verified is False
    assert result.release_authorized is False

    return result


def assert_pending(context):
    assert context["store"].get_pending(
        context["challenge"].nonce,
        now=NOW,
    ) == context["challenge"]


def test_challenge_durable_before_return(context):
    assert_pending(context)


def test_valid_response_consumed_once(context):
    result = assess(context)

    assert result.status is (
        EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED
    )

    assert result.key_fingerprint == (
        context["record"].fingerprint
    )

    assert result.payload_digest == (
        canonical_payload_digest(
            context["evidence"],
            key_id=KEY_ID,
            challenge_nonce=context["challenge"].nonce,
        )
    )

    with pytest.raises(ChallengeStoreError):
        assert_pending(context)


def test_replay_blocks(context):
    assess(context)

    result = assess(context)

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert result.reason == (
        "PENDING_CHALLENGE_UNAVAILABLE"
    )


def test_replay_after_restart_blocks(context):
    assess(context)

    reopened = MT5BrokerChallengeStore(
        context["path"],
        archive_id=ARCHIVE_ID,
    )

    result = assess(
        context,
        store=reopened,
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )


def test_pending_response_after_restart(context):
    reopened = MT5BrokerChallengeStore(
        context["path"],
        archive_id=ARCHIVE_ID,
    )

    result = assess(
        context,
        store=reopened,
    )

    assert result.status is (
        EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED
    )


def test_wrong_signature_does_not_consume(context):
    result = assess(
        context,
        signature=b"x" * 64,
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert_pending(context)


def test_wrong_content_does_not_consume(context):
    result = assess(
        context,
        evidence_content=b"changed",
    )

    assert result.reason == (
        "EVIDENCE_CONTENT_MISMATCH"
    )

    assert_pending(context)


def test_invalid_then_valid_response(context):
    first = assess(
        context,
        signature=b"x" * 64,
    )

    second = assess(context)

    assert first.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert second.status is (
        EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED
    )


@pytest.mark.parametrize("field", tuple(IDENTITY))
def test_signed_wrong_identity_does_not_consume(
    context, field
):
    changed = replace(
        context["evidence"],
        **{field: "wrong-identity"},
    )

    result = assess(
        context,
        evidence=changed,
        signature=sign(context, evidence=changed),
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert_pending(context)


def test_unknown_nonce_blocks(context):
    result = assess(
        context,
        response_nonce="d" * 64,
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert_pending(context)


def test_expired_challenge_blocks(context):
    result = assess(
        context,
        now=context["challenge"].expires_at,
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )


def test_unknown_key_does_not_consume(context):
    result = assess(
        context,
        registry=BrokerTrustRegistry(),
    )

    assert result.reason == "KEY_NOT_REGISTERED"

    assert_pending(context)


def test_revoked_key_does_not_consume(context):
    record = replace(
        context["record"],
        revoked=True,
    )

    result = assess(
        context,
        registry=BrokerTrustRegistry([record]),
    )

    assert result.reason == "KEY_REVOKED"

    assert_pending(context)


def test_same_reference_new_challenge_blocks(context):
    assess(context)

    second = issue_persistent_broker_challenge(
        store=context["store"],
        **IDENTITY,
        now=NOW,
    )

    result = assess(
        context,
        response_nonce=second.nonce,
        signature=sign(
            context,
            challenge=second,
        ),
    )

    assert result.reason == (
        "DURABLE_CONSUMPTION_NOT_CONFIRMED"
    )

    assert context["store"].get_pending(
        second.nonce,
        now=NOW,
    ) == second


def test_distinct_reference_new_challenge(context):
    assess(context)

    second = issue_persistent_broker_challenge(
        store=context["store"],
        **IDENTITY,
        now=NOW,
    )

    evidence = replace(
        context["evidence"],
        unique_reference="another-reference",
    )

    result = assess(
        context,
        evidence=evidence,
        response_nonce=second.nonce,
        signature=sign(
            context,
            evidence=evidence,
            challenge=second,
        ),
    )

    assert result.status is (
        EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED
    )


def test_missing_archive_blocks(context):
    context["path"].unlink()

    result = assess(context)

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert not context["path"].exists()


def test_wrong_archive_identity_blocks(context):
    wrong = MT5BrokerChallengeStore(
        context["path"],
        archive_id="wrong-archive",
    )

    result = assess(
        context,
        store=wrong,
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert_pending(context)


def test_failed_registration_returns_no_challenge(
    context,
):
    context["path"].unlink()

    with pytest.raises(ChallengeStoreError):
        issue_persistent_broker_challenge(
            store=context["store"],
            **IDENTITY,
            now=NOW,
        )


def test_failed_consumption_blocks(
    context, monkeypatch
):
    def fail(*args, **kwargs):
        raise ChallengeStoreError(
            "SYNTHETIC_WRITE_FAILURE"
        )

    monkeypatch.setattr(
        MT5BrokerChallengeStore,
        "consume",
        fail,
    )

    result = assess(context)

    assert result.reason == (
        "DURABLE_CONSUMPTION_NOT_CONFIRMED"
    )

    assert_pending(context)


def test_lost_commit_response_blocks(
    context, monkeypatch
):
    original = MT5BrokerChallengeStore.consume

    def commit_then_fail(self, *args, **kwargs):
        original(self, *args, **kwargs)

        raise ChallengeStoreError(
            "SYNTHETIC_RESPONSE_LOSS"
        )

    monkeypatch.setattr(
        MT5BrokerChallengeStore,
        "consume",
        commit_then_fail,
    )

    first = assess(context)
    second = assess(context)

    assert first.reason == (
        "DURABLE_CONSUMPTION_NOT_CONFIRMED"
    )

    assert second.reason == (
        "PENDING_CHALLENGE_UNAVAILABLE"
    )


def test_concurrent_pipeline_only_one_success(context):
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=5)

        return assess(context).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(attempt)
            for _ in range(2)
        ]

        results = [
            future.result(timeout=20)
            for future in futures
        ]

    assert results.count(
        EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED
    ) == 1

    assert results.count(
        EvidencePipelineStatus.BLOCKED
    ) == 1


@pytest.mark.parametrize("field", (
    "store",
    "registry",
    "evidence",
    "now",
))
def test_invalid_inputs_block(context, field):
    result = assess(
        context,
        **{field: None},
    )

    assert result.status is (
        EvidencePipelineStatus.BLOCKED
    )

    assert_pending(context)


@pytest.mark.parametrize("field", (
    "broker_verified",
    "release_authorized",
))
def test_authorization_flags_not_constructor_inputs(
    field,
):
    with pytest.raises(TypeError):
        EvidencePipelineAssessment(
            EvidencePipelineStatus.OFFLINE_VERIFIED_AND_CONSUMED,
            "SYNTHETIC",
            **{field: True},
        )
