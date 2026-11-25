"""PROJECT PHOENIX AI - Broker Signed Payload V10.4.8.

Offline canonical payload preparation.
No broker authentication or trading authorization.
"""

import hashlib
import json
import re

from datetime import datetime, timezone

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)


SCHEMA_VERSION = "PHOENIX_BROKER_EVIDENCE_V1"

_TOKEN = re.compile(r"[A-Za-z0-9_.:@-]{1,256}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


class SignedPayloadError(ValueError):
    """Invalid broker evidence payload."""


def _require_token(value, name):
    if type(value) is not str or not _TOKEN.fullmatch(value):
        raise SignedPayloadError(f"{name}_INVALID")

    return value


def canonical_broker_payload(
    evidence: BrokerProvenanceEvidence,
    *,
    key_id: str,
    challenge_nonce: str,
) -> bytes:
    """Prepare deterministic bytes for future signature verification."""

    if type(evidence) is not BrokerProvenanceEvidence:
        raise SignedPayloadError("EVIDENCE_INVALID")

    fields = {}

    for name in (
        "source_id",
        "account_scope_id",
        "server_id",
        "session_id",
        "unique_reference",
    ):
        fields[name] = _require_token(
            getattr(evidence, name),
            name.upper(),
        )

    digest = evidence.evidence_digest

    if type(digest) is not str or not _DIGEST.fullmatch(digest):
        raise SignedPayloadError("EVIDENCE_DIGEST_INVALID")

    timestamp = evidence.acquired_at

    if (
        type(timestamp) is not datetime
        or timestamp.tzinfo is not timezone.utc
    ):
        raise SignedPayloadError("ACQUIRED_AT_INVALID_OR_NOT_UTC")

    nonce = _require_token(challenge_nonce, "CHALLENGE_NONCE")

    if not _DIGEST.fullmatch(nonce):
        raise SignedPayloadError("CHALLENGE_NONCE_INVALID")

    payload = {
        "schema_version": SCHEMA_VERSION,
        "purpose": "BROKER_EVIDENCE",
        **fields,
        "key_id": _require_token(key_id, "KEY_ID"),
        "challenge_nonce": nonce,
        "evidence_digest": digest,
        "acquired_at": timestamp.isoformat(
            timespec="microseconds"
        ),
    }

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def canonical_payload_digest(
    evidence: BrokerProvenanceEvidence,
    *,
    key_id: str,
    challenge_nonce: str,
) -> str:
    """Return a content digest, not proof of authenticity."""

    payload = canonical_broker_payload(
        evidence,
        key_id=key_id,
        challenge_nonce=challenge_nonce,
    )

    return hashlib.sha256(payload).hexdigest()
