"""PROJECT PHOENIX AI - Broker Trust Registry V10.4.8.

Offline registry of declared public key candidates.
Registry membership does not establish broker authenticity.
No operational authorization.
"""

import hashlib
import re

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from types import MappingProxyType


_TOKEN = re.compile(r"[A-Za-z0-9_.:@-]{1,256}")


def _valid_token(value):
    return (
        type(value) is str
        and _TOKEN.fullmatch(value) is not None
    )


def _valid_utc(value):
    return (
        type(value) is datetime
        and value.tzinfo is timezone.utc
    )


class TrustRegistryError(ValueError):
    """Invalid registry configuration."""


class TrustStatus(str, Enum):
    BLOCKED = "BLOCKED"
    DECLARED_KEY_MATCH = "DECLARED_KEY_MATCH"


@dataclass(frozen=True, slots=True)
class BrokerKeyRecord:
    source_id: str
    key_id: str
    server_id: str
    public_key_bytes: bytes
    valid_from: datetime
    valid_until: datetime
    revoked: bool = False

    @property
    def fingerprint(self):
        return hashlib.sha256(
            self.public_key_bytes
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class TrustAssessment:
    status: TrustStatus
    reason: str
    record: BrokerKeyRecord | None = None

    broker_verified: bool = field(
        default=False,
        init=False,
    )

    release_authorized: bool = field(
        default=False,
        init=False,
    )


class BrokerTrustRegistry:
    """Immutable offline snapshot of declared key candidates."""

    __slots__ = ("_records",)

    def __init__(self, records=()):
        if type(records) not in (tuple, list):
            raise TrustRegistryError(
                "REGISTRY_RECORDS_INVALID"
            )

        index = {}

        for record in records:
            self._validate_record(record)

            identity = (
                record.source_id,
                record.key_id,
            )

            if identity in index:
                raise TrustRegistryError(
                    "DUPLICATE_KEY_IDENTITY"
                )

            index[identity] = record

        self._records = MappingProxyType(index)

    @staticmethod
    def _validate_record(record):
        if type(record) is not BrokerKeyRecord:
            raise TrustRegistryError(
                "KEY_RECORD_INVALID"
            )

        for name in (
            "source_id",
            "key_id",
            "server_id",
        ):
            if not _valid_token(
                getattr(record, name)
            ):
                raise TrustRegistryError(
                    f"{name.upper()}_INVALID"
                )

        if (
            type(record.public_key_bytes) is not bytes
            or len(record.public_key_bytes) != 32
        ):
            raise TrustRegistryError(
                "PUBLIC_KEY_INVALID"
            )

        if (
            not _valid_utc(record.valid_from)
            or not _valid_utc(record.valid_until)
            or record.valid_from >= record.valid_until
        ):
            raise TrustRegistryError(
                "KEY_VALIDITY_INTERVAL_INVALID"
            )

        if type(record.revoked) is not bool:
            raise TrustRegistryError(
                "REVOCATION_FLAG_INVALID"
            )

    def resolve(
        self,
        *,
        source_id,
        key_id,
        server_id,
        now,
    ) -> TrustAssessment:

        if not all(
            _valid_token(value)
            for value in (
                source_id,
                key_id,
                server_id,
            )
        ):
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "KEY_LOOKUP_IDENTITY_INVALID",
            )

        if not _valid_utc(now):
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "LOOKUP_TIME_INVALID",
            )

        record = self._records.get(
            (source_id, key_id)
        )

        if record is None:
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "KEY_NOT_REGISTERED",
            )

        if record.server_id != server_id:
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "SERVER_BINDING_MISMATCH",
            )

        if record.revoked:
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "KEY_REVOKED",
            )

        if now < record.valid_from:
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "KEY_NOT_YET_VALID",
            )

        if now >= record.valid_until:
            return TrustAssessment(
                TrustStatus.BLOCKED,
                "KEY_EXPIRED",
            )

        return TrustAssessment(
            TrustStatus.DECLARED_KEY_MATCH,
            "KEY_DECLARED_AUTHORITY_NOT_VERIFIED",
            record,
        )

# Historical economic evidence authority trust contract.

from dataclasses import dataclass as _authority_dataclass
from datetime import datetime as _authority_datetime
from datetime import timezone as _authority_timezone
from types import MappingProxyType as _AuthorityMapping
import hashlib as _authority_hashlib
import re as _authority_re


def _validate_authority_identity(value):
    if (
        type(value) is not str
        or not _authority_re.fullmatch(
            r"[A-Za-z0-9_.:@-]{1,256}", value
        )
    ):
        raise ValueError("AUTHORITY_IDENTITY_INVALID")


def _validate_authority_time(value):
    if (
        type(value) is not _authority_datetime
        or value.tzinfo is not _authority_timezone.utc
    ):
        raise ValueError("AUTHORITY_TIME_INVALID")


@_authority_dataclass(frozen=True, slots=True)
class HistoricalAuthorityRoot:
    """Declared trust anchor, not proof of independent acquisition."""

    authority_id: str
    key_id: str
    public_key_bytes: bytes
    expected_fingerprint: str
    valid_from_utc: _authority_datetime
    valid_until_utc: _authority_datetime
    acquisition_reference: str
    revoked: bool = False

    @property
    def fingerprint(self):
        return _authority_hashlib.sha256(
            self.public_key_bytes
        ).hexdigest()


class HistoricalAuthorityRegistry:
    """Offline registry of explicitly declared authority roots.

    Registration and fingerprint matching do not prove that
    a root was independently acquired or is authoritative.
    """

    __slots__ = ("_roots",)

    def __init__(self, roots=()):
        if type(roots) not in (tuple, list):
            raise ValueError("AUTHORITY_REGISTRY_INPUT_INVALID")

        entries = {}

        for root in roots:
            if type(root) is not HistoricalAuthorityRoot:
                raise ValueError("AUTHORITY_ROOT_INVALID")

            _validate_authority_identity(root.authority_id)
            _validate_authority_identity(root.key_id)
            _validate_authority_identity(
                root.acquisition_reference
            )

            if (
                type(root.public_key_bytes) is not bytes
                or len(root.public_key_bytes) != 32
            ):
                raise ValueError("AUTHORITY_PUBLIC_KEY_INVALID")

            if (
                type(root.expected_fingerprint) is not str
                or not _authority_re.fullmatch(
                    r"[0-9a-f]{64}",
                    root.expected_fingerprint,
                )
            ):
                raise ValueError("AUTHORITY_FINGERPRINT_INVALID")

            if root.fingerprint != root.expected_fingerprint:
                raise ValueError("AUTHORITY_FINGERPRINT_MISMATCH")

            _validate_authority_time(root.valid_from_utc)
            _validate_authority_time(root.valid_until_utc)

            if root.valid_from_utc >= root.valid_until_utc:
                raise ValueError("AUTHORITY_VALIDITY_INVALID")

            if type(root.revoked) is not bool:
                raise ValueError("AUTHORITY_REVOCATION_INVALID")

            identity = (root.authority_id, root.key_id)

            if identity in entries:
                raise ValueError("AUTHORITY_ROOT_DUPLICATE")

            entries[identity] = root

        self._roots = _AuthorityMapping(entries)

    def resolve(self, *, authority_id, key_id, assessed_at_utc):
        _validate_authority_identity(authority_id)
        _validate_authority_identity(key_id)
        _validate_authority_time(assessed_at_utc)

        root = self._roots.get((authority_id, key_id))

        reason = "AUTHORITY_ROOT_NOT_REGISTERED"

        if root is not None:
            if root.revoked:
                reason = "AUTHORITY_ROOT_REVOKED"

            elif assessed_at_utc < root.valid_from_utc:
                reason = "AUTHORITY_ROOT_NOT_YET_VALID"

            elif assessed_at_utc >= root.valid_until_utc:
                reason = "AUTHORITY_ROOT_EXPIRED"

            else:
                reason = "DECLARED_AUTHORITY_ROOT_MATCH"

        matched = reason == "DECLARED_AUTHORITY_ROOT_MATCH"

        return {
            "protocol": "PHX_HISTORICAL_AUTHORITY_ROOT_V1",
            "status": (
                "DECLARED_ROOT_MATCH" if matched else "BLOCKED"
            ),
            "reason": reason,
            "root": root if matched else None,
            "declared_root_matched": matched,
            "independent_acquisition_verified": False,
            "independent_authority_verified": False,
            "independent_revocation_status_verified": False,
            "source_authenticated": False,
            "model_eligible": False,
            "execution_authorized": False,
            "promotion_authorized": False,
            "release_authorized": False,
        }

@_authority_dataclass(frozen=True, slots=True)
class HistoricalAuthorityAttestation:
    """Signed declaration binding authority, source and economic scope."""

    authority_id: str
    authority_key_id: str
    attestation_id: str
    source_id: str
    broker_id: str
    server_id: str
    account_profile_id: str
    canonical_symbol: str
    broker_symbol: str
    evidence_type: str
    source_key_id: str
    source_key_fingerprint: str
    target_start_utc: _authority_datetime
    target_end_utc: _authority_datetime
    issued_at_utc: _authority_datetime
    expires_at_utc: _authority_datetime


def canonical_historical_authority_attestation(attestation):
    import json

    if type(attestation) is not HistoricalAuthorityAttestation:
        raise ValueError("AUTHORITY_ATTESTATION_INVALID")

    identity_fields = (
        "authority_id",
        "authority_key_id",
        "attestation_id",
        "source_id",
        "broker_id",
        "server_id",
        "account_profile_id",
        "canonical_symbol",
        "broker_symbol",
        "evidence_type",
        "source_key_id",
    )

    payload = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_ATTESTATION_V1",
        "purpose": "HISTORICAL_ECONOMIC_SOURCE_AUTHORITY",
    }

    for name in identity_fields:
        value = getattr(attestation, name)
        _validate_authority_identity(value)
        payload[name] = value

    fingerprint = attestation.source_key_fingerprint

    if (
        type(fingerprint) is not str
        or not _authority_re.fullmatch(
            r"[0-9a-f]{64}", fingerprint
        )
    ):
        raise ValueError("AUTHORITY_SOURCE_FINGERPRINT_INVALID")

    payload["source_key_fingerprint"] = fingerprint

    for name in (
        "target_start_utc",
        "target_end_utc",
        "issued_at_utc",
        "expires_at_utc",
    ):
        value = getattr(attestation, name)
        _validate_authority_time(value)
        payload[name] = value.isoformat(
            timespec="microseconds"
        )

    if (
        attestation.target_start_utc
        >= attestation.target_end_utc
    ):
        raise ValueError("AUTHORITY_TARGET_PERIOD_INVALID")

    if (
        attestation.issued_at_utc
        >= attestation.expires_at_utc
    ):
        raise ValueError("AUTHORITY_ATTESTATION_VALIDITY_INVALID")

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def assess_historical_authority_attestation(
    attestation, *, registry, signature, assessed_at_utc
):
    """Verify an attestation against a declared authority root.

    Cryptographic validity is not independent authority,
    trusted signing time or independent revocation evidence.
    """
    import hmac

    from cryptography.exceptions import (
        InvalidSignature,
        UnsupportedAlgorithm,
    )
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    if type(registry) is not HistoricalAuthorityRegistry:
        raise ValueError("AUTHORITY_REGISTRY_INVALID")

    _validate_authority_time(assessed_at_utc)

    if type(signature) is not bytes or len(signature) != 64:
        raise ValueError("AUTHORITY_SIGNATURE_FORMAT_INVALID")

    payload = canonical_historical_authority_attestation(
        attestation
    )

    if assessed_at_utc < attestation.issued_at_utc:
        raise ValueError("AUTHORITY_ATTESTATION_NOT_YET_VALID")

    if assessed_at_utc >= attestation.expires_at_utc:
        raise ValueError("AUTHORITY_ATTESTATION_EXPIRED")

    if attestation.target_end_utc > assessed_at_utc:
        raise ValueError("AUTHORITY_TARGET_PERIOD_IN_FUTURE")

    resolution = registry.resolve(
        authority_id=attestation.authority_id,
        key_id=attestation.authority_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(resolution["reason"])

    root = resolution["root"]

    if not (
        root.valid_from_utc
        <= attestation.issued_at_utc
        < root.valid_until_utc
    ):
        raise ValueError("AUTHORITY_ISSUANCE_OUTSIDE_ROOT_VALIDITY")

    if hmac.compare_digest(
        root.fingerprint,
        attestation.source_key_fingerprint,
    ):
        raise ValueError("AUTHORITY_SOURCE_KEY_NOT_SEPARATE")

    try:
        public_key = Ed25519PublicKey.from_public_bytes(
            root.public_key_bytes
        )
        public_key.verify(signature, payload)

    except InvalidSignature as error:
        raise ValueError(
            "AUTHORITY_SIGNATURE_VERIFICATION_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "AUTHORITY_CRYPTOGRAPHIC_VERIFICATION_ERROR"
        ) from error

    return {
        "protocol": "PHX_HISTORICAL_AUTHORITY_ASSESSMENT_V1",
        "status": "DECLARED_AUTHORITY_SIGNATURE_VALID",
        "authority_id": attestation.authority_id,
        "authority_key_id": attestation.authority_key_id,
        "authority_key_fingerprint": root.fingerprint,
        "attestation_id": attestation.attestation_id,
        "source_id": attestation.source_id,
        "broker_id": attestation.broker_id,
        "server_id": attestation.server_id,
        "account_profile_id": attestation.account_profile_id,
        "canonical_symbol": attestation.canonical_symbol,
        "broker_symbol": attestation.broker_symbol,
        "evidence_type": attestation.evidence_type,
        "source_key_id": attestation.source_key_id,
        "source_key_fingerprint":
            attestation.source_key_fingerprint,
        "target_period": (
            attestation.target_start_utc.isoformat(),
            attestation.target_end_utc.isoformat(),
        ),
        "issued_at_utc":
            attestation.issued_at_utc.isoformat(),
        "expires_at_utc":
            attestation.expires_at_utc.isoformat(),
        "assessed_at_utc": assessed_at_utc.isoformat(),
        "attestation_sha256":
            _authority_hashlib.sha256(payload).hexdigest(),
        "signature_sha256":
            _authority_hashlib.sha256(signature).hexdigest(),
        "declared_root_matched": True,
        "declared_authority_signature_verified": True,
        "separate_authority_key_verified": True,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_revocation_status_verified": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }




# Historical authority acquisition provenance contract.

@_authority_dataclass(frozen=True, slots=True)
class HistoricalAuthorityAcquisition:
    """Declared acquisition metadata, not independent trust proof."""

    acquisition_id: str
    authority_id: str
    authority_key_id: str
    authority_key_fingerprint: str
    acquisition_reference: str
    origin: str
    provider_id: str
    channel_id: str
    document_sha256: str
    acquired_at_utc: _authority_datetime


def canonical_historical_authority_key_document(root):
    """Canonical key manifest; not an authenticated external document."""

    import json

    HistoricalAuthorityRegistry([root])

    payload = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_KEY_DOCUMENT_V1",
        "authority_id": root.authority_id,
        "authority_key_id": root.key_id,
        "public_key_hex": root.public_key_bytes.hex(),
        "authority_key_fingerprint": root.fingerprint,
        "valid_from_utc": root.valid_from_utc.isoformat(
            timespec="microseconds"
        ),
        "valid_until_utc": root.valid_until_utc.isoformat(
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


def canonical_historical_authority_acquisition(acquisition):
    """Validate and serialize declared acquisition metadata."""

    import json

    if type(acquisition) is not HistoricalAuthorityAcquisition:
        raise ValueError("AUTHORITY_ACQUISITION_INVALID")

    payload = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_ACQUISITION_V1",
        "purpose": "HISTORICAL_AUTHORITY_KEY_PROVENANCE",
    }

    for name in (
        "acquisition_id",
        "authority_id",
        "authority_key_id",
        "acquisition_reference",
        "provider_id",
        "channel_id",
    ):
        value = getattr(acquisition, name)
        _validate_authority_identity(value)
        payload[name] = value

    if (
        type(acquisition.origin) is not str
        or acquisition.origin not in (
            "SYNTHETIC",
            "LOCAL_DECLARATION",
            "EXTERNAL_DECLARATION",
        )
    ):
        raise ValueError("AUTHORITY_ACQUISITION_ORIGIN_INVALID")

    payload["origin"] = acquisition.origin

    for name in (
        "authority_key_fingerprint",
        "document_sha256",
    ):
        value = getattr(acquisition, name)

        if (
            type(value) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}", value
            )
        ):
            raise ValueError(
                "AUTHORITY_ACQUISITION_HASH_INVALID:" + name
            )

        payload[name] = value

    _validate_authority_time(acquisition.acquired_at_utc)

    payload["acquired_at_utc"] = (
        acquisition.acquired_at_utc.isoformat(
            timespec="microseconds"
        )
    )

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def assess_historical_authority_acquisition(
    acquisition,
    *,
    registry,
    original_content,
    assessed_at_utc,
):
    """Reconcile declared acquisition and canonical key manifest.

    External origin labels do not establish independent acquisition.
    This offline assessment cannot authenticate a provider or channel.
    """

    import hmac
    import json

    if type(registry) is not HistoricalAuthorityRegistry:
        raise ValueError("AUTHORITY_REGISTRY_INVALID")

    _validate_authority_time(assessed_at_utc)

    acquisition_payload = (
        canonical_historical_authority_acquisition(acquisition)
    )

    if acquisition.acquired_at_utc > assessed_at_utc:
        raise ValueError("AUTHORITY_ACQUISITION_IN_FUTURE")

    if (
        type(original_content) is not bytes
        or not original_content
        or len(original_content) > 65536
    ):
        raise ValueError("AUTHORITY_ACQUISITION_DOCUMENT_INVALID")

    resolution = registry.resolve(
        authority_id=acquisition.authority_id,
        key_id=acquisition.authority_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(resolution["reason"])

    root = resolution["root"]

    if acquisition.acquisition_reference != root.acquisition_reference:
        raise ValueError("AUTHORITY_ACQUISITION_REFERENCE_MISMATCH")

    if not hmac.compare_digest(
        acquisition.authority_key_fingerprint,
        root.fingerprint,
    ):
        raise ValueError("AUTHORITY_ACQUISITION_KEY_PIN_MISMATCH")

    if acquisition.acquired_at_utc >= root.valid_until_utc:
        raise ValueError("AUTHORITY_ACQUISITION_AFTER_KEY_EXPIRY")

    document_digest = _authority_hashlib.sha256(
        original_content
    ).hexdigest()

    if not hmac.compare_digest(
        document_digest,
        acquisition.document_sha256,
    ):
        raise ValueError("AUTHORITY_ACQUISITION_DOCUMENT_HASH_MISMATCH")

    expected_document = (
        canonical_historical_authority_key_document(root)
    )

    if not hmac.compare_digest(
        original_content,
        expected_document,
    ):
        raise ValueError("AUTHORITY_ACQUISITION_KEY_DOCUMENT_MISMATCH")

    result = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_PROVENANCE_V1",
        "status": "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED",
        "acquisition_id": acquisition.acquisition_id,
        "authority_id": root.authority_id,
        "authority_key_id": root.key_id,
        "authority_key_fingerprint": root.fingerprint,
        "acquisition_reference": acquisition.acquisition_reference,
        "origin": acquisition.origin,
        "provider_id": acquisition.provider_id,
        "channel_id": acquisition.channel_id,
        "document_sha256": document_digest,
        "acquisition_sha256": _authority_hashlib.sha256(
            acquisition_payload
        ).hexdigest(),
        "acquired_at_utc": acquisition.acquired_at_utc.isoformat(
            timespec="microseconds"
        ),
        "assessed_at_utc": assessed_at_utc.isoformat(
            timespec="microseconds"
        ),
        "declared_root_matched": True,
        "declared_acquisition_reference_matched": True,
        "declared_key_pin_matched": True,
        "original_content_hash_verified": True,
        "canonical_key_document_matched": True,
        "declared_chronology_valid": True,
        "external_origin_claimed": (
            acquisition.origin == "EXTERNAL_DECLARATION"
        ),
        "external_provider_authenticated": False,
        "external_channel_authenticated": False,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_revocation_status_verified": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        _authority_hashlib.sha256(encoded).hexdigest()
    )

    return result




# Historical authority revocation evidence contract.

@_authority_dataclass(frozen=True, slots=True)
class HistoricalAuthorityRevocationEvidence:
    """Signed declared status of a historical authority key."""

    evidence_id: str
    authority_id: str
    authority_key_id: str
    authority_key_fingerprint: str
    responder_id: str
    responder_key_id: str
    responder_key_fingerprint: str
    status: str
    observed_at_utc: _authority_datetime
    issued_at_utc: _authority_datetime
    expires_at_utc: _authority_datetime
    revoked_at_utc: _authority_datetime | None = None


def canonical_historical_authority_revocation(evidence):
    import json

    if type(evidence) is not HistoricalAuthorityRevocationEvidence:
        raise ValueError("AUTHORITY_REVOCATION_EVIDENCE_INVALID")

    payload = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_REVOCATION_V1",
        "purpose": "HISTORICAL_AUTHORITY_KEY_STATUS",
    }

    for name in (
        "evidence_id",
        "authority_id",
        "authority_key_id",
        "responder_id",
        "responder_key_id",
    ):
        value = getattr(evidence, name)
        _validate_authority_identity(value)
        payload[name] = value

    for name in (
        "authority_key_fingerprint",
        "responder_key_fingerprint",
    ):
        value = getattr(evidence, name)

        if (
            type(value) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}", value
            )
        ):
            raise ValueError(
                "AUTHORITY_REVOCATION_FINGERPRINT_INVALID:" + name
            )

        payload[name] = value

    if (
        type(evidence.status) is not str
        or evidence.status not in (
            "GOOD", "REVOKED", "UNKNOWN"
        )
    ):
        raise ValueError("AUTHORITY_REVOCATION_STATUS_INVALID")

    payload["status"] = evidence.status

    for name in (
        "observed_at_utc",
        "issued_at_utc",
        "expires_at_utc",
    ):
        value = getattr(evidence, name)
        _validate_authority_time(value)
        payload[name] = value.isoformat(
            timespec="microseconds"
        )

    if not (
        evidence.observed_at_utc
        <= evidence.issued_at_utc
        < evidence.expires_at_utc
    ):
        raise ValueError("AUTHORITY_REVOCATION_CHRONOLOGY_INVALID")

    revoked_at = evidence.revoked_at_utc

    if evidence.status == "REVOKED":
        _validate_authority_time(revoked_at)

        if revoked_at > evidence.observed_at_utc:
            raise ValueError(
                "AUTHORITY_REVOCATION_EFFECTIVE_TIME_INVALID"
            )

    elif revoked_at is not None:
        raise ValueError(
            "AUTHORITY_REVOCATION_UNEXPECTED_EFFECTIVE_TIME"
        )

    payload["revoked_at_utc"] = (
        revoked_at.isoformat(timespec="microseconds")
        if revoked_at is not None else None
    )

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def assess_historical_authority_revocation(
    evidence,
    *,
    authority_registry,
    responder_registry,
    expected_responder_id,
    expected_responder_key_id,
    expected_responder_fingerprint,
    signature,
    assessed_at_utc,
    max_observation_age_seconds,
    revocation_store=None,
):
    """Assess signed declared status without granting external trust."""

    import hmac
    import json

    from datetime import timedelta

    from cryptography.exceptions import (
        InvalidSignature,
        UnsupportedAlgorithm,
    )

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    if (
        type(authority_registry) is not HistoricalAuthorityRegistry
        or type(responder_registry) is not HistoricalAuthorityRegistry
    ):
        raise ValueError("AUTHORITY_REVOCATION_REGISTRY_INVALID")

    if authority_registry is responder_registry:
        raise ValueError("AUTHORITY_REVOCATION_REGISTRY_NOT_SEPARATE")

    _validate_authority_time(assessed_at_utc)

    _validate_authority_identity(expected_responder_id)
    _validate_authority_identity(expected_responder_key_id)

    if (
        type(expected_responder_fingerprint) is not str
        or not _authority_re.fullmatch(
            r"[0-9a-f]{64}",
            expected_responder_fingerprint,
        )
    ):
        raise ValueError("AUTHORITY_REVOCATION_EXPECTED_PIN_INVALID")

    if (
        type(max_observation_age_seconds) is not int
        or not 1 <= max_observation_age_seconds <= 86400
    ):
        raise ValueError("AUTHORITY_REVOCATION_MAX_AGE_INVALID")

    if type(signature) is not bytes or len(signature) != 64:
        raise ValueError("AUTHORITY_REVOCATION_SIGNATURE_INVALID")

    payload = canonical_historical_authority_revocation(
        evidence
    )

    if (
        evidence.responder_id != expected_responder_id
        or evidence.responder_key_id != expected_responder_key_id
    ):
        raise ValueError("AUTHORITY_REVOCATION_RESPONDER_MISMATCH")

    if not hmac.compare_digest(
        evidence.responder_key_fingerprint,
        expected_responder_fingerprint,
    ):
        raise ValueError("AUTHORITY_REVOCATION_RESPONDER_PIN_MISMATCH")

    if not (
        evidence.issued_at_utc
        <= assessed_at_utc
        < evidence.expires_at_utc
    ):
        raise ValueError("AUTHORITY_REVOCATION_EVIDENCE_NOT_CURRENT")

    age = assessed_at_utc - evidence.observed_at_utc

    if age > timedelta(
        seconds=max_observation_age_seconds
    ):
        raise ValueError("AUTHORITY_REVOCATION_EVIDENCE_STALE")

    authority_resolution = authority_registry.resolve(
        authority_id=evidence.authority_id,
        key_id=evidence.authority_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if authority_resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(authority_resolution["reason"])

    authority = authority_resolution["root"]

    if not hmac.compare_digest(
        authority.fingerprint,
        evidence.authority_key_fingerprint,
    ):
        raise ValueError("AUTHORITY_REVOCATION_TARGET_PIN_MISMATCH")

    responder_resolution = responder_registry.resolve(
        authority_id=evidence.responder_id,
        key_id=evidence.responder_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if responder_resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(
            "REVOCATION_RESPONDER:" +
            responder_resolution["reason"]
        )

    responder = responder_resolution["root"]

    if not hmac.compare_digest(
        responder.fingerprint,
        expected_responder_fingerprint,
    ):
        raise ValueError("AUTHORITY_REVOCATION_ACTUAL_PIN_MISMATCH")

    if (
        responder.authority_id == authority.authority_id
        or hmac.compare_digest(
            responder.fingerprint,
            authority.fingerprint,
        )
    ):
        raise ValueError("AUTHORITY_REVOCATION_RESPONDER_NOT_SEPARATE")

    if not (
        responder.valid_from_utc
        <= evidence.observed_at_utc
        <= evidence.issued_at_utc
        < responder.valid_until_utc
    ):
        raise ValueError(
            "AUTHORITY_REVOCATION_OUTSIDE_RESPONDER_VALIDITY"
        )

    try:
        Ed25519PublicKey.from_public_bytes(
            responder.public_key_bytes
        ).verify(signature, payload)

    except InvalidSignature as error:
        raise ValueError(
            "AUTHORITY_REVOCATION_SIGNATURE_VERIFICATION_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "AUTHORITY_REVOCATION_CRYPTOGRAPHIC_ERROR"
        ) from error


    persistence_receipt = None

    if revocation_store is not None:
        from Database.historical_revocation_store import (
            HistoricalRevocationStore,
        )

        if type(revocation_store) is not HistoricalRevocationStore:
            raise ValueError("AUTHORITY_REVOCATION_STORE_INVALID")

        persistence_receipt = (
            revocation_store.record_verified_declaration(
                authority_id=evidence.authority_id,
                authority_key_id=evidence.authority_key_id,
                authority_key_fingerprint=(
                    evidence.authority_key_fingerprint
                ),
                evidence_id=evidence.evidence_id,
                evidence_sha256=_authority_hashlib.sha256(
                    payload
                ).hexdigest(),
                observed_at_utc=evidence.observed_at_utc,
                issued_at_utc=evidence.issued_at_utc,
                status=evidence.status,
            )
        )

    if persistence_receipt is not None:
        persistence_receipt = dict(persistence_receipt)
        persistence_receipt.pop("idempotent_replay", None)

    if evidence.status == "REVOKED":
        raise ValueError("AUTHORITY_REVOCATION_CONFIRMED_DECLARED")

    if evidence.status == "UNKNOWN":
        raise ValueError("AUTHORITY_REVOCATION_STATUS_UNKNOWN")

    result = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_REVOCATION_ASSESSMENT_V1",
        "status": "PRELIMINARY_DECLARED_GOOD_STATUS",
        "evidence_id": evidence.evidence_id,
        "authority_id": authority.authority_id,
        "authority_key_id": authority.key_id,
        "authority_key_fingerprint": authority.fingerprint,
        "responder_id": responder.authority_id,
        "responder_key_id": responder.key_id,
        "responder_key_fingerprint": responder.fingerprint,
        "declared_revocation_status": evidence.status,
        "observed_at_utc": evidence.observed_at_utc.isoformat(),
        "issued_at_utc": evidence.issued_at_utc.isoformat(),
        "expires_at_utc": evidence.expires_at_utc.isoformat(),
        "assessed_at_utc": assessed_at_utc.isoformat(),
        "max_observation_age_seconds": max_observation_age_seconds,
        "evidence_sha256": _authority_hashlib.sha256(
            payload
        ).hexdigest(),
        "signature_sha256": _authority_hashlib.sha256(
            signature
        ).hexdigest(),
        "declared_target_key_matched": True,
        "declared_responder_pin_matched": True,
        "declared_responder_key_separate": True,
        "declared_revocation_signature_verified": True,
        "declared_revocation_evidence_current": True,
        "local_revocation_history_checked": (
            persistence_receipt is not None
        ),
        "local_revocation_persistence_receipt": (
            persistence_receipt
        ),
        "independent_responder_authority_verified": False,
        "independent_revocation_status_verified": False,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        _authority_hashlib.sha256(encoded).hexdigest()
    )

    return result




# Historical authority timestamp evidence contract.

@_authority_dataclass(frozen=True, slots=True)
class HistoricalAuthorityTimestampEvidence:
    """Declared signed timestamp, not independent time proof."""

    timestamp_id: str
    subject_type: str
    subject_id: str
    subject_sha256: str
    subject_signer_fingerprint: str
    timestamp_authority_id: str
    timestamp_key_id: str
    timestamp_key_fingerprint: str
    timestamped_at_utc: _authority_datetime


def canonical_historical_authority_timestamp(evidence):
    import json

    if type(evidence) is not HistoricalAuthorityTimestampEvidence:
        raise ValueError("AUTHORITY_TIMESTAMP_EVIDENCE_INVALID")

    payload = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_TIMESTAMP_V1",
        "purpose": "HISTORICAL_SIGNED_EVIDENCE_TIME_BINDING",
    }

    for name in (
        "timestamp_id",
        "subject_id",
        "timestamp_authority_id",
        "timestamp_key_id",
    ):
        value = getattr(evidence, name)
        _validate_authority_identity(value)
        payload[name] = value

    if (
        type(evidence.subject_type) is not str
        or evidence.subject_type not in (
            "AUTHORITY_ATTESTATION",
            "AUTHORITY_REVOCATION",
            "HISTORICAL_ECONOMIC_SIGNATURE",
        )
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SUBJECT_TYPE_INVALID")

    payload["subject_type"] = evidence.subject_type

    for name in (
        "subject_sha256",
        "subject_signer_fingerprint",
        "timestamp_key_fingerprint",
    ):
        value = getattr(evidence, name)

        if (
            type(value) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}", value
            )
        ):
            raise ValueError(
                "AUTHORITY_TIMESTAMP_HASH_INVALID:" + name
            )

        payload[name] = value

    _validate_authority_time(
        evidence.timestamped_at_utc
    )

    payload["timestamped_at_utc"] = (
        evidence.timestamped_at_utc.isoformat(
            timespec="microseconds"
        )
    )

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def historical_signed_subject_sha256(
    subject_payload,
    subject_signature,
):
    """Bind the exact payload and signature with domain separation."""

    if (
        type(subject_payload) is not bytes
        or not subject_payload
        or len(subject_payload) > 1048576
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SUBJECT_INVALID")

    if (
        type(subject_signature) is not bytes
        or len(subject_signature) != 64
    ):
        raise ValueError(
            "AUTHORITY_TIMESTAMP_SUBJECT_SIGNATURE_INVALID"
        )

    framed = (
        b"PHX_HISTORICAL_SIGNED_SUBJECT_V1"
        + len(subject_payload).to_bytes(8, "big")
        + subject_payload
        + subject_signature
    )

    return _authority_hashlib.sha256(
        framed
    ).hexdigest()


def assess_historical_authority_timestamp(
    evidence,
    *,
    timestamp_registry,
    expected_timestamp_authority_id,
    expected_timestamp_key_id,
    expected_timestamp_key_fingerprint,
    expected_subject_type,
    expected_subject_id,
    subject_payload,
    subject_signature,
    subject_public_key,
    subject_signed_at_utc,
    timestamp_signature,
    assessed_at_utc,
    max_timestamp_delay_seconds,
):
    """Verify declared timestamp binding and cryptographic signatures.

    Neither the declared timestamp nor the supplied public keys
    establish independent trusted time or external source authority.
    """

    import hmac
    import json

    from datetime import timedelta

    from cryptography.exceptions import (
        InvalidSignature,
        UnsupportedAlgorithm,
    )

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    if type(timestamp_registry) is not HistoricalAuthorityRegistry:
        raise ValueError("AUTHORITY_TIMESTAMP_REGISTRY_INVALID")

    _validate_authority_time(assessed_at_utc)
    _validate_authority_time(subject_signed_at_utc)

    _validate_authority_identity(expected_subject_id)
    _validate_authority_identity(
        expected_timestamp_authority_id
    )
    _validate_authority_identity(
        expected_timestamp_key_id
    )

    if (
        type(expected_timestamp_key_fingerprint) is not str
        or not _authority_re.fullmatch(
            r"[0-9a-f]{64}",
            expected_timestamp_key_fingerprint,
        )
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_EXPECTED_PIN_INVALID")

    if (
        type(max_timestamp_delay_seconds) is not int
        or not 0 <= max_timestamp_delay_seconds <= 86400
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_MAX_DELAY_INVALID")

    if (
        type(timestamp_signature) is not bytes
        or len(timestamp_signature) != 64
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SIGNATURE_INVALID")

    if (
        type(subject_public_key) is not bytes
        or len(subject_public_key) != 32
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SUBJECT_KEY_INVALID")

    payload = canonical_historical_authority_timestamp(
        evidence
    )

    if (
        evidence.subject_type != expected_subject_type
        or evidence.subject_id != expected_subject_id
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SUBJECT_MISMATCH")

    if (
        evidence.timestamp_authority_id
        != expected_timestamp_authority_id
        or evidence.timestamp_key_id
        != expected_timestamp_key_id
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SIGNER_MISMATCH")

    if not hmac.compare_digest(
        evidence.timestamp_key_fingerprint,
        expected_timestamp_key_fingerprint,
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SIGNER_PIN_MISMATCH")

    subject_digest = historical_signed_subject_sha256(
        subject_payload,
        subject_signature,
    )

    if not hmac.compare_digest(
        subject_digest,
        evidence.subject_sha256,
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_SUBJECT_HASH_MISMATCH")

    subject_fingerprint = _authority_hashlib.sha256(
        subject_public_key
    ).hexdigest()

    if not hmac.compare_digest(
        subject_fingerprint,
        evidence.subject_signer_fingerprint,
    ):
        raise ValueError(
            "AUTHORITY_TIMESTAMP_SUBJECT_SIGNER_MISMATCH"
        )

    if not (
        subject_signed_at_utc
        <= evidence.timestamped_at_utc
        <= assessed_at_utc
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_CHRONOLOGY_INVALID")

    delay = (
        evidence.timestamped_at_utc
        - subject_signed_at_utc
    )

    if delay > timedelta(
        seconds=max_timestamp_delay_seconds
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_DELAY_EXCEEDED")

    resolution = timestamp_registry.resolve(
        authority_id=evidence.timestamp_authority_id,
        key_id=evidence.timestamp_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(
            "TIMESTAMP_AUTHORITY:" + resolution["reason"]
        )

    authority = resolution["root"]

    if not hmac.compare_digest(
        authority.fingerprint,
        expected_timestamp_key_fingerprint,
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_ACTUAL_PIN_MISMATCH")

    if hmac.compare_digest(
        authority.fingerprint,
        subject_fingerprint,
    ):
        raise ValueError("AUTHORITY_TIMESTAMP_KEY_NOT_SEPARATE")

    if not (
        authority.valid_from_utc
        <= evidence.timestamped_at_utc
        < authority.valid_until_utc
    ):
        raise ValueError(
            "AUTHORITY_TIMESTAMP_OUTSIDE_KEY_VALIDITY"
        )

    try:
        Ed25519PublicKey.from_public_bytes(
            subject_public_key
        ).verify(
            subject_signature,
            subject_payload,
        )

    except InvalidSignature as error:
        raise ValueError(
            "AUTHORITY_TIMESTAMP_SUBJECT_SIGNATURE_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "AUTHORITY_TIMESTAMP_SUBJECT_CRYPTOGRAPHIC_ERROR"
        ) from error

    try:
        Ed25519PublicKey.from_public_bytes(
            authority.public_key_bytes
        ).verify(
            timestamp_signature,
            payload,
        )

    except InvalidSignature as error:
        raise ValueError(
            "AUTHORITY_TIMESTAMP_SIGNATURE_VERIFICATION_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "AUTHORITY_TIMESTAMP_CRYPTOGRAPHIC_ERROR"
        ) from error

    result = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_TIMESTAMP_ASSESSMENT_V1",
        "status": "PRELIMINARY_DECLARED_TIMESTAMP_BOUND",
        "timestamp_id": evidence.timestamp_id,
        "subject_type": evidence.subject_type,
        "subject_id": evidence.subject_id,
        "subject_sha256": subject_digest,
        "subject_signer_fingerprint": subject_fingerprint,
        "timestamp_authority_id": authority.authority_id,
        "timestamp_key_id": authority.key_id,
        "timestamp_key_fingerprint": authority.fingerprint,
        "subject_signed_at_utc": subject_signed_at_utc.isoformat(),
        "timestamped_at_utc": evidence.timestamped_at_utc.isoformat(),
        "assessed_at_utc": assessed_at_utc.isoformat(),
        "max_timestamp_delay_seconds": max_timestamp_delay_seconds,
        "timestamp_evidence_sha256": _authority_hashlib.sha256(
            payload
        ).hexdigest(),
        "timestamp_signature_sha256": _authority_hashlib.sha256(
            timestamp_signature
        ).hexdigest(),
        "declared_subject_hash_matched": True,
        "declared_subject_signature_verified": True,
        "declared_timestamp_signature_verified": True,
        "declared_timestamp_key_pin_matched": True,
        "declared_timestamp_key_separate": True,
        "declared_chronology_valid": True,
        "independent_timestamp_authority_verified": False,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_revocation_status_verified": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        _authority_hashlib.sha256(encoded).hexdigest()
    )

    return result




# Historical evidence custody receipt contract.

@_authority_dataclass(frozen=True, slots=True)
class HistoricalAuthorityCustodyReceipt:
    """Declared signed archive receipt, not independent custody proof."""

    receipt_id: str
    archive_id: str
    archive_object_id: str
    evidence_id: str
    document_sha256: str
    signed_subject_sha256: str
    manifest_sha256: str
    producer_key_fingerprint: str
    custodian_id: str
    custodian_key_id: str
    custodian_key_fingerprint: str
    deposited_at_utc: _authority_datetime
    receipt_issued_at_utc: _authority_datetime
    retain_until_utc: _authority_datetime


def canonical_historical_custody_manifest(
    *,
    evidence_id,
    original_content,
    subject_payload,
    subject_signature,
    producer_public_key,
):
    """Build the canonical manifest of the exact archived materials."""

    import json

    _validate_authority_identity(evidence_id)

    if (
        type(original_content) is not bytes
        or not original_content
        or len(original_content) > 16777216
    ):
        raise ValueError("AUTHORITY_CUSTODY_DOCUMENT_INVALID")

    if (
        type(producer_public_key) is not bytes
        or len(producer_public_key) != 32
    ):
        raise ValueError("AUTHORITY_CUSTODY_PRODUCER_KEY_INVALID")

    subject_digest = historical_signed_subject_sha256(
        subject_payload,
        subject_signature,
    )

    payload = {
        "protocol": "PHX_HISTORICAL_CUSTODY_MANIFEST_V1",
        "evidence_id": evidence_id,
        "document_sha256": _authority_hashlib.sha256(
            original_content
        ).hexdigest(),
        "document_size_bytes": len(original_content),
        "subject_payload_sha256": _authority_hashlib.sha256(
            subject_payload
        ).hexdigest(),
        "subject_signature_sha256": _authority_hashlib.sha256(
            subject_signature
        ).hexdigest(),
        "signed_subject_sha256": subject_digest,
        "producer_key_fingerprint": _authority_hashlib.sha256(
            producer_public_key
        ).hexdigest(),
    }

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def canonical_historical_authority_custody(receipt):
    import json

    if type(receipt) is not HistoricalAuthorityCustodyReceipt:
        raise ValueError("AUTHORITY_CUSTODY_RECEIPT_INVALID")

    payload = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_CUSTODY_V1",
        "purpose": "HISTORICAL_EVIDENCE_ARCHIVE_RECEIPT",
    }

    for name in (
        "receipt_id",
        "archive_id",
        "archive_object_id",
        "evidence_id",
        "custodian_id",
        "custodian_key_id",
    ):
        value = getattr(receipt, name)
        _validate_authority_identity(value)
        payload[name] = value

    for name in (
        "document_sha256",
        "signed_subject_sha256",
        "manifest_sha256",
        "producer_key_fingerprint",
        "custodian_key_fingerprint",
    ):
        value = getattr(receipt, name)

        if (
            type(value) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}", value
            )
        ):
            raise ValueError(
                "AUTHORITY_CUSTODY_HASH_INVALID:" + name
            )

        payload[name] = value

    for name in (
        "deposited_at_utc",
        "receipt_issued_at_utc",
        "retain_until_utc",
    ):
        value = getattr(receipt, name)
        _validate_authority_time(value)

        payload[name] = value.isoformat(
            timespec="microseconds"
        )

    if not (
        receipt.deposited_at_utc
        <= receipt.receipt_issued_at_utc
        < receipt.retain_until_utc
    ):
        raise ValueError("AUTHORITY_CUSTODY_CHRONOLOGY_INVALID")

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def assess_historical_authority_custody(
    receipt,
    *,
    custodian_registry,
    expected_custodian_id,
    expected_custodian_key_id,
    expected_custodian_fingerprint,
    expected_archive_id,
    expected_archive_object_id,
    expected_evidence_id,
    original_content,
    subject_payload,
    subject_signature,
    producer_public_key,
    original_manifest,
    receipt_signature,
    assessed_at_utc,
    minimum_retain_until_utc,
):
    """Verify declared custody bindings without granting external trust."""

    import hmac
    import json

    from cryptography.exceptions import (
        InvalidSignature,
        UnsupportedAlgorithm,
    )

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    if type(custodian_registry) is not HistoricalAuthorityRegistry:
        raise ValueError("AUTHORITY_CUSTODY_REGISTRY_INVALID")

    _validate_authority_time(assessed_at_utc)
    _validate_authority_time(minimum_retain_until_utc)

    if minimum_retain_until_utc <= assessed_at_utc:
        raise ValueError("AUTHORITY_CUSTODY_RETENTION_POLICY_INVALID")

    for value in (
        expected_custodian_id,
        expected_custodian_key_id,
        expected_archive_id,
        expected_archive_object_id,
        expected_evidence_id,
    ):
        _validate_authority_identity(value)

    if (
        type(expected_custodian_fingerprint) is not str
        or not _authority_re.fullmatch(
            r"[0-9a-f]{64}",
            expected_custodian_fingerprint,
        )
    ):
        raise ValueError("AUTHORITY_CUSTODY_EXPECTED_PIN_INVALID")

    if (
        type(receipt_signature) is not bytes
        or len(receipt_signature) != 64
    ):
        raise ValueError("AUTHORITY_CUSTODY_SIGNATURE_INVALID")

    if (
        type(original_manifest) is not bytes
        or not original_manifest
        or len(original_manifest) > 65536
    ):
        raise ValueError("AUTHORITY_CUSTODY_MANIFEST_INVALID")

    payload = canonical_historical_authority_custody(
        receipt
    )

    bindings = (
        ("custodian_id", expected_custodian_id),
        ("custodian_key_id", expected_custodian_key_id),
        ("archive_id", expected_archive_id),
        ("archive_object_id", expected_archive_object_id),
        ("evidence_id", expected_evidence_id),
    )

    for field, expected in bindings:
        if getattr(receipt, field) != expected:
            raise ValueError(
                "AUTHORITY_CUSTODY_SCOPE_MISMATCH:" + field
            )

    if not hmac.compare_digest(
        receipt.custodian_key_fingerprint,
        expected_custodian_fingerprint,
    ):
        raise ValueError("AUTHORITY_CUSTODY_SIGNER_PIN_MISMATCH")

    if not (
        receipt.receipt_issued_at_utc
        <= assessed_at_utc
        < receipt.retain_until_utc
    ):
        raise ValueError("AUTHORITY_CUSTODY_RECEIPT_NOT_CURRENT")

    if receipt.retain_until_utc < minimum_retain_until_utc:
        raise ValueError("AUTHORITY_CUSTODY_RETENTION_INSUFFICIENT")

    expected_manifest = canonical_historical_custody_manifest(
        evidence_id=expected_evidence_id,
        original_content=original_content,
        subject_payload=subject_payload,
        subject_signature=subject_signature,
        producer_public_key=producer_public_key,
    )

    manifest_digest = _authority_hashlib.sha256(
        original_manifest
    ).hexdigest()

    if not hmac.compare_digest(
        manifest_digest,
        receipt.manifest_sha256,
    ):
        raise ValueError("AUTHORITY_CUSTODY_MANIFEST_HASH_MISMATCH")

    if not hmac.compare_digest(
        original_manifest,
        expected_manifest,
    ):
        raise ValueError("AUTHORITY_CUSTODY_MANIFEST_CONTENT_MISMATCH")

    manifest = json.loads(expected_manifest)

    for field in (
        "document_sha256",
        "signed_subject_sha256",
        "producer_key_fingerprint",
    ):
        if not hmac.compare_digest(
            getattr(receipt, field),
            manifest[field],
        ):
            raise ValueError(
                "AUTHORITY_CUSTODY_CONTENT_BINDING_MISMATCH:" + field
            )

    resolution = custodian_registry.resolve(
        authority_id=receipt.custodian_id,
        key_id=receipt.custodian_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(
            "CUSTODY_AUTHORITY:" + resolution["reason"]
        )

    custodian = resolution["root"]

    if not hmac.compare_digest(
        custodian.fingerprint,
        expected_custodian_fingerprint,
    ):
        raise ValueError("AUTHORITY_CUSTODY_ACTUAL_PIN_MISMATCH")

    if hmac.compare_digest(
        custodian.fingerprint,
        manifest["producer_key_fingerprint"],
    ):
        raise ValueError("AUTHORITY_CUSTODY_KEY_NOT_SEPARATE")

    if not (
        custodian.valid_from_utc
        <= receipt.deposited_at_utc
        <= receipt.receipt_issued_at_utc
        < custodian.valid_until_utc
    ):
        raise ValueError("AUTHORITY_CUSTODY_OUTSIDE_KEY_VALIDITY")

    try:
        Ed25519PublicKey.from_public_bytes(
            producer_public_key
        ).verify(
            subject_signature,
            subject_payload,
        )

    except InvalidSignature as error:
        raise ValueError(
            "AUTHORITY_CUSTODY_PRODUCER_SIGNATURE_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "AUTHORITY_CUSTODY_PRODUCER_CRYPTOGRAPHIC_ERROR"
        ) from error

    try:
        Ed25519PublicKey.from_public_bytes(
            custodian.public_key_bytes
        ).verify(
            receipt_signature,
            payload,
        )

    except InvalidSignature as error:
        raise ValueError(
            "AUTHORITY_CUSTODY_SIGNATURE_VERIFICATION_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "AUTHORITY_CUSTODY_CRYPTOGRAPHIC_ERROR"
        ) from error

    result = {
        "protocol": "PHX_HISTORICAL_AUTHORITY_CUSTODY_ASSESSMENT_V1",
        "status": "PRELIMINARY_DECLARED_CUSTODY_RECEIPT_BOUND",
        "receipt_id": receipt.receipt_id,
        "archive_id": receipt.archive_id,
        "archive_object_id": receipt.archive_object_id,
        "evidence_id": receipt.evidence_id,
        "document_sha256": manifest["document_sha256"],
        "signed_subject_sha256": manifest["signed_subject_sha256"],
        "manifest_sha256": manifest_digest,
        "producer_key_fingerprint": manifest["producer_key_fingerprint"],
        "custodian_id": custodian.authority_id,
        "custodian_key_id": custodian.key_id,
        "custodian_key_fingerprint": custodian.fingerprint,
        "deposited_at_utc": receipt.deposited_at_utc.isoformat(),
        "receipt_issued_at_utc": receipt.receipt_issued_at_utc.isoformat(),
        "retain_until_utc": receipt.retain_until_utc.isoformat(),
        "minimum_retain_until_utc": minimum_retain_until_utc.isoformat(),
        "assessed_at_utc": assessed_at_utc.isoformat(),
        "receipt_sha256": _authority_hashlib.sha256(
            payload
        ).hexdigest(),
        "receipt_signature_sha256": _authority_hashlib.sha256(
            receipt_signature
        ).hexdigest(),
        "declared_archive_scope_matched": True,
        "declared_document_hash_matched": True,
        "declared_signed_subject_matched": True,
        "declared_manifest_content_matched": True,
        "declared_producer_signature_verified": True,
        "declared_custodian_signature_verified": True,
        "declared_custodian_key_pin_matched": True,
        "declared_custodian_key_separate": True,
        "declared_retention_period_sufficient": True,
        "independent_archive_retrieval_verified": False,
        "independent_archive_immutability_verified": False,
        "independent_custodian_authority_verified": False,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_revocation_status_verified": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        _authority_hashlib.sha256(encoded).hexdigest()
    )

    return result



# B45C20G4C1 - Historical revocation checkpoint contract.

@_authority_dataclass(frozen=True, slots=True)
class HistoricalRevocationCheckpointEvidence:
    """Declared custodian checkpoint; not independent trust proof."""

    checkpoint_id: str
    archive_id: str
    event_count: int
    chain_head_sha256: str
    custodian_id: str
    custodian_key_id: str
    custodian_key_fingerprint: str
    request_nonce: str
    requested_at_utc: _authority_datetime
    issued_at_utc: _authority_datetime
    expires_at_utc: _authority_datetime


def canonical_historical_revocation_checkpoint(evidence):
    """Validate and serialize a domain-separated checkpoint declaration."""

    import json

    if type(evidence) is not HistoricalRevocationCheckpointEvidence:
        raise ValueError("REVOCATION_CHECKPOINT_EVIDENCE_INVALID")

    payload = {
        "protocol": "PHX_HISTORICAL_REVOCATION_CUSTODIAN_CHECKPOINT_V1",
        "purpose": "HISTORICAL_REVOCATION_ARCHIVE_CONTINUITY",
    }

    for name in (
        "checkpoint_id",
        "custodian_id",
        "custodian_key_id",
    ):
        value = getattr(evidence, name)
        _validate_authority_identity(value)
        payload[name] = value

    if (
        type(evidence.archive_id) is not str
        or not _authority_re.fullmatch(
            r"[0-9a-f]{32}", evidence.archive_id
        )
    ):
        raise ValueError("REVOCATION_CHECKPOINT_ARCHIVE_INVALID")

    payload["archive_id"] = evidence.archive_id

    if (
        type(evidence.event_count) is not int
        or not 0 <= evidence.event_count <= 9223372036854775807
    ):
        raise ValueError("REVOCATION_CHECKPOINT_COUNT_INVALID")

    payload["event_count"] = evidence.event_count

    for name in (
        "chain_head_sha256",
        "custodian_key_fingerprint",
        "request_nonce",
    ):
        value = getattr(evidence, name)

        if (
            type(value) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}", value
            )
        ):
            raise ValueError(
                "REVOCATION_CHECKPOINT_HASH_INVALID:" + name
            )

        payload[name] = value

    if (
        evidence.event_count == 0
        and evidence.chain_head_sha256 != "0" * 64
    ):
        raise ValueError("REVOCATION_CHECKPOINT_GENESIS_INVALID")

    if (
        evidence.event_count > 0
        and evidence.chain_head_sha256 == "0" * 64
    ):
        raise ValueError("REVOCATION_CHECKPOINT_HEAD_INVALID")

    for name in (
        "requested_at_utc",
        "issued_at_utc",
        "expires_at_utc",
    ):
        value = getattr(evidence, name)
        _validate_authority_time(value)

        payload[name] = value.isoformat(
            timespec="microseconds"
        )

    if not (
        evidence.requested_at_utc
        <= evidence.issued_at_utc
        < evidence.expires_at_utc
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_CHRONOLOGY_INVALID"
        )

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")



# B45C20G4C2 - Declared custodian checkpoint verification.

def generate_historical_revocation_checkpoint_nonce():
    """Generate an unpredictable 256-bit request challenge."""

    import secrets

    return secrets.token_hex(32)


def assess_historical_revocation_checkpoint(
    evidence,
    *,
    custodian_registry,
    expected_custodian_id,
    expected_custodian_key_id,
    expected_custodian_fingerprint,
    expected_archive_id,
    expected_request_nonce,
    expected_requested_at_utc,
    signature,
    assessed_at_utc,
    max_response_age_seconds,
):
    """Verify a declared response without establishing external trust."""

    import hmac
    from datetime import timedelta

    from cryptography.exceptions import (
        InvalidSignature,
        UnsupportedAlgorithm,
    )
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    payload = canonical_historical_revocation_checkpoint(
        evidence
    )

    if type(custodian_registry) is not HistoricalAuthorityRegistry:
        raise ValueError(
            "REVOCATION_CHECKPOINT_REGISTRY_INVALID"
        )

    _validate_authority_identity(expected_custodian_id)
    _validate_authority_identity(expected_custodian_key_id)

    for value in (
        expected_custodian_fingerprint,
        expected_request_nonce,
    ):
        if (
            type(value) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}", value
            )
        ):
            raise ValueError(
                "REVOCATION_CHECKPOINT_EXPECTATION_INVALID"
            )

    if (
        type(expected_archive_id) is not str
        or not _authority_re.fullmatch(
            r"[0-9a-f]{32}", expected_archive_id
        )
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_EXPECTED_ARCHIVE_INVALID"
        )

    _validate_authority_time(expected_requested_at_utc)
    _validate_authority_time(assessed_at_utc)

    if (
        type(max_response_age_seconds) is not int
        or not 1 <= max_response_age_seconds <= 3600
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_MAX_AGE_INVALID"
        )

    if (
        type(signature) is not bytes
        or len(signature) != 64
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_SIGNATURE_INVALID"
        )

    if (
        evidence.custodian_id != expected_custodian_id
        or evidence.custodian_key_id != expected_custodian_key_id
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_CUSTODIAN_MISMATCH"
        )

    if not hmac.compare_digest(
        evidence.custodian_key_fingerprint,
        expected_custodian_fingerprint,
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_KEY_PIN_MISMATCH"
        )

    if not hmac.compare_digest(
        evidence.archive_id,
        expected_archive_id,
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_ARCHIVE_MISMATCH"
        )

    if not hmac.compare_digest(
        evidence.request_nonce,
        expected_request_nonce,
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_NONCE_MISMATCH"
        )

    if evidence.requested_at_utc != expected_requested_at_utc:
        raise ValueError(
            "REVOCATION_CHECKPOINT_REQUEST_TIME_MISMATCH"
        )

    if not (
        expected_requested_at_utc
        <= evidence.issued_at_utc
        <= assessed_at_utc
        < evidence.expires_at_utc
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_RESPONSE_TIME_INVALID"
        )

    maximum_age = timedelta(
        seconds=max_response_age_seconds
    )

    if (
        assessed_at_utc - expected_requested_at_utc
        > maximum_age
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_RESPONSE_STALE"
        )

    resolution = custodian_registry.resolve(
        authority_id=expected_custodian_id,
        key_id=expected_custodian_key_id,
        assessed_at_utc=assessed_at_utc,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise ValueError(
            "REVOCATION_CHECKPOINT_CUSTODIAN:"
            + resolution["reason"]
        )

    custodian = resolution["root"]

    if not hmac.compare_digest(
        custodian.fingerprint,
        expected_custodian_fingerprint,
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_ACTUAL_PIN_MISMATCH"
        )

    if not (
        custodian.valid_from_utc
        <= evidence.issued_at_utc
        < custodian.valid_until_utc
    ):
        raise ValueError(
            "REVOCATION_CHECKPOINT_KEY_TIME_INVALID"
        )

    try:
        Ed25519PublicKey.from_public_bytes(
            custodian.public_key_bytes
        ).verify(signature, payload)

    except InvalidSignature as error:
        raise ValueError(
            "REVOCATION_CHECKPOINT_SIGNATURE_FAILED"
        ) from error

    except (
        ValueError,
        TypeError,
        UnsupportedAlgorithm,
    ) as error:
        raise ValueError(
            "REVOCATION_CHECKPOINT_CRYPTOGRAPHIC_ERROR"
        ) from error

    return {
        "protocol":
            "PHX_HISTORICAL_REVOCATION_CHECKPOINT_ASSESSMENT_V1",
        "status":
            "PRELIMINARY_DECLARED_CHECKPOINT_SIGNATURE_VALID",
        "checkpoint_id": evidence.checkpoint_id,
        "checkpoint": {
            "protocol":
                "PHX_HISTORICAL_REVOCATION_CHECKPOINT_V1",
            "archive_id": evidence.archive_id,
            "event_count": evidence.event_count,
            "chain_head_sha256":
                evidence.chain_head_sha256,
        },
        "custodian_id": custodian.authority_id,
        "custodian_key_id": custodian.key_id,
        "custodian_key_fingerprint": custodian.fingerprint,
        "request_nonce": evidence.request_nonce,
        "requested_at_utc":
            evidence.requested_at_utc.isoformat(),
        "issued_at_utc":
            evidence.issued_at_utc.isoformat(),
        "expires_at_utc":
            evidence.expires_at_utc.isoformat(),
        "assessed_at_utc":
            assessed_at_utc.isoformat(),
        "checkpoint_evidence_sha256":
            _authority_hashlib.sha256(payload).hexdigest(),
        "checkpoint_signature_sha256":
            _authority_hashlib.sha256(signature).hexdigest(),
        "declared_custodian_signature_verified": True,
        "declared_custodian_key_pin_matched": True,
        "declared_archive_matched": True,
        "declared_request_nonce_matched": True,
        "declared_response_freshness_valid": True,
        "independent_custodian_authority_verified": False,
        "independent_checkpoint_current_verified": False,
        "independent_revocation_status_verified": False,
        "revocation_rollback_protection_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }



# B45C20G4C3A - Signed checkpoint reconciliation.

def reconcile_historical_revocation_checkpoint(
    evidence,
    *,
    revocation_store,
    custodian_registry,
    expected_custodian_id,
    expected_custodian_key_id,
    expected_custodian_fingerprint,
    expected_archive_id,
    expected_request_nonce,
    expected_requested_at_utc,
    signature,
    assessed_at_utc,
    max_response_age_seconds,
):
    """Recompute signed evidence and reconcile the local archive.

    Local consistency is not independent external authentication.
    A coherent extension remains pending external confirmation.
    """

    from Database.historical_revocation_store import (
        HistoricalRevocationStore,
    )

    if type(revocation_store) is not HistoricalRevocationStore:
        raise ValueError(
            "REVOCATION_CHECKPOINT_STORE_INVALID"
        )

    assessment = assess_historical_revocation_checkpoint(
        evidence,
        custodian_registry=custodian_registry,
        expected_custodian_id=expected_custodian_id,
        expected_custodian_key_id=expected_custodian_key_id,
        expected_custodian_fingerprint=(
            expected_custodian_fingerprint
        ),
        expected_archive_id=expected_archive_id,
        expected_request_nonce=expected_request_nonce,
        expected_requested_at_utc=expected_requested_at_utc,
        signature=signature,
        assessed_at_utc=assessed_at_utc,
        max_response_age_seconds=max_response_age_seconds,
    )

    declared = assessment["checkpoint"]

    local = revocation_store.checkpoint(
        expected=declared
    )

    pending_count = (
        local["event_count"]
        - declared["event_count"]
    )

    if pending_count < 0:
        raise ValueError(
            "REVOCATION_CHECKPOINT_LOCAL_ROLLBACK"
        )

    coherent = local == declared

    if pending_count == 0 and not coherent:
        raise ValueError(
            "REVOCATION_CHECKPOINT_LOCAL_HEAD_MISMATCH"
        )

    result = {
        "protocol":
            "PHX_HISTORICAL_REVOCATION_RECONCILIATION_V1",
        "status": (
            "PRELIMINARY_DECLARED_CHECKPOINT_COHERENT"
            if coherent
            else "PENDING_EXTERNAL_CHECKPOINT_CONFIRMATION"
        ),
        "checkpoint_assessment": assessment,
        "declared_checkpoint": dict(declared),
        "local_checkpoint": dict(local),
        "local_prefix_verified": True,
        "local_head_matches_declared": coherent,
        "pending_event_count": pending_count,
        "external_confirmation_pending": not coherent,
        "declared_checkpoint_signature_verified": True,
        "independent_custodian_authority_verified": False,
        "independent_checkpoint_current_verified": False,
        "independent_revocation_status_verified": False,
        "revocation_rollback_protection_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    import json

    result["assessment_sha256"] = (
        _authority_hashlib.sha256(
            json.dumps(
                result,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            ).encode("ascii")
        ).hexdigest()
    )

    return result



# B45C20G4C3B - Single-use checkpoint request.

class HistoricalRevocationCheckpointRequest:
    """Process-local single-use custodian challenge."""

    def __init__(
        self,
        *,
        archive_id,
        custodian_id,
        custodian_key_id,
        custodian_key_fingerprint,
        max_response_age_seconds,
    ):
        import threading
        from datetime import datetime, timezone

        _validate_authority_identity(custodian_id)
        _validate_authority_identity(custodian_key_id)

        if (
            type(archive_id) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{32}", archive_id
            )
        ):
            raise ValueError(
                "REVOCATION_REQUEST_ARCHIVE_INVALID"
            )

        if (
            type(custodian_key_fingerprint) is not str
            or not _authority_re.fullmatch(
                r"[0-9a-f]{64}",
                custodian_key_fingerprint,
            )
        ):
            raise ValueError(
                "REVOCATION_REQUEST_KEY_PIN_INVALID"
            )

        if (
            type(max_response_age_seconds) is not int
            or not 1 <= max_response_age_seconds <= 3600
        ):
            raise ValueError(
                "REVOCATION_REQUEST_MAX_AGE_INVALID"
            )

        self._archive_id = archive_id
        self._custodian_id = custodian_id
        self._custodian_key_id = custodian_key_id
        self._custodian_key_fingerprint = (
            custodian_key_fingerprint
        )
        self._max_response_age_seconds = (
            max_response_age_seconds
        )
        self._nonce = (
            generate_historical_revocation_checkpoint_nonce()
        )
        self._requested_at = datetime.now(timezone.utc)
        self._consumed = False
        self._lock = threading.Lock()

    @property
    def consumed(self):
        with self._lock:
            return self._consumed

    def request_payload(self):
        with self._lock:
            if self._consumed:
                raise ValueError(
                    "REVOCATION_REQUEST_ALREADY_CONSUMED"
                )

            return {
                "protocol":
                    "PHX_HISTORICAL_REVOCATION_CHECKPOINT_REQUEST_V1",
                "archive_id": self._archive_id,
                "custodian_id": self._custodian_id,
                "custodian_key_id": self._custodian_key_id,
                "custodian_key_fingerprint":
                    self._custodian_key_fingerprint,
                "request_nonce": self._nonce,
                "requested_at_utc":
                    self._requested_at.isoformat(),
                "max_response_age_seconds":
                    self._max_response_age_seconds,
            }

    def consume(
        self,
        evidence,
        *,
        signature,
        custodian_registry,
        revocation_store,
    ):
        from datetime import datetime, timezone

        with self._lock:
            if self._consumed:
                raise ValueError(
                    "REVOCATION_REQUEST_ALREADY_CONSUMED"
                )

            # Burn the challenge before any verification.
            # Invalid responses require a fresh request.
            self._consumed = True

            return reconcile_historical_revocation_checkpoint(
                evidence,
                revocation_store=revocation_store,
                custodian_registry=custodian_registry,
                expected_custodian_id=self._custodian_id,
                expected_custodian_key_id=self._custodian_key_id,
                expected_custodian_fingerprint=(
                    self._custodian_key_fingerprint
                ),
                expected_archive_id=self._archive_id,
                expected_request_nonce=self._nonce,
                expected_requested_at_utc=self._requested_at,
                signature=signature,
                assessed_at_utc=datetime.now(timezone.utc),
                max_response_age_seconds=(
                    self._max_response_age_seconds
                ),
            )

    def __copy__(self):
        raise TypeError(
            "REVOCATION_REQUEST_COPY_FORBIDDEN"
        )

    def __deepcopy__(self, memo):
        raise TypeError(
            "REVOCATION_REQUEST_COPY_FORBIDDEN"
        )

    def __reduce_ex__(self, protocol):
        raise TypeError(
            "REVOCATION_REQUEST_SERIALIZATION_FORBIDDEN"
        )
