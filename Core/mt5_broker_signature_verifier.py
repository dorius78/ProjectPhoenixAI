"""PROJECT PHOENIX AI - Broker Signature Verifier V10.4.8.

Offline Ed25519 signature verification only.
A valid signature does not establish broker authority.
No trading or release authorization.
"""

from dataclasses import dataclass, field
from enum import Enum

from cryptography.exceptions import (
    InvalidSignature,
    UnsupportedAlgorithm,
)

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PublicKey,
)

from Core.mt5_broker_provenance_contract import (
    BrokerProvenanceEvidence,
)

from Core.mt5_broker_signed_payload import (
    SignedPayloadError,
    canonical_broker_payload,
)


class SignatureStatus(str, Enum):
    BLOCKED = "BLOCKED"
    SIGNATURE_INVALID = "SIGNATURE_INVALID"
    SIGNATURE_VALID_UNTRUSTED = "SIGNATURE_VALID_UNTRUSTED"


@dataclass(frozen=True, slots=True)
class SignatureAssessment:
    status: SignatureStatus
    reason: str

    broker_verified: bool = field(
        default=False,
        init=False,
    )

    release_authorized: bool = field(
        default=False,
        init=False,
    )


def verify_broker_signature(
    evidence: BrokerProvenanceEvidence,
    *,
    key_id: str,
    challenge_nonce: str,
    public_key_bytes: bytes,
    signature: bytes,
) -> SignatureAssessment:
    """Verify cryptographic integrity without establishing trust."""

    if (
        type(public_key_bytes) is not bytes
        or len(public_key_bytes) != 32
    ):
        return SignatureAssessment(
            SignatureStatus.BLOCKED,
            "PUBLIC_KEY_INVALID",
        )

    if (
        type(signature) is not bytes
        or len(signature) != 64
    ):
        return SignatureAssessment(
            SignatureStatus.BLOCKED,
            "SIGNATURE_FORMAT_INVALID",
        )

    try:
        payload = canonical_broker_payload(
            evidence,
            key_id=key_id,
            challenge_nonce=challenge_nonce,
        )

    except SignedPayloadError:
        return SignatureAssessment(
            SignatureStatus.BLOCKED,
            "CANONICAL_PAYLOAD_INVALID",
        )

    try:
        public_key = Ed25519PublicKey.from_public_bytes(
            public_key_bytes
        )

        public_key.verify(signature, payload)

    except InvalidSignature:
        return SignatureAssessment(
            SignatureStatus.SIGNATURE_INVALID,
            "SIGNATURE_VERIFICATION_FAILED",
        )

    except (ValueError, TypeError, UnsupportedAlgorithm):
        return SignatureAssessment(
            SignatureStatus.BLOCKED,
            "CRYPTOGRAPHIC_VERIFICATION_ERROR",
        )

    return SignatureAssessment(
        SignatureStatus.SIGNATURE_VALID_UNTRUSTED,
        "SIGNATURE_VALID_BROKER_AUTHORITY_NOT_ESTABLISHED",
    )
