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
