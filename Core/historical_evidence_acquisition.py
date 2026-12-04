"""Controlled intake of original historical evidence.

Acquisition integrity is not external source authentication.
This module performs no network or broker operations.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import re


class HistoricalAcquisitionError(ValueError):
    """Invalid or inconsistent acquisition input."""


_TOKEN = re.compile(r"[A-Za-z0-9_.:@-]{1,256}")
_SHA256 = re.compile(r"[0-9a-f]{64}")

_MAX_CONTENT_BYTES = 16 * 1024 * 1024


def _identity(value, field):
    if type(value) is not str or not _TOKEN.fullmatch(value):
        raise HistoricalAcquisitionError(
            f"ACQUISITION_{field}_INVALID"
        )
    return value


def _utc(value, field):
    if (
        type(value) is not datetime
        or value.tzinfo is not timezone.utc
    ):
        raise HistoricalAcquisitionError(
            f"ACQUISITION_{field}_INVALID"
        )
    return value


@dataclass(frozen=True, slots=True)
class AcquiredHistoricalContent:
    acquisition_id: str
    declared_source_id: str
    source_reference: str
    original_content: bytes
    original_content_sha256: str
    expected_content_sha256: str | None
    expected_digest_matched: bool
    acquired_at_utc: datetime
    assessed_at_utc: datetime

    @property
    def content_size(self):
        return len(self.original_content)

    @property
    def source_authenticated(self):
        return False

    @property
    def independent_acquisition_verified(self):
        return False

    @property
    def model_eligible(self):
        return False

    @property
    def execution_authorized(self):
        return False

    @property
    def promotion_authorized(self):
        return False

    @property
    def release_authorized(self):
        return False


def acquire_historical_content(
    *,
    acquisition_id,
    declared_source_id,
    source_reference,
    original_content,
    acquired_at_utc,
    assessed_at_utc,
    expected_content_sha256=None,
    max_content_bytes=_MAX_CONTENT_BYTES,
):
    """Validate supplied original bytes without trusting the source."""

    acquisition_id = _identity(
        acquisition_id, "ID"
    )

    declared_source_id = _identity(
        declared_source_id, "SOURCE_ID"
    )

    if (
        type(source_reference) is not str
        or not source_reference
        or len(source_reference) > 2048
        or source_reference != source_reference.strip()
        or any(
            ord(char) < 32 or ord(char) == 127
            for char in source_reference
        )
    ):
        raise HistoricalAcquisitionError(
            "ACQUISITION_SOURCE_REFERENCE_INVALID"
        )

    if (
        type(max_content_bytes) is not int
        or not 1 <= max_content_bytes <= _MAX_CONTENT_BYTES
    ):
        raise HistoricalAcquisitionError(
            "ACQUISITION_SIZE_LIMIT_INVALID"
        )

    if type(original_content) is not bytes:
        raise HistoricalAcquisitionError(
            "ACQUISITION_CONTENT_TYPE_INVALID"
        )

    if not original_content:
        raise HistoricalAcquisitionError(
            "ACQUISITION_CONTENT_EMPTY"
        )

    if len(original_content) > max_content_bytes:
        raise HistoricalAcquisitionError(
            "ACQUISITION_CONTENT_TOO_LARGE"
        )

    acquired = _utc(
        acquired_at_utc, "ACQUIRED_TIME"
    )

    assessed = _utc(
        assessed_at_utc, "ASSESSED_TIME"
    )

    if acquired > assessed:
        raise HistoricalAcquisitionError(
            "ACQUISITION_TIME_IN_FUTURE"
        )

    digest = hashlib.sha256(
        original_content
    ).hexdigest()

    if expected_content_sha256 is not None:
        if (
            type(expected_content_sha256) is not str
            or not _SHA256.fullmatch(expected_content_sha256)
        ):
            raise HistoricalAcquisitionError(
                "ACQUISITION_EXPECTED_DIGEST_INVALID"
            )

        if not hmac.compare_digest(
            digest, expected_content_sha256
        ):
            raise HistoricalAcquisitionError(
                "ACQUISITION_CONTENT_DIGEST_MISMATCH"
            )

    return AcquiredHistoricalContent(
        acquisition_id=acquisition_id,
        declared_source_id=declared_source_id,
        source_reference=source_reference,
        original_content=original_content,
        original_content_sha256=digest,
        expected_content_sha256=expected_content_sha256,
        expected_digest_matched=(
            expected_content_sha256 is not None
        ),
        acquired_at_utc=acquired,
        assessed_at_utc=assessed,
    )



def append_acquired_historical_observation(
    *,
    store,
    acquisition,
    canonical_symbol,
    broker_symbol,
    evidence_type,
    value,
    unit,
    valid_from_utc,
    valid_until_utc,
    currency=None,
    timeframe=None,
    from_currency=None,
    to_currency=None,
):
    """Append a declared observation without authenticating its meaning.

    Original bytes and their digest are revalidated at this boundary.
    The supplied observation is not proven to have been extracted from
    those bytes. It remains UNVERIFIED and cannot authorize trading.
    """

    from Database.economic_evidence_store import (
        EconomicEvidenceStore,
    )

    if type(store) is not EconomicEvidenceStore:
        raise HistoricalAcquisitionError(
            "ACQUISITION_STORE_INVALID"
        )

    if type(acquisition) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "ACQUISITION_RESULT_INVALID"
        )

    checked = acquire_historical_content(
        acquisition_id=acquisition.acquisition_id,
        declared_source_id=acquisition.declared_source_id,
        source_reference=acquisition.source_reference,
        original_content=acquisition.original_content,
        acquired_at_utc=acquisition.acquired_at_utc,
        assessed_at_utc=acquisition.assessed_at_utc,
        expected_content_sha256=(
            acquisition.expected_content_sha256
        ),
    )

    if (
        type(acquisition.original_content_sha256) is not str
        or not hmac.compare_digest(
            checked.original_content_sha256,
            acquisition.original_content_sha256,
        )
    ):
        raise HistoricalAcquisitionError(
            "ACQUISITION_RESULT_DIGEST_MISMATCH"
        )

    if (
        acquisition.expected_digest_matched
        is not checked.expected_digest_matched
    ):
        raise HistoricalAcquisitionError(
            "ACQUISITION_RESULT_DIGEST_STATUS_MISMATCH"
        )

    valid_from = _utc(
        valid_from_utc, "VALID_FROM"
    )

    valid_until = _utc(
        valid_until_utc, "VALID_UNTIL"
    )

    if valid_from > valid_until:
        raise HistoricalAcquisitionError(
            "ACQUISITION_VALIDITY_INTERVAL_INVALID"
        )

    if valid_until > checked.acquired_at_utc:
        raise HistoricalAcquisitionError(
            "ACQUISITION_HISTORICAL_PERIOD_IN_FUTURE"
        )

    return store.append(
        canonical_symbol=canonical_symbol,
        broker_symbol=broker_symbol,
        evidence_scope="HISTORICAL",
        evidence_type=evidence_type,
        value=value,
        unit=unit,
        currency=currency,
        source=checked.declared_source_id,
        source_reference=checked.source_reference,
        original_content_sha256=(
            checked.original_content_sha256
        ),
        acquired_at_utc=checked.acquired_at_utc,
        valid_from_utc=valid_from,
        valid_until_utc=valid_until,
        verification_status="UNVERIFIED",
        verified_at_utc=None,
        verified_by=None,
        timeframe=timeframe,
        from_currency=from_currency,
        to_currency=to_currency,
    )


def archive_acquired_historical_content(
    *,
    archive,
    acquisition,
):
    """Preserve original bytes after revalidating acquisition.

    Local preservation does not establish independent custody
    or source authentication.
    """
    from Database.historical_content_archive import (
        HistoricalContentArchive,
        HistoricalContentReceipt,
    )

    if type(archive) is not HistoricalContentArchive:
        raise HistoricalAcquisitionError(
            "ACQUISITION_ARCHIVE_INVALID"
        )

    if type(acquisition) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "ACQUISITION_RESULT_INVALID"
        )

    validated = acquire_historical_content(
        acquisition_id=acquisition.acquisition_id,
        declared_source_id=acquisition.declared_source_id,
        source_reference=acquisition.source_reference,
        original_content=acquisition.original_content,
        acquired_at_utc=acquisition.acquired_at_utc,
        assessed_at_utc=acquisition.assessed_at_utc,
        expected_content_sha256=(
            acquisition.expected_content_sha256
        ),
    )

    if validated != acquisition:
        raise HistoricalAcquisitionError(
            "ACQUISITION_ARCHIVE_RESULT_MISMATCH"
        )

    receipt = archive.store(
        validated.original_content,
        expected_content_sha256=(
            validated.original_content_sha256
        ),
    )

    if type(receipt) is not HistoricalContentReceipt:
        raise HistoricalAcquisitionError(
            "ACQUISITION_ARCHIVE_RECEIPT_INVALID"
        )

    if (
        receipt.content_sha256
        != validated.original_content_sha256
        or receipt.content_size
        != len(validated.original_content)
    ):
        raise HistoricalAcquisitionError(
            "ACQUISITION_ARCHIVE_RECEIPT_MISMATCH"
        )

    recovered = archive.retrieve(
        receipt.content_sha256
    )

    if recovered != validated.original_content:
        raise HistoricalAcquisitionError(
            "ACQUISITION_ARCHIVE_CONTENT_MISMATCH"
        )

    return receipt


def append_archived_historical_observation(
    *,
    archive,
    store,
    acquisition,
    canonical_symbol,
    broker_symbol,
    evidence_type,
    value,
    unit,
    valid_from_utc,
    valid_until_utc,
    currency=None,
    timeframe=None,
    from_currency=None,
    to_currency=None,
):
    """Archive original content before appending an observation.

    Archive publication and database append are separate
    operations. A rejected append may leave an unreferenced
    content object, which is intentionally not deleted.

    Economic interpretation remains unverified.
    """
    from Database.economic_evidence_store import (
        EconomicEvidenceStore,
    )

    if type(store) is not EconomicEvidenceStore:
        raise HistoricalAcquisitionError(
            "ACQUISITION_STORE_INVALID"
        )

    receipt = archive_acquired_historical_content(
        archive=archive,
        acquisition=acquisition,
    )

    observation = append_acquired_historical_observation(
        store=store,
        acquisition=acquisition,
        canonical_symbol=canonical_symbol,
        broker_symbol=broker_symbol,
        evidence_type=evidence_type,
        value=value,
        unit=unit,
        valid_from_utc=valid_from_utc,
        valid_until_utc=valid_until_utc,
        currency=currency,
        timeframe=timeframe,
        from_currency=from_currency,
        to_currency=to_currency,
    )

    return observation, receipt


# B45C22J1 - Controlled external acquisition boundary.

@dataclass(frozen=True, slots=True)
class ExternalHistoricalAcquisitionRequest:
    acquisition_id: str
    declared_source_id: str
    endpoint: str
    expected_content_sha256: str | None
    max_content_bytes: int
    timeout_seconds: int


@dataclass(frozen=True, slots=True)
class ExternalHistoricalAcquisitionResponse:
    endpoint: str
    status_code: int
    original_content: bytes


def validate_external_historical_request(
    request,
    *,
    approved_endpoints,
):
    """Validate a caller-supplied endpoint allowlist.

    An allowlist does not establish independent source
    authentication or legal counterparty approval.
    """
    from urllib.parse import urlsplit

    if type(request) is not ExternalHistoricalAcquisitionRequest:
        raise HistoricalAcquisitionError(
            "EXTERNAL_REQUEST_INVALID"
        )

    if (
        type(approved_endpoints) is not frozenset
        or not approved_endpoints
        or any(
            type(item) is not str
            for item in approved_endpoints
        )
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ENDPOINT_ALLOWLIST_INVALID"
        )

    for identity in (
        request.acquisition_id,
        request.declared_source_id,
    ):
        if (
            type(identity) is not str
            or not _TOKEN.fullmatch(identity)
        ):
            raise HistoricalAcquisitionError(
                "EXTERNAL_IDENTITY_INVALID"
            )

    endpoint = request.endpoint

    if (
        type(endpoint) is not str
        or not endpoint
        or len(endpoint) > 2048
        or any(
            ord(char) <= 32 or ord(char) >= 127
            for char in endpoint
        )
        or chr(92) in endpoint
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ENDPOINT_INVALID"
        )

    try:
        parsed = urlsplit(endpoint)
        port = parsed.port
    except ValueError as exc:
        raise HistoricalAcquisitionError(
            "EXTERNAL_ENDPOINT_INVALID"
        ) from exc

    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.fragment
        or parsed.query
        or "?" in endpoint
        or "#" in endpoint
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ENDPOINT_INVALID"
        )

    if endpoint not in approved_endpoints:
        raise HistoricalAcquisitionError(
            "EXTERNAL_ENDPOINT_NOT_APPROVED"
        )

    if (
        type(request.max_content_bytes) is not int
        or not 1 <= request.max_content_bytes <= _MAX_CONTENT_BYTES
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_CONTENT_LIMIT_INVALID"
        )

    if (
        type(request.timeout_seconds) is not int
        or not 1 <= request.timeout_seconds <= 60
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_TIMEOUT_INVALID"
        )

    digest = request.expected_content_sha256

    if digest is not None and (
        type(digest) is not str
        or not _SHA256.fullmatch(digest)
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_EXPECTED_DIGEST_INVALID"
        )

    return request


def acquire_external_historical_content(
    *,
    request,
    approved_endpoints,
    transport,
):
    """Acquire content through an explicitly supplied transport.

    The transport must enforce network-level restrictions,
    bounded streaming, TLS verification and timeouts.

    This boundary performs no network operation itself.
    Returned endpoint metadata is a declaration, not proof
    of the actual network route or source identity.
    """
    validated = validate_external_historical_request(
        request,
        approved_endpoints=approved_endpoints,
    )

    if not callable(transport):
        raise HistoricalAcquisitionError(
            "EXTERNAL_TRANSPORT_INVALID"
        )

    started_at = datetime.now(timezone.utc)

    try:
        response = transport(validated)
    except Exception as exc:
        raise HistoricalAcquisitionError(
            "EXTERNAL_TRANSPORT_FAILURE"
        ) from exc

    acquired_at = datetime.now(timezone.utc)

    if acquired_at < started_at:
        raise HistoricalAcquisitionError(
            "EXTERNAL_CLOCK_REGRESSION"
        )

    if (
        acquired_at - started_at
    ).total_seconds() > validated.timeout_seconds:
        raise HistoricalAcquisitionError(
            "EXTERNAL_RESPONSE_TIMEOUT"
        )

    if type(response) is not ExternalHistoricalAcquisitionResponse:
        raise HistoricalAcquisitionError(
            "EXTERNAL_RESPONSE_INVALID"
        )

    if (
        type(response.endpoint) is not str
        or response.endpoint != validated.endpoint
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_RESPONSE_ENDPOINT_MISMATCH"
        )

    if (
        type(response.status_code) is not int
        or response.status_code != 200
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_RESPONSE_STATUS_INVALID"
        )

    return acquire_historical_content(
        acquisition_id=validated.acquisition_id,
        declared_source_id=validated.declared_source_id,
        source_reference=validated.endpoint,
        original_content=response.original_content,
        acquired_at_utc=acquired_at,
        assessed_at_utc=datetime.now(timezone.utc),
        expected_content_sha256=(
            validated.expected_content_sha256
        ),
        max_content_bytes=validated.max_content_bytes,
    )


# B45C22K1 - Protected HTTPS transport.

def _external_remaining_time(deadline):
    import time

    remaining = deadline - time.monotonic()

    if remaining <= 0:
        raise HistoricalAcquisitionError(
            "HTTPS_TRANSPORT_DEADLINE_EXCEEDED"
        )

    return remaining


def _resolve_external_public_addresses(hostname):
    import ipaddress
    import socket

    try:
        results = socket.getaddrinfo(
            hostname,
            443,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
            proto=socket.IPPROTO_TCP,
        )
    except OSError as exc:
        raise HistoricalAcquisitionError(
            "HTTPS_DNS_RESOLUTION_FAILED"
        ) from exc

    if not results:
        raise HistoricalAcquisitionError(
            "HTTPS_DNS_EMPTY_RESPONSE"
        )

    addresses = []

    for family, _, _, _, sockaddr in results:
        if family not in (
            socket.AF_INET,
            socket.AF_INET6,
        ):
            raise HistoricalAcquisitionError(
                "HTTPS_ADDRESS_FAMILY_INVALID"
            )

        try:
            address = ipaddress.ip_address(
                sockaddr[0]
            )
        except ValueError as exc:
            raise HistoricalAcquisitionError(
                "HTTPS_ADDRESS_INVALID"
            ) from exc

        if (
            not address.is_global
            or address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
            or getattr(address, "scope_id", None)
            or getattr(address, "ipv4_mapped", None)
            is not None
            or getattr(address, "sixtofour", None)
            is not None
            or getattr(address, "teredo", None)
            is not None
        ):
            raise HistoricalAcquisitionError(
                "HTTPS_NONPUBLIC_ADDRESS_REJECTED"
            )

        item = (family, sockaddr)

        if item not in addresses:
            addresses.append(item)

    return tuple(addresses)


class ProtectedHistoricalHTTPSTransport:
    """Direct HTTPS GET transport with bounded content.

    No proxy, redirects, cookies or credentials.
    DNS results are checked before connecting.
    TLS hostname verification uses the original hostname.

    This does not establish independent legal identity,
    historical authenticity or independent custody.
    """

    def __init__(self, *, approved_endpoints):
        if (
            type(approved_endpoints) is not frozenset
            or not approved_endpoints
            or any(
                type(item) is not str
                for item in approved_endpoints
            )
        ):
            raise HistoricalAcquisitionError(
                "EXTERNAL_ENDPOINT_ALLOWLIST_INVALID"
            )

        self._approved_endpoints = approved_endpoints

    def __call__(self, request):
        import http.client
        import ipaddress
        import socket
        import ssl
        import time

        from urllib.parse import urlsplit

        validated = validate_external_historical_request(
            request,
            approved_endpoints=self._approved_endpoints,
        )

        deadline = (
            time.monotonic()
            + validated.timeout_seconds
        )

        parsed = urlsplit(validated.endpoint)
        hostname = parsed.hostname

        # Restrict the initial transport to DNS hostnames.
        # Literal IP endpoints require a separate policy.
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            pass
        else:
            raise HistoricalAcquisitionError(
                "HTTPS_LITERAL_IP_REJECTED"
            )

        labels = hostname.split(".")

        if (
            len(hostname) > 253
            or len(labels) < 2
            or any(
                not label
                or len(label) > 63
                or label.startswith("-")
                or label.endswith("-")
                or not re.fullmatch(
                    r"[a-z0-9-]+", label
                )
                for label in labels
            )
            or labels[-1].isdigit()
        ):
            raise HistoricalAcquisitionError(
                "HTTPS_HOSTNAME_INVALID"
            )

        addresses = (
            _resolve_external_public_addresses(
                hostname
            )
        )

        _external_remaining_time(deadline)

        context = ssl.create_default_context()

        context.minimum_version = (
            ssl.TLSVersion.TLSv1_2
        )

        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED

        raw_socket = None
        tls_socket = None
        connection = None
        response = None

        try:
            # One checked address, no implicit retry.
            family, sockaddr = addresses[0]

            raw_socket = socket.socket(
                family,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
            )

            raw_socket.settimeout(
                _external_remaining_time(deadline)
            )

            raw_socket.connect(sockaddr)

            expected_ip = ipaddress.ip_address(
                sockaddr[0]
            )

            actual_ip = ipaddress.ip_address(
                raw_socket.getpeername()[0]
            )

            if actual_ip != expected_ip:
                raise HistoricalAcquisitionError(
                    "HTTPS_PEER_ADDRESS_MISMATCH"
                )

            raw_socket.settimeout(
                _external_remaining_time(deadline)
            )

            tls_socket = context.wrap_socket(
                raw_socket,
                server_hostname=hostname,
            )

            raw_socket = None

            tls_socket.settimeout(
                _external_remaining_time(deadline)
            )

            connection = http.client.HTTPSConnection(
                hostname,
                port=443,
                timeout=_external_remaining_time(
                    deadline
                ),
                context=context,
            )

            # Reuse the already validated TLS socket.
            # Do not resolve the hostname again.
            connection.sock = tls_socket
            connection.auto_open = False

            path = parsed.path or "/"

            connection.request(
                "GET",
                path,
                headers={
                    "Host": hostname,
                    "Accept": "application/octet-stream, */*",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                    "User-Agent": "PhoenixAI-HistoricalEvidence/1",
                },
            )

            tls_socket.settimeout(
                _external_remaining_time(deadline)
            )

            response = connection.getresponse()

            _external_remaining_time(deadline)

            if response.status != 200:
                raise HistoricalAcquisitionError(
                    "HTTPS_RESPONSE_STATUS_REJECTED"
                )

            encoding = response.getheader(
                "Content-Encoding"
            )

            if (
                encoding is not None
                and encoding.strip().lower()
                != "identity"
            ):
                raise HistoricalAcquisitionError(
                    "HTTPS_CONTENT_ENCODING_REJECTED"
                )

            # Initially require unambiguous response framing.
            if response.getheader(
                "Transfer-Encoding"
            ) is not None:
                raise HistoricalAcquisitionError(
                    "HTTPS_TRANSFER_ENCODING_REJECTED"
                )

            lengths = [
                value
                for name, value in response.getheaders()
                if name.lower() == "content-length"
            ]

            if len(lengths) != 1:
                raise HistoricalAcquisitionError(
                    "HTTPS_CONTENT_LENGTH_REQUIRED"
                )

            declared_length = lengths[0].strip()

            if (
                len(declared_length) > 10
                or not re.fullmatch(
                    r"[0-9]+", declared_length
                )
            ):
                raise HistoricalAcquisitionError(
                    "HTTPS_CONTENT_LENGTH_INVALID"
                )

            declared_length = int(declared_length)

            if not (
                1 <= declared_length
                <= validated.max_content_bytes
            ):
                raise HistoricalAcquisitionError(
                    "HTTPS_CONTENT_LENGTH_LIMIT"
                )

            content = bytearray()

            while len(content) < declared_length:
                tls_socket.settimeout(
                    _external_remaining_time(deadline)
                )

                remaining = (
                    declared_length - len(content)
                )

                chunk = response.read1(
                    min(65536, remaining)
                )

                if not chunk:
                    raise HistoricalAcquisitionError(
                        "HTTPS_CONTENT_TRUNCATED"
                    )

                if len(chunk) > remaining:
                    raise HistoricalAcquisitionError(
                        "HTTPS_CONTENT_LIMIT_EXCEEDED"
                    )

                content.extend(chunk)

                _external_remaining_time(deadline)

            if len(content) != declared_length:
                raise HistoricalAcquisitionError(
                    "HTTPS_CONTENT_LENGTH_MISMATCH"
                )

            _external_remaining_time(deadline)

            return ExternalHistoricalAcquisitionResponse(
                endpoint=validated.endpoint,
                status_code=200,
                original_content=bytes(content),
            )

        except HistoricalAcquisitionError:
            raise

        except (
            OSError,
            ssl.SSLError,
            http.client.HTTPException,
        ) as exc:
            raise HistoricalAcquisitionError(
                "HTTPS_TRANSPORT_FAILURE"
            ) from exc

        finally:
            if response is not None:
                response.close()

            if connection is not None:
                connection.close()

            if tls_socket is not None:
                tls_socket.close()

            if raw_socket is not None:
                raw_socket.close()


# B45C22L1 - Isolated HTTPS transport supervision.

def _isolated_https_worker():
    """Execute only the protected read-only HTTPS transport."""
    import json
    import sys

    try:
        # B45C22P1 - Enforce worker input size.
        encoded_request = sys.stdin.buffer.read(32769)
        if not 1 <= len(encoded_request) <= 32768:
            return 1
        payload = json.loads(encoded_request)

        if type(payload) is not dict:
            raise HistoricalAcquisitionError(
                "HTTPS_WORKER_REQUEST_INVALID"
            )

        request = ExternalHistoricalAcquisitionRequest(
            **payload
        )

        transport = ProtectedHistoricalHTTPSTransport(
            approved_endpoints=frozenset({
                request.endpoint
            }),
        )

        response = transport(request)

        if (
            type(response)
            is not ExternalHistoricalAcquisitionResponse
            or response.endpoint != request.endpoint
            or response.status_code != 200
            or type(response.original_content) is not bytes
            or not 1 <= len(response.original_content)
            <= request.max_content_bytes
        ):
            raise HistoricalAcquisitionError(
                "HTTPS_WORKER_RESPONSE_INVALID"
            )

        sys.stdout.buffer.write(
            response.original_content
        )

        sys.stdout.buffer.flush()

        return 0

    except Exception:
        # Never return remote content, credentials,
        # exception details or tracebacks on failure.
        return 1


class SupervisedHistoricalHTTPSTransport:
    """Supervise the protected HTTPS transport in a child process.

    The parent validates the endpoint before starting the child.
    A timed-out child is killed and its response is discarded.

    Process creation and OS cleanup are not guaranteed to have
    a strict wall-clock upper bound on every operating system.
    """

    def __init__(self, *, approved_endpoints):
        if (
            type(approved_endpoints) is not frozenset
            or not approved_endpoints
            or any(
                type(item) is not str
                for item in approved_endpoints
            )
        ):
            raise HistoricalAcquisitionError(
                "EXTERNAL_ENDPOINT_ALLOWLIST_INVALID"
            )

        self._approved_endpoints = approved_endpoints

    def __call__(self, request):
        import json
        import os
        import subprocess
        import sys
        import tempfile
        import time

        from pathlib import Path

        validated = validate_external_historical_request(
            request,
            approved_endpoints=self._approved_endpoints,
        )

        deadline = (
            time.monotonic()
            + validated.timeout_seconds
        )

        payload = {
            "acquisition_id": validated.acquisition_id,
            "declared_source_id": (
                validated.declared_source_id
            ),
            "endpoint": validated.endpoint,
            "expected_content_sha256": (
                validated.expected_content_sha256
            ),
            "max_content_bytes": (
                validated.max_content_bytes
            ),
            "timeout_seconds": (
                validated.timeout_seconds
            ),
        }

        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")

        if len(encoded) > 32768:
            raise HistoricalAcquisitionError(
                "HTTPS_SUPERVISOR_REQUEST_LIMIT"
            )

        project_root = (
            Path(__file__).resolve().parents[1]
        )

        worker_code = (
            "import sys; "
            "sys.path.insert(0, sys.argv[1]); "
            "from Core.historical_evidence_acquisition "
            "import _isolated_https_worker; "
            "raise SystemExit(_isolated_https_worker())"
        )

        command = [
            sys.executable,
            "-I",
            "-B",
            "-c",
            worker_code,
            str(project_root),
        ]

        # Preserve only essential OS environment variables.
        # Do not inherit application credentials or proxies.
        allowed_environment = {
            "SYSTEMROOT",
            "WINDIR",
            "SYSTEMDRIVE",
            "TEMP",
            "TMP",
        }

        environment = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in allowed_environment
        }

        process = None
        response_file = None

        try:
            _external_remaining_time(deadline)

            response_file = tempfile.TemporaryFile(
                mode="w+b"
            )

            _external_remaining_time(deadline)

            process = subprocess.Popen(
                command,
                cwd=str(project_root),
                env=environment,
                stdin=subprocess.PIPE,
                stdout=response_file,
                stderr=subprocess.DEVNULL,
                shell=False,
                close_fds=True,
            )

            process.communicate(
                input=encoded,
                timeout=_external_remaining_time(
                    deadline
                ),
            )

            _external_remaining_time(deadline)

            if process.returncode != 0:
                raise HistoricalAcquisitionError(
                    "HTTPS_SUPERVISOR_WORKER_FAILED"
                )

            response_file.seek(0, os.SEEK_END)

            response_size = response_file.tell()

            if not (
                1 <= response_size
                <= validated.max_content_bytes
            ):
                raise HistoricalAcquisitionError(
                    "HTTPS_SUPERVISOR_CONTENT_INVALID"
                )

            _external_remaining_time(deadline)

            response_file.seek(0)

            output = response_file.read(
                validated.max_content_bytes + 1
            )

            _external_remaining_time(deadline)

            if len(output) != response_size:
                raise HistoricalAcquisitionError(
                    "HTTPS_SUPERVISOR_CONTENT_INCOMPLETE"
                )

            if (
                type(output) is not bytes
                or not 1 <= len(output)
                <= validated.max_content_bytes
            ):
                raise HistoricalAcquisitionError(
                    "HTTPS_SUPERVISOR_CONTENT_INVALID"
                )

            # Reuse the existing digest validation.
            acquired_at = datetime.now(timezone.utc)

            checked = acquire_historical_content(
                acquisition_id=validated.acquisition_id,
                declared_source_id=(
                    validated.declared_source_id
                ),
                source_reference=validated.endpoint,
                original_content=output,
                acquired_at_utc=acquired_at,
                assessed_at_utc=datetime.now(
                    timezone.utc
                ),
                expected_content_sha256=(
                    validated.expected_content_sha256
                ),
                max_content_bytes=(
                    validated.max_content_bytes
                ),
            )

            _external_remaining_time(deadline)

            return ExternalHistoricalAcquisitionResponse(
                endpoint=validated.endpoint,
                status_code=200,
                original_content=checked.original_content,
            )

        except subprocess.TimeoutExpired as exc:
            raise HistoricalAcquisitionError(
                "HTTPS_SUPERVISOR_TIMEOUT"
            ) from exc

        except OSError as exc:
            raise HistoricalAcquisitionError(
                "HTTPS_SUPERVISOR_PROCESS_FAILURE"
            ) from exc

        finally:
            cleanup_error = None

            try:
                if process is not None:
                    try:
                        if process.poll() is None:
                            try:
                                process.kill()
                            except ProcessLookupError:
                                pass

                            process.wait(timeout=2)

                    except Exception as exc:
                        cleanup_error = exc

                    finally:
                        for channel_name in ("stdin", "stdout"):
                            try:
                                channel = getattr(
                                    process, channel_name
                                )

                                if channel is not None:
                                    channel.close()

                            except Exception as exc:
                                if cleanup_error is None:
                                    cleanup_error = exc

            finally:
                if response_file is not None:
                    try:
                        response_file.close()

                    except Exception as exc:
                        if cleanup_error is None:
                            cleanup_error = exc

            if cleanup_error is not None:
                raise HistoricalAcquisitionError(
                    "HTTPS_SUPERVISOR_CLEANUP_FAILED"
                ) from cleanup_error



# B45C24B1 - External authority document acquisition.

def acquire_external_authority_document(
    *,
    request,
    approved_endpoints,
    registry,
    authority_id,
    authority_key_id,
):
    """Acquire and reconcile an external authority key document.

    Uses the existing supervised HTTPS transport.
    Matching a declared root does not independently establish
    legal identity, key ownership or source authenticity.
    """
    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityRegistry,
        canonical_historical_authority_key_document,
    )

    if type(registry) is not HistoricalAuthorityRegistry:
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_REGISTRY_INVALID"
        )

    validated = validate_external_historical_request(
        request,
        approved_endpoints=approved_endpoints,
    )

    authority_id = _identity(
        authority_id, "AUTHORITY_ID"
    )

    authority_key_id = _identity(
        authority_key_id, "AUTHORITY_KEY_ID"
    )

    if validated.declared_source_id != authority_id:
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_SOURCE_MISMATCH"
        )

    assessed_at = datetime.now(timezone.utc)

    resolution = registry.resolve(
        authority_id=authority_id,
        key_id=authority_key_id,
        assessed_at_utc=assessed_at,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_ROOT_UNAVAILABLE"
        )

    authority_root = resolution["root"]

    expected_document = (
        canonical_historical_authority_key_document(
            authority_root
        )
    )

    expected_digest = hashlib.sha256(
        expected_document
    ).hexdigest()

    if validated.expected_content_sha256 is None:
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_DIGEST_REQUIRED"
        )

    if not hmac.compare_digest(
        validated.expected_content_sha256,
        expected_digest,
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_EXPECTED_DIGEST_MISMATCH"
        )

    if validated.max_content_bytes > 65536:
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_DOCUMENT_LIMIT"
        )

    transport = SupervisedHistoricalHTTPSTransport(
        approved_endpoints=approved_endpoints,
    )

    acquired = acquire_external_historical_content(
        request=validated,
        approved_endpoints=approved_endpoints,
        transport=transport,
    )

    if acquired.acquired_at_utc < assessed_at:
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_CLOCK_REGRESSION"
        )

    current_resolution = registry.resolve(
        authority_id=authority_id,
        key_id=authority_key_id,
        assessed_at_utc=acquired.assessed_at_utc,
    )

    if (
        current_resolution["status"]
        != "DECLARED_ROOT_MATCH"
        or current_resolution["root"] != authority_root
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_ROOT_CHANGED"
        )

    if not hmac.compare_digest(
        acquired.original_content,
        expected_document,
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_AUTHORITY_DOCUMENT_MISMATCH"
        )

    return acquired



# B45C24C1 - External authority provenance integration.

def acquire_external_authority_provenance(
    *,
    request,
    approved_endpoints,
    registry,
    authority_id,
    authority_key_id,
    acquisition_reference,
    provider_id,
    channel_id,
):
    """Acquire and reconcile declared authority provenance.

    Returns the original acquisition, existing authority
    provenance contract and preliminary assessment.

    Provider and channel identities remain declarations.
    No independent source authentication is established.
    """
    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityRegistry,
        HistoricalAuthorityAcquisition,
        canonical_historical_authority_acquisition,
        canonical_historical_authority_key_document,
        assess_historical_authority_acquisition,
    )

    if type(registry) is not HistoricalAuthorityRegistry:
        raise HistoricalAcquisitionError(
            "EXTERNAL_PROVENANCE_REGISTRY_INVALID"
        )

    validated = validate_external_historical_request(
        request,
        approved_endpoints=approved_endpoints,
    )

    checked_at = datetime.now(timezone.utc)

    resolution = registry.resolve(
        authority_id=authority_id,
        key_id=authority_key_id,
        assessed_at_utc=checked_at,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise HistoricalAcquisitionError(
            "EXTERNAL_PROVENANCE_ROOT_UNAVAILABLE"
        )

    authority_root = resolution["root"]

    if (
        acquisition_reference
        != authority_root.acquisition_reference
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_PROVENANCE_REFERENCE_MISMATCH"
        )

    expected_document = (
        canonical_historical_authority_key_document(
            authority_root
        )
    )

    expected_digest = hashlib.sha256(
        expected_document
    ).hexdigest()

    preliminary = HistoricalAuthorityAcquisition(
        acquisition_id=validated.acquisition_id,
        authority_id=authority_id,
        authority_key_id=authority_key_id,
        authority_key_fingerprint=(
            authority_root.fingerprint
        ),
        acquisition_reference=acquisition_reference,
        origin="EXTERNAL_DECLARATION",
        provider_id=provider_id,
        channel_id=channel_id,
        document_sha256=expected_digest,
        acquired_at_utc=checked_at,
    )

    # Reject malformed provenance before network access.
    canonical_historical_authority_acquisition(
        preliminary
    )

    acquired = acquire_external_authority_document(
        request=validated,
        approved_endpoints=approved_endpoints,
        registry=registry,
        authority_id=authority_id,
        authority_key_id=authority_key_id,
    )

    if type(acquired) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "EXTERNAL_PROVENANCE_RESULT_INVALID"
        )

    checked = acquire_historical_content(
        acquisition_id=acquired.acquisition_id,
        declared_source_id=acquired.declared_source_id,
        source_reference=acquired.source_reference,
        original_content=acquired.original_content,
        acquired_at_utc=acquired.acquired_at_utc,
        assessed_at_utc=acquired.assessed_at_utc,
        expected_content_sha256=expected_digest,
        max_content_bytes=validated.max_content_bytes,
    )

    if (
        checked != acquired
        or checked.acquisition_id
        != validated.acquisition_id
        or checked.declared_source_id != authority_id
        or checked.source_reference != validated.endpoint
        or checked.acquired_at_utc < checked_at
        or checked.original_content != expected_document
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_PROVENANCE_ACQUISITION_MISMATCH"
        )

    provenance = HistoricalAuthorityAcquisition(
        acquisition_id=checked.acquisition_id,
        authority_id=authority_id,
        authority_key_id=authority_key_id,
        authority_key_fingerprint=(
            authority_root.fingerprint
        ),
        acquisition_reference=acquisition_reference,
        origin="EXTERNAL_DECLARATION",
        provider_id=provider_id,
        channel_id=channel_id,
        document_sha256=(
            checked.original_content_sha256
        ),
        acquired_at_utc=checked.acquired_at_utc,
    )

    assessment = assess_historical_authority_acquisition(
        provenance,
        registry=registry,
        original_content=checked.original_content,
        assessed_at_utc=checked.assessed_at_utc,
    )

    if assessment["status"] != (
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_PROVENANCE_ASSESSMENT_INVALID"
        )

    for field in (
        "external_provider_authenticated",
        "external_channel_authenticated",
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_revocation_status_verified",
        "trusted_signing_time_verified",
        "independent_custody_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        if assessment.get(field) is not False:
            raise HistoricalAcquisitionError(
                "EXTERNAL_PROVENANCE_UNAUTHORIZED_STATE"
            )

    return checked, provenance, assessment



# B45C24D1 - Historical authority provenance V3 bridge.

def prepare_external_authority_v3_inputs(
    *,
    acquired,
    provenance,
    assessment,
    authority_registry,
    authority_attestation,
    assessed_at_utc,
):
    """Prepare existing V3 authority inputs without network access.

    Revalidates declared provenance and chronology.
    Does not authenticate an independent external authority
    or authorize economic evidence for operational use.
    """
    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityRegistry,
        HistoricalAuthorityAcquisition,
        HistoricalAuthorityAttestation,
        assess_historical_authority_acquisition,
    )

    if type(acquired) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_ACQUISITION_INVALID"
        )

    if type(provenance) is not HistoricalAuthorityAcquisition:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_PROVENANCE_INVALID"
        )

    if type(assessment) is not dict:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_ASSESSMENT_INVALID"
        )

    if type(authority_registry) is not HistoricalAuthorityRegistry:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_REGISTRY_INVALID"
        )

    if type(authority_attestation) is not HistoricalAuthorityAttestation:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_ATTESTATION_INVALID"
        )

    checked = acquire_historical_content(
        acquisition_id=acquired.acquisition_id,
        declared_source_id=acquired.declared_source_id,
        source_reference=acquired.source_reference,
        original_content=acquired.original_content,
        acquired_at_utc=acquired.acquired_at_utc,
        assessed_at_utc=acquired.assessed_at_utc,
        expected_content_sha256=(
            acquired.expected_content_sha256
        ),
        max_content_bytes=65536,
    )

    if checked != acquired:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_ACQUISITION_REVALIDATION_FAILED"
        )

    if (
        checked.expected_digest_matched is not True
        or checked.expected_content_sha256 is None
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_EXPECTED_DIGEST_REQUIRED"
        )

    if (
        provenance.origin != "EXTERNAL_DECLARATION"
        or provenance.acquisition_id
        != checked.acquisition_id
        or provenance.authority_id
        != checked.declared_source_id
        or provenance.document_sha256
        != checked.original_content_sha256
        or provenance.acquired_at_utc
        != checked.acquired_at_utc
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_PROVENANCE_BINDING_MISMATCH"
        )

    previous = assess_historical_authority_acquisition(
        provenance,
        registry=authority_registry,
        original_content=checked.original_content,
        assessed_at_utc=checked.assessed_at_utc,
    )

    if assessment != previous:
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_ASSESSMENT_MISMATCH"
        )

    if (
        provenance.authority_id
        != authority_attestation.authority_id
        or provenance.authority_key_id
        != authority_attestation.authority_key_id
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_ATTESTATION_AUTHORITY_MISMATCH"
        )

    issued_at = authority_attestation.issued_at_utc

    if (
        type(issued_at) is not datetime
        or issued_at.tzinfo is not timezone.utc
        or type(assessed_at_utc) is not datetime
        or assessed_at_utc.tzinfo is not timezone.utc
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_TIME_INVALID"
        )

    if (
        checked.acquired_at_utc > issued_at
        or checked.assessed_at_utc > assessed_at_utc
        or issued_at > assessed_at_utc
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_V3_CHRONOLOGY_INVALID"
        )

    current = assess_historical_authority_acquisition(
        provenance,
        registry=authority_registry,
        original_content=checked.original_content,
        assessed_at_utc=assessed_at_utc,
    )

    for result in (previous, current):

        if result.get("status") != (
            "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
        ):
            raise HistoricalAcquisitionError(
                "EXTERNAL_V3_PROVENANCE_NOT_RECONCILED"
            )

        for field in (
            "external_provider_authenticated",
            "external_channel_authenticated",
            "independent_acquisition_verified",
            "independent_authority_verified",
            "independent_revocation_status_verified",
            "trusted_signing_time_verified",
            "independent_custody_verified",
            "source_authenticated",
            "model_eligible",
            "execution_authorized",
            "promotion_authorized",
            "release_authorized",
        ):
            if result.get(field) is not False:
                raise HistoricalAcquisitionError(
                    "EXTERNAL_V3_UNAUTHORIZED_STATE"
                )

    return {
        "authority_acquisition": provenance,
        "authority_key_document": checked.original_content,
    }



# B45C24E1 - Integrated external authority economic V3.

def assess_external_authority_economic_evidence_v3(
    record,
    *,
    acquired,
    provenance,
    assessment,
    authority_registry,
    authority_attestation,
    assessed_at_utc,
    **verification_inputs,
):
    """Run existing economic V3 with reconciled authority inputs.

    This offline integration preserves preliminary trust status.
    It cannot independently authenticate an external authority
    or authorize trading, promotion or release.
    """
    from Core.economic_evidence_verifier import (
        assess_integrated_historical_economic_evidence_v3,
    )

    import json

    reserved = frozenset({
        "record",
        "authority_acquisition",
        "authority_key_document",
        "authority_registry",
        "authority_attestation",
        "assessed_at_utc",
    })

    if reserved.intersection(verification_inputs):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ECONOMIC_V3_RESERVED_INPUT"
        )

    authority_inputs = prepare_external_authority_v3_inputs(
        acquired=acquired,
        provenance=provenance,
        assessment=assessment,
        authority_registry=authority_registry,
        authority_attestation=authority_attestation,
        assessed_at_utc=assessed_at_utc,
    )

    result = (
        assess_integrated_historical_economic_evidence_v3(
            record,
            authority_registry=authority_registry,
            authority_attestation=authority_attestation,
            assessed_at_utc=assessed_at_utc,
            **authority_inputs,
            **verification_inputs,
        )
    )

    if type(result) is not dict:
        raise HistoricalAcquisitionError(
            "EXTERNAL_ECONOMIC_V3_RESULT_INVALID"
        )

    if result.get("protocol") != (
        "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V3"
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ECONOMIC_V3_PROTOCOL_INVALID"
        )

    if result.get("status") != (
        "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ECONOMIC_V3_STATUS_INVALID"
        )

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
        if result.get(field) is not False:
            raise HistoricalAcquisitionError(
                "EXTERNAL_ECONOMIC_V3_UNAUTHORIZED_STATE"
            )

    for field in (
        "independent_checkpoint_current_verified",
    ):
        if field in result and result[field] is not False:
            raise HistoricalAcquisitionError(
                "EXTERNAL_ECONOMIC_V3_UNAUTHORIZED_STATE"
            )

    unsigned = dict(result)

    claimed_digest = unsigned.pop(
        "assessment_sha256", None
    )

    if (
        type(claimed_digest) is not str
        or len(claimed_digest) != 64
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ECONOMIC_V3_DIGEST_INVALID"
        )

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    computed_digest = hashlib.sha256(
        encoded
    ).hexdigest()

    if not hmac.compare_digest(
        claimed_digest,
        computed_digest,
    ):
        raise HistoricalAcquisitionError(
            "EXTERNAL_ECONOMIC_V3_DIGEST_MISMATCH"
        )

    return result



# B45C25A - Declared authority acquisition binding.

@dataclass(frozen=True, slots=True)
class HistoricalAuthorityEndpointBinding:

    binding_id: str
    authority_id: str
    authority_key_id: str
    authority_key_fingerprint: str
    endpoint: str
    provider_id: str
    channel_id: str
    acquisition_reference: str
    valid_from_utc: datetime
    valid_until_utc: datetime

    @property
    def independent_authority_verified(self):
        return False

    @property
    def external_provider_authenticated(self):
        return False

    @property
    def external_channel_authenticated(self):
        return False

    @property
    def source_authenticated(self):
        return False

    @property
    def model_eligible(self):
        return False

    @property
    def execution_authorized(self):
        return False

    @property
    def promotion_authorized(self):
        return False

    @property
    def release_authorized(self):
        return False


def assess_historical_authority_endpoint_binding(
    binding,
    *,
    request,
    registry,
    provider_id,
    channel_id,
    acquisition_reference,
    assessed_at_utc,
):

    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityRegistry,
    )

    import json
    import re

    if type(binding) is not HistoricalAuthorityEndpointBinding:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_BINDING_INVALID"
        )

    if type(registry) is not HistoricalAuthorityRegistry:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_REGISTRY_INVALID"
        )

    for field in (
        "binding_id",
        "authority_id",
        "authority_key_id",
        "provider_id",
        "channel_id",
        "acquisition_reference",
    ):
        _identity(
            getattr(binding, field),
            field.upper(),
        )

    fingerprint = binding.authority_key_fingerprint

    if (
        type(fingerprint) is not str
        or re.fullmatch(
            r"[0-9a-f]{64}", fingerprint
        ) is None
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_FINGERPRINT_INVALID"
        )

    assessed = _utc(
        assessed_at_utc,
        "ASSESSED_AT",
    )

    valid_from = _utc(
        binding.valid_from_utc,
        "VALID_FROM",
    )

    valid_until = _utc(
        binding.valid_until_utc,
        "VALID_UNTIL",
    )

    if valid_from >= valid_until:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_VALIDITY_INVALID"
        )

    if not valid_from <= assessed <= valid_until:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_BINDING_EXPIRED"
        )

    if type(binding.endpoint) is not str:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_INVALID"
        )

    validated = validate_external_historical_request(
        request,
        approved_endpoints=frozenset({
            binding.endpoint,
        }),
    )

    if validated.endpoint != binding.endpoint:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_MISMATCH"
        )

    if validated.declared_source_id != binding.authority_id:
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_SOURCE_MISMATCH"
        )

    for supplied, expected, reason in (
        (
            provider_id,
            binding.provider_id,
            "AUTHORITY_ENDPOINT_PROVIDER_MISMATCH",
        ),
        (
            channel_id,
            binding.channel_id,
            "AUTHORITY_ENDPOINT_CHANNEL_MISMATCH",
        ),
        (
            acquisition_reference,
            binding.acquisition_reference,
            "AUTHORITY_ENDPOINT_REFERENCE_MISMATCH",
        ),
    ):
        if type(supplied) is not str or supplied != expected:
            raise HistoricalAcquisitionError(reason)

    resolution = registry.resolve(
        authority_id=binding.authority_id,
        key_id=binding.authority_key_id,
        assessed_at_utc=assessed,
    )

    if resolution["status"] != "DECLARED_ROOT_MATCH":
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_ROOT_UNAVAILABLE"
        )

    authority_root = resolution["root"]

    if not hmac.compare_digest(
        authority_root.fingerprint,
        fingerprint,
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_KEY_MISMATCH"
        )

    if (
        authority_root.acquisition_reference
        != binding.acquisition_reference
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_ENDPOINT_ROOT_REFERENCE_MISMATCH"
        )

    result = {
        "protocol":
            "PHX_HISTORICAL_AUTHORITY_ENDPOINT_BINDING_V1",
        "status":
            "PRELIMINARY_DECLARED_ENDPOINT_BINDING_RECONCILED",
        "binding_id": binding.binding_id,
        "authority_id": binding.authority_id,
        "authority_key_id": binding.authority_key_id,
        "authority_key_fingerprint": fingerprint,
        "endpoint": binding.endpoint,
        "provider_id": binding.provider_id,
        "channel_id": binding.channel_id,
        "acquisition_reference": binding.acquisition_reference,
        "acquisition_id": validated.acquisition_id,
        "expected_content_sha256":
            validated.expected_content_sha256,
        "valid_from_utc":
            valid_from.isoformat(timespec="microseconds"),
        "valid_until_utc":
            valid_until.isoformat(timespec="microseconds"),
        "assessed_at_utc":
            assessed.isoformat(timespec="microseconds"),
        "declared_endpoint_binding_reconciled": True,
        "independent_authority_verified": False,
        "independent_key_pin_verified": False,
        "external_provider_authenticated": False,
        "external_channel_authenticated": False,
        "independent_acquisition_verified": False,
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
        hashlib.sha256(encoded).hexdigest()
    )

    return result



# B45C25C1 - Bound external authority acquisition.

def acquire_bound_external_authority_provenance(
    *,
    binding,
    request,
    registry,
    provider_id,
    channel_id,
    acquisition_reference,
):

    started_at = datetime.now(timezone.utc)

    before = assess_historical_authority_endpoint_binding(
        binding,
        request=request,
        registry=registry,
        provider_id=provider_id,
        channel_id=channel_id,
        acquisition_reference=acquisition_reference,
        assessed_at_utc=started_at,
    )

    acquired, provenance, assessment = (
        acquire_external_authority_provenance(
            request=request,
            approved_endpoints=frozenset({
                binding.endpoint,
            }),
            registry=registry,
            authority_id=binding.authority_id,
            authority_key_id=binding.authority_key_id,
            acquisition_reference=acquisition_reference,
            provider_id=provider_id,
            channel_id=channel_id,
        )
    )

    if type(acquired) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_ACQUISITION_INVALID"
        )

    completed_at = datetime.now(timezone.utc)

    acquired_at = _utc(
        acquired.acquired_at_utc,
        "ACQUIRED_AT",
    )

    assessed_at = _utc(
        acquired.assessed_at_utc,
        "ASSESSED_AT",
    )

    if not (
        started_at
        <= acquired_at
        <= assessed_at
        <= completed_at
    ):
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_CHRONOLOGY_INVALID"
        )

    after = assess_historical_authority_endpoint_binding(
        binding,
        request=request,
        registry=registry,
        provider_id=provider_id,
        channel_id=channel_id,
        acquisition_reference=acquisition_reference,
        assessed_at_utc=completed_at,
    )

    for field in (
        "binding_id",
        "authority_id",
        "authority_key_id",
        "authority_key_fingerprint",
        "endpoint",
        "provider_id",
        "channel_id",
        "acquisition_reference",
        "acquisition_id",
        "expected_content_sha256",
        "valid_from_utc",
        "valid_until_utc",
    ):
        if before[field] != after[field]:
            raise HistoricalAcquisitionError(
                "BOUND_AUTHORITY_BINDING_CHANGED"
            )

    if (
        acquired.acquisition_id != request.acquisition_id
        or acquired.declared_source_id != binding.authority_id
        or acquired.source_reference != binding.endpoint
    ):
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_CONTENT_IDENTITY_MISMATCH"
        )

    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityAcquisition,
        assess_historical_authority_acquisition,
    )

    if type(provenance) is not HistoricalAuthorityAcquisition:
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_PROVENANCE_INVALID"
        )

    if (
        provenance.authority_id != binding.authority_id
        or provenance.authority_key_id != binding.authority_key_id
        or provenance.authority_key_fingerprint
            != binding.authority_key_fingerprint
        or provenance.provider_id != binding.provider_id
        or provenance.channel_id != binding.channel_id
        or provenance.acquisition_reference
            != binding.acquisition_reference
        or provenance.acquisition_id != acquired.acquisition_id
        or provenance.document_sha256
            != acquired.original_content_sha256
        or provenance.acquired_at_utc != acquired_at
        or provenance.origin != "EXTERNAL_DECLARATION"
    ):
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_PROVENANCE_MISMATCH"
        )

    if type(assessment) is not dict:
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_ASSESSMENT_INVALID"
        )

    checked = acquire_historical_content(
        acquisition_id=acquired.acquisition_id,
        declared_source_id=acquired.declared_source_id,
        source_reference=acquired.source_reference,
        original_content=acquired.original_content,
        acquired_at_utc=acquired_at,
        assessed_at_utc=assessed_at,
        expected_content_sha256=request.expected_content_sha256,
        max_content_bytes=request.max_content_bytes,
    )

    if (
        request.expected_content_sha256 is None
        or checked != acquired
    ):
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_CONTENT_MISMATCH"
        )

    if assessment.get("status") != (
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
    ):
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_ASSESSMENT_STATUS_INVALID"
        )

    for field in (
        "external_provider_authenticated",
        "external_channel_authenticated",
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_revocation_status_verified",
        "trusted_signing_time_verified",
        "independent_custody_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        if assessment.get(field) is not False:
            raise HistoricalAcquisitionError(
                "BOUND_AUTHORITY_UNAUTHORIZED_STATE"
            )

    # B45C25C3 - Full provenance reconciliation.
    recomputed = assess_historical_authority_acquisition(provenance, registry=registry, original_content=checked.original_content, assessed_at_utc=checked.assessed_at_utc)

    if type(recomputed) is not dict:
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_RECOMPUTED_ASSESSMENT_INVALID"
        )

    import json

    try:
        supplied_bytes = json.dumps(
            assessment,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

        recomputed_bytes = json.dumps(
            recomputed,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_ASSESSMENT_ENCODING_INVALID"
        ) from exc

    if not hmac.compare_digest(
        supplied_bytes,
        recomputed_bytes,
    ):
        raise HistoricalAcquisitionError(
            "BOUND_AUTHORITY_ASSESSMENT_MISMATCH"
        )

    return acquired, provenance, recomputed, before, after



# B45C25D1 - Controlled authority endpoint configuration.

@dataclass(frozen=True, slots=True)
class HistoricalAuthorityEndpointConfiguration:

    configuration_id: str
    bindings: tuple[HistoricalAuthorityEndpointBinding, ...]

    @property
    def source_authenticated(self):
        return False

    @property
    def release_authorized(self):
        return False


def canonical_authority_endpoint_configuration(
    configuration,
):

    import json
    import re
    from urllib.parse import urlsplit

    if type(configuration) is not (
        HistoricalAuthorityEndpointConfiguration
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_CONFIGURATION_INVALID"
        )

    configuration_id = _identity(
        configuration.configuration_id,
        "CONFIGURATION_ID",
    )

    bindings = configuration.bindings

    if (
        type(bindings) is not tuple
        or not bindings
        or len(bindings) > 1024
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_CONFIGURATION_BINDINGS_INVALID"
        )

    identifiers = set()
    routes = set()
    documents = []

    for binding in bindings:

        if type(binding) is not (
            HistoricalAuthorityEndpointBinding
        ):
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_BINDING_INVALID"
            )

        document = {}

        for field in (
            "binding_id",
            "authority_id",
            "authority_key_id",
            "provider_id",
            "channel_id",
            "acquisition_reference",
        ):
            document[field] = _identity(
                getattr(binding, field),
                field.upper(),
            )

        fingerprint = binding.authority_key_fingerprint

        if (
            type(fingerprint) is not str
            or re.fullmatch(
                r"[0-9a-f]{64}",
                fingerprint,
            ) is None
        ):
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_FINGERPRINT_INVALID"
            )

        endpoint = binding.endpoint

        if (
            type(endpoint) is not str
            or not endpoint
            or len(endpoint) > 2048
            or not endpoint.isascii()
            or any(
                ord(character) <= 32
                or ord(character) == 127
                for character in endpoint
            )
            or chr(92) in endpoint
        ):
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_ENDPOINT_INVALID"
            )

        try:
            parsed = urlsplit(endpoint)

            valid_endpoint = (
                parsed.scheme == "https"
                and bool(parsed.hostname)
                and parsed.username is None
                and parsed.password is None
                and parsed.port in (None, 443)
                and not parsed.query
                and not parsed.fragment
                and "?" not in endpoint
                and "#" not in endpoint
            )

        except ValueError as exc:
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_ENDPOINT_INVALID"
            ) from exc

        if not valid_endpoint:
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_ENDPOINT_INVALID"
            )

        valid_from = _utc(
            binding.valid_from_utc,
            "VALID_FROM",
        )

        valid_until = _utc(
            binding.valid_until_utc,
            "VALID_UNTIL",
        )

        if valid_from >= valid_until:
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_VALIDITY_INVALID"
            )

        if binding.binding_id in identifiers:
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_DUPLICATE_ID"
            )

        identifiers.add(binding.binding_id)

        route = (
            binding.authority_id,
            binding.authority_key_id,
            binding.endpoint,
        )

        if route in routes:
            raise HistoricalAcquisitionError(
                "AUTHORITY_CONFIGURATION_DUPLICATE_ROUTE"
            )

        routes.add(route)

        document.update({
            "authority_key_fingerprint": fingerprint,
            "endpoint": endpoint,
            "valid_from_utc":
                valid_from.isoformat(timespec="microseconds"),
            "valid_until_utc":
                valid_until.isoformat(timespec="microseconds"),
        })

        documents.append(document)

    payload = {
        "protocol":
            "PHX_HISTORICAL_AUTHORITY_ENDPOINT_CONFIGURATION_V1",
        "configuration_id": configuration_id,
        "bindings": sorted(
            documents,
            key=lambda item: item["binding_id"],
        ),
    }

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def resolve_configured_authority_endpoint(
    configuration,
    *,
    expected_configuration_sha256,
    binding_id,
    authority_id,
    authority_key_id,
    request,
    registry,
    assessed_at_utc,
):

    import re

    if (
        type(expected_configuration_sha256) is not str
        or re.fullmatch(
            r"[0-9a-f]{64}",
            expected_configuration_sha256,
        ) is None
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_CONFIGURATION_PIN_INVALID"
        )

    document = canonical_authority_endpoint_configuration(
        configuration
    )

    computed_digest = hashlib.sha256(
        document
    ).hexdigest()

    if not hmac.compare_digest(
        expected_configuration_sha256,
        computed_digest,
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_CONFIGURATION_DIGEST_MISMATCH"
        )

    binding_id = _identity(
        binding_id,
        "BINDING_ID",
    )

    authority_id = _identity(
        authority_id,
        "AUTHORITY_ID",
    )

    authority_key_id = _identity(
        authority_key_id,
        "AUTHORITY_KEY_ID",
    )

    matches = tuple(
        binding
        for binding in configuration.bindings
        if binding.binding_id == binding_id
    )

    if len(matches) != 1:
        raise HistoricalAcquisitionError(
            "AUTHORITY_CONFIGURATION_BINDING_UNAVAILABLE"
        )

    binding = matches[0]

    if (
        binding.authority_id != authority_id
        or binding.authority_key_id != authority_key_id
    ):
        raise HistoricalAcquisitionError(
            "AUTHORITY_CONFIGURATION_IDENTITY_MISMATCH"
        )

    assessment = assess_historical_authority_endpoint_binding(
        binding,
        request=request,
        registry=registry,
        provider_id=binding.provider_id,
        channel_id=binding.channel_id,
        acquisition_reference=binding.acquisition_reference,
        assessed_at_utc=assessed_at_utc,
    )

    return binding, assessment



# B45C25D3 - Configuration-controlled authority acquisition.

def acquire_configured_external_authority_provenance(
    *,
    configuration,
    expected_configuration_sha256,
    binding_id,
    authority_id,
    authority_key_id,
    request,
    registry,
):

    import json

    started_at = datetime.now(timezone.utc)

    resolver_arguments = {
        "expected_configuration_sha256":
            expected_configuration_sha256,
        "binding_id": binding_id,
        "authority_id": authority_id,
        "authority_key_id": authority_key_id,
        "request": request,
        "registry": registry,
    }

    binding, configuration_before = (
        resolve_configured_authority_endpoint(
            configuration,
            assessed_at_utc=started_at,
            **resolver_arguments,
        )
    )

    configuration_document_before = (
        canonical_authority_endpoint_configuration(
            configuration
        )
    )

    if not hmac.compare_digest(
        hashlib.sha256(
            configuration_document_before
        ).hexdigest(),
        expected_configuration_sha256,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_INITIAL_DIGEST_MISMATCH"
        )

    result = acquire_bound_external_authority_provenance(
        binding=binding,
        request=request,
        registry=registry,
        provider_id=binding.provider_id,
        channel_id=binding.channel_id,
        acquisition_reference=binding.acquisition_reference,
    )

    if type(result) is not tuple or len(result) != 5:
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_RESULT_INVALID"
        )

    (
        acquired,
        provenance,
        assessment,
        binding_before,
        binding_after,
    ) = result

    if type(acquired) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_CONTENT_INVALID"
        )

    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityAcquisition,
    )

    if type(provenance) is not HistoricalAuthorityAcquisition:
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_PROVENANCE_INVALID"
        )

    completed_at = datetime.now(timezone.utc)

    if not (
        started_at
        <= _utc(acquired.acquired_at_utc, "ACQUIRED_AT")
        <= _utc(acquired.assessed_at_utc, "ASSESSED_AT")
        <= completed_at
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_CHRONOLOGY_INVALID"
        )

    confirmed_binding, configuration_after = (
        resolve_configured_authority_endpoint(
            configuration,
            assessed_at_utc=completed_at,
            **resolver_arguments,
        )
    )

    configuration_document_after = (
        canonical_authority_endpoint_configuration(
            configuration
        )
    )

    if not hmac.compare_digest(
        configuration_document_before,
        configuration_document_after,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_CONFIGURATION_CHANGED"
        )

    if not hmac.compare_digest(
        hashlib.sha256(
            configuration_document_after
        ).hexdigest(),
        expected_configuration_sha256,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_FINAL_DIGEST_MISMATCH"
        )

    if binding != confirmed_binding:
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_BINDING_CHANGED"
        )

    if (
        provenance.authority_id != binding.authority_id
        or provenance.authority_key_id != binding.authority_key_id
        or provenance.authority_key_fingerprint
            != binding.authority_key_fingerprint
        or provenance.provider_id != binding.provider_id
        or provenance.channel_id != binding.channel_id
        or provenance.acquisition_reference
            != binding.acquisition_reference
        or provenance.acquisition_id != request.acquisition_id
        or provenance.document_sha256
            != acquired.original_content_sha256
        or provenance.acquired_at_utc
            != acquired.acquired_at_utc
        or provenance.origin != "EXTERNAL_DECLARATION"
        or acquired.source_reference != binding.endpoint
        or acquired.declared_source_id != binding.authority_id
        or acquired.acquisition_id != request.acquisition_id
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_IDENTITY_MISMATCH"
        )

    binding_assessments = (
        configuration_before,
        binding_before,
        binding_after,
        configuration_after,
    )

    identity_fields = (
        "binding_id",
        "authority_id",
        "authority_key_id",
        "authority_key_fingerprint",
        "endpoint",
        "provider_id",
        "channel_id",
        "acquisition_reference",
        "acquisition_id",
        "expected_content_sha256",
        "valid_from_utc",
        "valid_until_utc",
    )

    for item in binding_assessments:

        if type(item) is not dict:
            raise HistoricalAcquisitionError(
                "CONFIGURED_AUTHORITY_BINDING_ASSESSMENT_INVALID"
            )

        if item.get("status") != (
            "PRELIMINARY_DECLARED_ENDPOINT_BINDING_RECONCILED"
        ):
            raise HistoricalAcquisitionError(
                "CONFIGURED_AUTHORITY_BINDING_STATUS_INVALID"
            )

        if item.get(
            "declared_endpoint_binding_reconciled"
        ) is not True:
            raise HistoricalAcquisitionError(
                "CONFIGURED_AUTHORITY_BINDING_UNRECONCILED"
            )

        for field in identity_fields:

            if (
                field not in item
                or field not in configuration_before
                or item[field] != configuration_before[field]
            ):
                raise HistoricalAcquisitionError(
                    "CONFIGURED_AUTHORITY_BINDING_ASSESSMENT_MISMATCH"
                )

        for field in (
            "independent_authority_verified",
            "independent_key_pin_verified",
            "external_provider_authenticated",
            "external_channel_authenticated",
            "independent_acquisition_verified",
            "source_authenticated",
            "model_eligible",
            "execution_authorized",
            "promotion_authorized",
            "release_authorized",
        ):
            if item.get(field) is not False:
                raise HistoricalAcquisitionError(
                    "CONFIGURED_AUTHORITY_UNAUTHORIZED_BINDING_STATE"
                )

        unsigned = dict(item)

        supplied_digest = unsigned.pop(
            "assessment_sha256",
            None,
        )

        encoded = json.dumps(
            unsigned,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

        if (
            type(supplied_digest) is not str
            or not hmac.compare_digest(
                supplied_digest,
                hashlib.sha256(encoded).hexdigest(),
            )
        ):
            raise HistoricalAcquisitionError(
                "CONFIGURED_AUTHORITY_BINDING_DIGEST_MISMATCH"
            )

    if type(assessment) is not dict:
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_ASSESSMENT_INVALID"
        )

    if assessment.get("status") != (
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURED_AUTHORITY_ASSESSMENT_STATUS_INVALID"
        )

    for field in (
        "external_provider_authenticated",
        "external_channel_authenticated",
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_revocation_status_verified",
        "trusted_signing_time_verified",
        "independent_custody_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        if assessment.get(field) is not False:
            raise HistoricalAcquisitionError(
                "CONFIGURED_AUTHORITY_UNAUTHORIZED_STATE"
            )

    configuration_assessment = {
        "protocol":
            "PHX_CONFIGURED_HISTORICAL_AUTHORITY_ACQUISITION_V1",
        "status":
            "PRELIMINARY_CONFIGURED_ACQUISITION_RECONCILED",
        "configuration_id": configuration.configuration_id,
        "configuration_sha256": expected_configuration_sha256,
        "binding_id": binding.binding_id,
        "authority_id": binding.authority_id,
        "authority_key_id": binding.authority_key_id,
        "authority_key_fingerprint":
            binding.authority_key_fingerprint,
        "endpoint": binding.endpoint,
        "provider_id": binding.provider_id,
        "channel_id": binding.channel_id,
        "acquisition_reference": binding.acquisition_reference,
        "acquisition_id": acquired.acquisition_id,
        "original_content_sha256":
            acquired.original_content_sha256,
        "configuration_before_sha256":
            configuration_before["assessment_sha256"],
        "binding_before_sha256":
            binding_before["assessment_sha256"],
        "binding_after_sha256":
            binding_after["assessment_sha256"],
        "configuration_after_sha256":
            configuration_after["assessment_sha256"],
        "provenance_assessment_sha256":
            assessment["assessment_sha256"],
        "started_at_utc":
            started_at.isoformat(timespec="microseconds"),
        "completed_at_utc":
            completed_at.isoformat(timespec="microseconds"),
        "declared_configuration_reconciled": True,
        "independent_configuration_authenticity_verified": False,
        "independent_authority_verified": False,
        "independent_key_pin_verified": False,
        "external_provider_authenticated": False,
        "external_channel_authenticated": False,
        "independent_acquisition_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        configuration_assessment,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    configuration_assessment["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return (
        acquired,
        provenance,
        assessment,
        configuration_assessment,
    )



# B45C26A - Historical authority configuration authorization.


@dataclass(frozen=True, slots=True)
class HistoricalAuthorityConfigurationAuthorization:

    authorization_id: str

    configuration_id: str

    configuration_sha256: str

    signer_id: str

    signer_key_id: str

    signer_key_fingerprint: str

    revision: int

    issued_at_utc: datetime

    valid_from_utc: datetime

    valid_until_utc: datetime

    @property
    def independent_configuration_authenticity_verified(self):
        return False

    @property
    def source_authenticated(self):
        return False

    @property
    def model_eligible(self):
        return False

    @property
    def execution_authorized(self):
        return False

    @property
    def promotion_authorized(self):
        return False

    @property
    def release_authorized(self):
        return False


def canonical_authority_configuration_authorization(
    authorization,
):

    import json
    import re

    if type(authorization) is not (
        HistoricalAuthorityConfigurationAuthorization
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_INVALID"
        )

    for field in (
        "authorization_id",
        "configuration_id",
        "signer_id",
        "signer_key_id",
    ):

        _identity(
            getattr(authorization, field),
            field.upper(),
        )

    for field in (
        "configuration_sha256",
        "signer_key_fingerprint",
    ):

        value = getattr(authorization, field)

        if (
            type(value) is not str
            or re.fullmatch(
                r"[0-9a-f]{64}",
                value,
            ) is None
        ):
            raise HistoricalAcquisitionError(
                "CONFIGURATION_AUTHORIZATION_DIGEST_INVALID"
            )

    revision = authorization.revision

    if (
        type(revision) is not int
        or not 1 <= revision <= 9223372036854775807
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_REVISION_INVALID"
        )

    issued = _utc(
        authorization.issued_at_utc,
        "ISSUED_AT",
    )

    valid_from = _utc(
        authorization.valid_from_utc,
        "VALID_FROM",
    )

    valid_until = _utc(
        authorization.valid_until_utc,
        "VALID_UNTIL",
    )

    if not issued <= valid_from < valid_until:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_CHRONOLOGY_INVALID"
        )

    payload = {
        "protocol":
            "PHX_HISTORICAL_AUTHORITY_CONFIGURATION_AUTHORIZATION_V1",
        "authorization_id":
            authorization.authorization_id,
        "configuration_id":
            authorization.configuration_id,
        "configuration_sha256":
            authorization.configuration_sha256,
        "signer_id":
            authorization.signer_id,
        "signer_key_id":
            authorization.signer_key_id,
        "signer_key_fingerprint":
            authorization.signer_key_fingerprint,
        "revision":
            revision,
        "issued_at_utc":
            issued.isoformat(timespec="microseconds"),
        "valid_from_utc":
            valid_from.isoformat(timespec="microseconds"),
        "valid_until_utc":
            valid_until.isoformat(timespec="microseconds"),
    }

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def reconcile_authority_configuration_authorization(
    authorization,
    *,
    configuration,
    assessed_at_utc,
):

    import json

    authorization_document = (
        canonical_authority_configuration_authorization(
            authorization
        )
    )

    configuration_document = (
        canonical_authority_endpoint_configuration(
            configuration
        )
    )

    configuration_digest = hashlib.sha256(
        configuration_document
    ).hexdigest()

    if (
        authorization.configuration_id
        != configuration.configuration_id
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_ID_MISMATCH"
        )

    if not hmac.compare_digest(
        authorization.configuration_sha256,
        configuration_digest,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_DIGEST_MISMATCH"
        )

    assessed = _utc(
        assessed_at_utc,
        "ASSESSED_AT",
    )

    if not (
        authorization.valid_from_utc
        <= assessed
        <= authorization.valid_until_utc
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_OUTSIDE_VALIDITY"
        )

    result = {
        "protocol":
            "PHX_HISTORICAL_CONFIGURATION_AUTHORIZATION_ASSESSMENT_V1",
        "status":
            "PRELIMINARY_CONFIGURATION_AUTHORIZATION_RECONCILED",
        "authorization_id":
            authorization.authorization_id,
        "authorization_sha256":
            hashlib.sha256(
                authorization_document
            ).hexdigest(),
        "configuration_id":
            configuration.configuration_id,
        "configuration_sha256":
            configuration_digest,
        "signer_id":
            authorization.signer_id,
        "signer_key_id":
            authorization.signer_key_id,
        "signer_key_fingerprint":
            authorization.signer_key_fingerprint,
        "revision":
            authorization.revision,
        "assessed_at_utc":
            assessed.isoformat(timespec="microseconds"),
        "declared_configuration_authorization_reconciled":
            True,
        "configuration_signature_verified":
            False,
        "independent_signer_identity_verified":
            False,
        "independent_signer_key_ownership_verified":
            False,
        "independent_configuration_authenticity_verified":
            False,
        "configuration_rollback_protection_verified":
            False,
        "source_authenticated":
            False,
        "model_eligible":
            False,
        "execution_authorized":
            False,
        "promotion_authorized":
            False,
        "release_authorized":
            False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return result



# B45C26C1 - Configuration authorization signature verification.


def verify_authority_configuration_authorization_signature(
    authorization,
    *,
    configuration,
    signer_public_key,
    signature,
    assessed_at_utc,
):

    import json

    from cryptography.exceptions import InvalidSignature

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    preliminary = (
        reconcile_authority_configuration_authorization(
            authorization,
            configuration=configuration,
            assessed_at_utc=assessed_at_utc,
        )
    )

    if (
        type(signer_public_key) is not bytes
        or len(signer_public_key) != 32
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_SIGNER_PUBLIC_KEY_INVALID"
        )

    if (
        type(signature) is not bytes
        or len(signature) != 64
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_SIGNATURE_INVALID"
        )

    signer_fingerprint = hashlib.sha256(
        signer_public_key
    ).hexdigest()

    if not hmac.compare_digest(
        signer_fingerprint,
        authorization.signer_key_fingerprint,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_SIGNER_FINGERPRINT_MISMATCH"
        )

    authorization_document = (
        canonical_authority_configuration_authorization(
            authorization
        )
    )

    document_digest = hashlib.sha256(
        authorization_document
    ).hexdigest()

    if not hmac.compare_digest(
        document_digest,
        preliminary["authorization_sha256"],
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_DOCUMENT_MISMATCH"
        )

    try:

        public_key = Ed25519PublicKey.from_public_bytes(
            signer_public_key
        )

        public_key.verify(
            signature,
            authorization_document,
        )

    except InvalidSignature as exc:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_SIGNATURE_REJECTED"
        ) from exc

    except (TypeError, ValueError) as exc:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_SIGNER_KEY_REJECTED"
        ) from exc

    result = {
        "protocol":
            "PHX_HISTORICAL_CONFIGURATION_SIGNATURE_ASSESSMENT_V1",
        "status":
            "PRELIMINARY_DECLARED_CONFIGURATION_SIGNATURE_VALID",
        "authorization_id":
            authorization.authorization_id,
        "authorization_sha256":
            document_digest,
        "configuration_id":
            authorization.configuration_id,
        "configuration_sha256":
            authorization.configuration_sha256,
        "signer_id":
            authorization.signer_id,
        "signer_key_id":
            authorization.signer_key_id,
        "signer_key_fingerprint":
            signer_fingerprint,
        "signature_algorithm":
            "Ed25519",
        "signature_sha256":
            hashlib.sha256(signature).hexdigest(),
        "revision":
            authorization.revision,
        "issued_at_utc":
            authorization.issued_at_utc.isoformat(
                timespec="microseconds"
            ),
        "valid_from_utc":
            authorization.valid_from_utc.isoformat(
                timespec="microseconds"
            ),
        "valid_until_utc":
            authorization.valid_until_utc.isoformat(
                timespec="microseconds"
            ),
        "assessed_at_utc":
            preliminary["assessed_at_utc"],
        "authorization_assessment_sha256":
            preliminary["assessment_sha256"],
        "declared_configuration_authorization_reconciled":
            True,
        "configuration_signature_verified":
            True,
        "declared_signer_fingerprint_matched":
            True,
        "trusted_signer_key_verified":
            False,
        "independent_signer_identity_verified":
            False,
        "independent_signer_key_ownership_verified":
            False,
        "independent_configuration_authenticity_verified":
            False,
        "configuration_rollback_protection_verified":
            False,
        "source_authenticated":
            False,
        "model_eligible":
            False,
        "execution_authorized":
            False,
        "promotion_authorized":
            False,
        "release_authorized":
            False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return result



# B45C26D1 - Dedicated configuration trust anchor.


@dataclass(frozen=True, slots=True)
class HistoricalAuthorityConfigurationTrustAnchor:

    anchor_id: str

    signer_id: str

    signer_key_id: str

    signer_public_key: bytes

    signer_key_fingerprint: str

    configuration_id: str

    purpose: str

    valid_from_utc: datetime

    valid_until_utc: datetime

    @property
    def independent_anchor_authenticity_verified(self):
        return False

    @property
    def independent_signer_identity_verified(self):
        return False

    @property
    def source_authenticated(self):
        return False

    @property
    def release_authorized(self):
        return False


def canonical_authority_configuration_trust_anchor(
    anchor,
):

    import json
    import re

    if type(anchor) is not (
        HistoricalAuthorityConfigurationTrustAnchor
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_INVALID"
        )

    for field in (
        "anchor_id",
        "signer_id",
        "signer_key_id",
        "configuration_id",
    ):

        _identity(
            getattr(anchor, field),
            field.upper(),
        )

    if (
        type(anchor.purpose) is not str
        or anchor.purpose !=
        "HISTORICAL_AUTHORITY_CONFIGURATION_SIGNING"
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_PURPOSE_INVALID"
        )

    if (
        type(anchor.signer_public_key) is not bytes
        or len(anchor.signer_public_key) != 32
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_KEY_INVALID"
        )

    fingerprint = anchor.signer_key_fingerprint

    if (
        type(fingerprint) is not str
        or re.fullmatch(
            r"[0-9a-f]{64}",
            fingerprint,
        ) is None
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_FINGERPRINT_INVALID"
        )

    actual_fingerprint = hashlib.sha256(
        anchor.signer_public_key
    ).hexdigest()

    if not hmac.compare_digest(
        actual_fingerprint,
        fingerprint,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_FINGERPRINT_MISMATCH"
        )

    valid_from = _utc(
        anchor.valid_from_utc,
        "ANCHOR_VALID_FROM",
    )

    valid_until = _utc(
        anchor.valid_until_utc,
        "ANCHOR_VALID_UNTIL",
    )

    if valid_from >= valid_until:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_VALIDITY_INVALID"
        )

    payload = {
        "protocol":
            "PHX_HISTORICAL_CONFIGURATION_TRUST_ANCHOR_V1",
        "anchor_id":
            anchor.anchor_id,
        "signer_id":
            anchor.signer_id,
        "signer_key_id":
            anchor.signer_key_id,
        "signer_public_key_hex":
            anchor.signer_public_key.hex(),
        "signer_key_fingerprint":
            fingerprint,
        "configuration_id":
            anchor.configuration_id,
        "purpose":
            anchor.purpose,
        "valid_from_utc":
            valid_from.isoformat(
                timespec="microseconds"
            ),
        "valid_until_utc":
            valid_until.isoformat(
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


def verify_anchored_authority_configuration_authorization(
    authorization,
    *,
    configuration,
    anchor,
    expected_anchor_sha256,
    signature,
    assessed_at_utc,
):

    import json
    import re

    if (
        type(expected_anchor_sha256) is not str
        or re.fullmatch(
            r"[0-9a-f]{64}",
            expected_anchor_sha256,
        ) is None
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_PIN_INVALID"
        )

    anchor_document = (
        canonical_authority_configuration_trust_anchor(
            anchor
        )
    )

    anchor_digest = hashlib.sha256(
        anchor_document
    ).hexdigest()

    if not hmac.compare_digest(
        anchor_digest,
        expected_anchor_sha256,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_DIGEST_MISMATCH"
        )

    canonical_authority_configuration_authorization(
        authorization
    )

    assessed = _utc(
        assessed_at_utc,
        "ASSESSED_AT",
    )

    if not (
        anchor.valid_from_utc
        <= assessed
        <= anchor.valid_until_utc
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_OUTSIDE_VALIDITY"
        )

    if not (
        anchor.valid_from_utc
        <= authorization.issued_at_utc
        <= authorization.valid_from_utc
        < authorization.valid_until_utc
        <= anchor.valid_until_utc
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_AUTHORIZATION_OUTSIDE_ANCHOR_VALIDITY"
        )

    if authorization.signer_id != anchor.signer_id:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_SIGNER_MISMATCH"
        )

    if (
        authorization.signer_key_id
        != anchor.signer_key_id
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_KEY_ID_MISMATCH"
        )

    if not hmac.compare_digest(
        authorization.signer_key_fingerprint,
        anchor.signer_key_fingerprint,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_KEY_MISMATCH"
        )

    if (
        authorization.configuration_id
        != anchor.configuration_id
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_TRUST_ANCHOR_SCOPE_MISMATCH"
        )

    signature_assessment = (
        verify_authority_configuration_authorization_signature(
            authorization,
            configuration=configuration,
            signer_public_key=anchor.signer_public_key,
            signature=signature,
            assessed_at_utc=assessed,
        )
    )

    if (
        type(signature_assessment) is not dict
        or signature_assessment.get("status")
        != "PRELIMINARY_DECLARED_CONFIGURATION_SIGNATURE_VALID"
        or signature_assessment.get(
            "configuration_signature_verified"
        ) is not True
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_ANCHORED_SIGNATURE_INVALID"
        )

    for field in (
        "trusted_signer_key_verified",
        "independent_signer_identity_verified",
        "independent_signer_key_ownership_verified",
        "independent_configuration_authenticity_verified",
        "configuration_rollback_protection_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):

        if signature_assessment.get(field) is not False:

            raise HistoricalAcquisitionError(
                "CONFIGURATION_ANCHORED_UNAUTHORIZED_STATE"
            )

    result = {
        "protocol":
            "PHX_HISTORICAL_ANCHORED_CONFIGURATION_ASSESSMENT_V1",
        "status":
            "PRELIMINARY_DECLARED_ANCHOR_SIGNATURE_VALID",
        "anchor_id":
            anchor.anchor_id,
        "anchor_sha256":
            anchor_digest,
        "anchor_purpose":
            anchor.purpose,
        "authorization_id":
            authorization.authorization_id,
        "authorization_sha256":
            signature_assessment["authorization_sha256"],
        "configuration_id":
            authorization.configuration_id,
        "configuration_sha256":
            authorization.configuration_sha256,
        "signer_id":
            anchor.signer_id,
        "signer_key_id":
            anchor.signer_key_id,
        "signer_key_fingerprint":
            anchor.signer_key_fingerprint,
        "revision":
            authorization.revision,
        "signature_sha256":
            signature_assessment["signature_sha256"],
        "signature_assessment_sha256":
            signature_assessment["assessment_sha256"],
        "assessed_at_utc":
            assessed.isoformat(
                timespec="microseconds"
            ),
        "declared_anchor_digest_matched":
            True,
        "declared_anchor_scope_matched":
            True,
        "declared_anchor_signer_matched":
            True,
        "configuration_signature_verified":
            True,
        "trusted_signer_key_verified":
            False,
        "independent_anchor_authenticity_verified":
            False,
        "independent_signer_identity_verified":
            False,
        "independent_signer_key_ownership_verified":
            False,
        "independent_configuration_authenticity_verified":
            False,
        "configuration_rollback_protection_verified":
            False,
        "source_authenticated":
            False,
        "model_eligible":
            False,
        "execution_authorized":
            False,
        "promotion_authorized":
            False,
        "release_authorized":
            False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return result



# B45C26F1 - Anchored authorization and revision persistence.


def register_anchored_authority_configuration(
    authorization,
    *,
    configuration,
    anchor,
    expected_anchor_sha256,
    signature,
    assessed_at_utc,
    revision_store,
):

    """Verify declared trust and enforce local revision history.

    No independent authenticity or operational authorization.
    """

    import json
    import re

    from Database.historical_configuration_revision_store import (
        HistoricalConfigurationRevisionStore,
        HistoricalConfigurationRevisionStoreError,
    )

    if type(revision_store) is not (
        HistoricalConfigurationRevisionStore
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_STORE_INVALID"
        )

    assessed = _utc(
        assessed_at_utc,
        "ASSESSED_AT",
    )

    anchored = (
        verify_anchored_authority_configuration_authorization(
            authorization,
            configuration=configuration,
            anchor=anchor,
            expected_anchor_sha256=expected_anchor_sha256,
            signature=signature,
            assessed_at_utc=assessed,
        )
    )

    if (
        type(anchored) is not dict
        or anchored.get("protocol")
        != "PHX_HISTORICAL_ANCHORED_CONFIGURATION_ASSESSMENT_V1"
        or anchored.get("status")
        != "PRELIMINARY_DECLARED_ANCHOR_SIGNATURE_VALID"
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_ANCHORED_ASSESSMENT_INVALID"
        )

    for field in (
        "declared_anchor_digest_matched",
        "declared_anchor_scope_matched",
        "declared_anchor_signer_matched",
        "configuration_signature_verified",
    ):

        if anchored.get(field) is not True:

            raise HistoricalAcquisitionError(
                "CONFIGURATION_ANCHORED_VERIFICATION_INCOMPLETE"
            )

    for field in (
        "trusted_signer_key_verified",
        "independent_anchor_authenticity_verified",
        "independent_signer_identity_verified",
        "independent_signer_key_ownership_verified",
        "independent_configuration_authenticity_verified",
        "configuration_rollback_protection_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):

        if anchored.get(field) is not False:

            raise HistoricalAcquisitionError(
                "CONFIGURATION_ANCHORED_UNAUTHORIZED_STATE"
            )

    authorization_document = (
        canonical_authority_configuration_authorization(
            authorization
        )
    )

    configuration_document = (
        canonical_authority_endpoint_configuration(
            configuration
        )
    )

    anchor_document = (
        canonical_authority_configuration_trust_anchor(
            anchor
        )
    )

    authorization_digest = hashlib.sha256(
        authorization_document
    ).hexdigest()

    configuration_digest = hashlib.sha256(
        configuration_document
    ).hexdigest()

    anchor_digest = hashlib.sha256(
        anchor_document
    ).hexdigest()

    expected_fields = {
        "anchor_id": anchor.anchor_id,
        "anchor_sha256": anchor_digest,
        "anchor_purpose": anchor.purpose,
        "authorization_id": authorization.authorization_id,
        "authorization_sha256": authorization_digest,
        "configuration_id": configuration.configuration_id,
        "configuration_sha256": configuration_digest,
        "signer_id": anchor.signer_id,
        "signer_key_id": anchor.signer_key_id,
        "signer_key_fingerprint": anchor.signer_key_fingerprint,
        "revision": authorization.revision,
        "signature_sha256": hashlib.sha256(signature).hexdigest(),
        "assessed_at_utc": assessed.isoformat(
            timespec="microseconds"
        ),
    }

    for field, expected_value in expected_fields.items():

        actual = anchored.get(field)

        if (
            type(actual) is not type(expected_value)
            or actual != expected_value
        ):
            raise HistoricalAcquisitionError(
                "CONFIGURATION_ANCHORED_ASSESSMENT_MISMATCH"
            )

    unsigned = dict(anchored)

    supplied_digest = unsigned.pop(
        "assessment_sha256",
        None,
    )

    if (
        type(supplied_digest) is not str
        or re.fullmatch(
            r"[0-9a-f]{64}",
            supplied_digest,
        ) is None
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_ANCHORED_ASSESSMENT_DIGEST_INVALID"
        )

    try:

        encoded = json.dumps(
            unsigned,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

    except (TypeError, ValueError) as error:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_ANCHORED_ASSESSMENT_ENCODING_INVALID"
        ) from error

    if not hmac.compare_digest(
        hashlib.sha256(encoded).hexdigest(),
        supplied_digest,
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_ANCHORED_ASSESSMENT_DIGEST_MISMATCH"
        )

    try:

        receipt = revision_store.record_verified_authorization(
            configuration_id=configuration.configuration_id,
            revision=authorization.revision,
            configuration_sha256=configuration_digest,
            authorization_sha256=authorization_digest,
        )

    except HistoricalConfigurationRevisionStoreError as error:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_STORE_REJECTED: "
            + str(error)
        ) from error

    if (
        type(receipt) is not dict
        or receipt.get("protocol")
        != "PHX_HISTORICAL_CONFIGURATION_REVISION_STORE_V1"
        or receipt.get("local_revision_history_checked")
        is not True
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_RECEIPT_INVALID"
        )

    for field in (
        "configuration_id",
        "revision",
        "configuration_sha256",
        "authorization_sha256",
    ):

        actual = receipt.get(field)
        expected_value = expected_fields[field]

        if (
            type(actual) is not type(expected_value)
            or actual != expected_value
        ):
            raise HistoricalAcquisitionError(
                "CONFIGURATION_REVISION_RECEIPT_MISMATCH"
            )

    for field in (
        "configuration_rollback_protection_verified",
        "independent_configuration_authenticity_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):

        if receipt.get(field) is not False:

            raise HistoricalAcquisitionError(
                "CONFIGURATION_REVISION_UNAUTHORIZED_STATE"
            )

    if type(receipt.get("idempotent_replay")) is not bool:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_REPLAY_STATE_INVALID"
        )

    sequence = receipt.get("sequence")

    if type(sequence) is not int or sequence < 1:

        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_SEQUENCE_INVALID"
        )

    event_digest = receipt.get("event_sha256")

    if (
        type(event_digest) is not str
        or re.fullmatch(
            r"[0-9a-f]{64}",
            event_digest,
        ) is None
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_EVENT_DIGEST_INVALID"
        )

    checkpoint = receipt.get("checkpoint")

    if (
        type(checkpoint) is not dict
        or checkpoint.get("protocol")
        != "PHX_HISTORICAL_CONFIGURATION_REVISION_CHECKPOINT_V1"
        or type(checkpoint.get("event_count")) is not int
        or checkpoint["event_count"] < sequence
    ):
        raise HistoricalAcquisitionError(
            "CONFIGURATION_REVISION_CHECKPOINT_INVALID"
        )

    result = {
        "protocol":
            "PHX_HISTORICAL_REGISTERED_CONFIGURATION_V1",
        "status":
            "PRELIMINARY_ANCHORED_CONFIGURATION_REGISTERED",
        "configuration_id":
            configuration.configuration_id,
        "configuration_sha256":
            configuration_digest,
        "authorization_id":
            authorization.authorization_id,
        "authorization_sha256":
            authorization_digest,
        "anchor_id":
            anchor.anchor_id,
        "anchor_sha256":
            anchor_digest,
        "signer_id":
            anchor.signer_id,
        "signer_key_id":
            anchor.signer_key_id,
        "signer_key_fingerprint":
            anchor.signer_key_fingerprint,
        "revision":
            authorization.revision,
        "anchored_assessment_sha256":
            supplied_digest,
        "revision_event_sha256":
            event_digest,
        "revision_event_sequence":
            sequence,
        "revision_checkpoint":
            dict(checkpoint),
        "idempotent_replay":
            receipt["idempotent_replay"],
        "assessed_at_utc":
            assessed.isoformat(
                timespec="microseconds"
            ),
        "configuration_signature_verified":
            True,
        "declared_anchor_reconciled":
            True,
        "local_revision_history_checked":
            True,
        "trusted_signer_key_verified":
            False,
        "independent_anchor_authenticity_verified":
            False,
        "independent_signer_identity_verified":
            False,
        "independent_signer_key_ownership_verified":
            False,
        "independent_checkpoint_custody_verified":
            False,
        "configuration_rollback_protection_verified":
            False,
        "independent_configuration_authenticity_verified":
            False,
        "source_authenticated":
            False,
        "model_eligible":
            False,
        "execution_authorized":
            False,
        "promotion_authorized":
            False,
        "release_authorized":
            False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return result



# B45C26F2 - Anchored and revision-controlled acquisition.


def acquire_registered_external_authority_provenance(
    *,
    configuration,
    authorization,
    anchor,
    expected_anchor_sha256,
    signature,
    revision_store,
    binding_id,
    authority_id,
    authority_key_id,
    request,
    registry,
):

    """Acquire authority evidence under a registered configuration.

    Preliminary local verification only.
    No independent authenticity or operational authorization.
    """

    import json
    import re

    from datetime import datetime, timezone

    def validate_digest(value):

        if (
            type(value) is not str
            or re.fullmatch(r"[0-9a-f]{64}", value) is None
        ):
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_DIGEST_INVALID"
            )

        return value

    def validate_assessment_digest(assessment):

        if type(assessment) is not dict:
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_ASSESSMENT_INVALID"
            )

        unsigned = dict(assessment)

        supplied = validate_digest(
            unsigned.pop("assessment_sha256", None)
        )

        try:

            encoded = json.dumps(
                unsigned,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            ).encode("ascii")

        except (TypeError, ValueError) as error:

            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_ENCODING_INVALID"
            ) from error

        if not hmac.compare_digest(
            hashlib.sha256(encoded).hexdigest(),
            supplied,
        ):
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_ASSESSMENT_DIGEST_MISMATCH"
            )

        return supplied

    def require_false(assessment, fields):

        for field in fields:

            if assessment.get(field) is not False:

                raise HistoricalAcquisitionError(
                    "REGISTERED_ACQUISITION_UNAUTHORIZED_STATE"
                )

    def require_match(assessment, expected):

        for field, value in expected.items():

            actual = assessment.get(field)

            if (
                type(actual) is not type(value)
                or actual != value
            ):
                raise HistoricalAcquisitionError(
                    "REGISTERED_ACQUISITION_IDENTITY_MISMATCH"
                )

    started = datetime.now(timezone.utc)

    configuration_digest = hashlib.sha256(
        canonical_authority_endpoint_configuration(
            configuration
        )
    ).hexdigest()

    authorization_digest = hashlib.sha256(
        canonical_authority_configuration_authorization(
            authorization
        )
    ).hexdigest()

    anchor_digest = hashlib.sha256(
        canonical_authority_configuration_trust_anchor(
            anchor
        )
    ).hexdigest()

    # Reject invalid routes before persistent registration.

    binding, route_assessment = (
        resolve_configured_authority_endpoint(
            configuration,
            expected_configuration_sha256=configuration_digest,
            binding_id=binding_id,
            authority_id=authority_id,
            authority_key_id=authority_key_id,
            request=request,
            registry=registry,
            assessed_at_utc=started,
        )
    )

    validate_assessment_digest(route_assessment)

    registration_arguments = {
        "configuration": configuration,
        "anchor": anchor,
        "expected_anchor_sha256": expected_anchor_sha256,
        "signature": signature,
        "revision_store": revision_store,
    }

    registration_false_fields = (
        "trusted_signer_key_verified",
        "independent_anchor_authenticity_verified",
        "independent_signer_identity_verified",
        "independent_signer_key_ownership_verified",
        "independent_checkpoint_custody_verified",
        "configuration_rollback_protection_verified",
        "independent_configuration_authenticity_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    )

    registration_identity = {
        "protocol":
            "PHX_HISTORICAL_REGISTERED_CONFIGURATION_V1",
        "status":
            "PRELIMINARY_ANCHORED_CONFIGURATION_REGISTERED",
        "configuration_id": configuration.configuration_id,
        "configuration_sha256": configuration_digest,
        "authorization_id": authorization.authorization_id,
        "authorization_sha256": authorization_digest,
        "anchor_id": anchor.anchor_id,
        "anchor_sha256": anchor_digest,
        "signer_id": anchor.signer_id,
        "signer_key_id": anchor.signer_key_id,
        "signer_key_fingerprint": anchor.signer_key_fingerprint,
        "revision": authorization.revision,
        "configuration_signature_verified": True,
        "declared_anchor_reconciled": True,
        "local_revision_history_checked": True,
    }

    def validate_registration(result, assessed):

        digest = validate_assessment_digest(result)

        require_match(
            result,
            {
                **registration_identity,
                "assessed_at_utc": assessed.isoformat(
                    timespec="microseconds"
                ),
            },
        )

        require_false(
            result,
            registration_false_fields,
        )

        if type(result.get("idempotent_replay")) is not bool:
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_REPLAY_INVALID"
            )

        sequence = result.get("revision_event_sequence")

        if type(sequence) is not int or sequence < 1:
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_SEQUENCE_INVALID"
            )

        validate_digest(
            result.get("revision_event_sha256")
        )

        checkpoint = result.get("revision_checkpoint")

        if (
            type(checkpoint) is not dict
            or set(checkpoint) != {
                "protocol",
                "archive_id",
                "event_count",
                "chain_head_sha256",
            }
            or checkpoint["protocol"]
            != "PHX_HISTORICAL_CONFIGURATION_REVISION_CHECKPOINT_V1"
            or type(checkpoint["archive_id"]) is not str
            or re.fullmatch(
                r"[0-9a-f]{32}", checkpoint["archive_id"]
            ) is None
            or type(checkpoint["event_count"]) is not int
            or checkpoint["event_count"] < sequence
        ):
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_CHECKPOINT_INVALID"
            )

        validate_digest(checkpoint["chain_head_sha256"])

        if (
            checkpoint["event_count"] == sequence
            and checkpoint["chain_head_sha256"]
            != result["revision_event_sha256"]
        ):
            raise HistoricalAcquisitionError(
                "REGISTERED_ACQUISITION_CHECKPOINT_MISMATCH"
            )

        return digest

    before = register_anchored_authority_configuration(
        authorization,
        assessed_at_utc=started,
        **registration_arguments,
    )

    before_digest = validate_registration(
        before, started
    )

    # No external request occurs before registration succeeds.

    acquired, provenance, assessment, configured = (
        acquire_configured_external_authority_provenance(
            configuration=configuration,
            expected_configuration_sha256=configuration_digest,
            binding_id=binding_id,
            authority_id=authority_id,
            authority_key_id=authority_key_id,
            request=request,
            registry=registry,
        )
    )

    completed = datetime.now(timezone.utc)

    if type(acquired) is not AcquiredHistoricalContent:
        raise HistoricalAcquisitionError(
            "REGISTERED_ACQUISITION_CONTENT_INVALID"
        )

    acquired_at = _utc(
        acquired.acquired_at_utc,
        "ACQUIRED_AT",
    )

    acquisition_assessed = _utc(
        acquired.assessed_at_utc,
        "ACQUISITION_ASSESSED_AT",
    )

    if not (
        started
        <= acquired_at
        <= acquisition_assessed
        <= completed
    ):
        raise HistoricalAcquisitionError(
            "REGISTERED_ACQUISITION_CHRONOLOGY_INVALID"
        )

    configured_digest = validate_assessment_digest(
        configured
    )

    provenance_digest = validate_assessment_digest(
        assessment
    )

    require_match(
        configured,
        {
            "protocol":
                "PHX_CONFIGURED_HISTORICAL_AUTHORITY_ACQUISITION_V1",
            "status":
                "PRELIMINARY_CONFIGURED_ACQUISITION_RECONCILED",
            "configuration_id": configuration.configuration_id,
            "configuration_sha256": configuration_digest,
            "binding_id": binding.binding_id,
            "authority_id": authority_id,
            "authority_key_id": authority_key_id,
            "authority_key_fingerprint":
                binding.authority_key_fingerprint,
            "endpoint": binding.endpoint,
            "provider_id": binding.provider_id,
            "channel_id": binding.channel_id,
            "acquisition_reference":
                binding.acquisition_reference,
            "acquisition_id": acquired.acquisition_id,
            "original_content_sha256":
                acquired.original_content_sha256,
            "provenance_assessment_sha256":
                provenance_digest,
            "declared_configuration_reconciled": True,
        },
    )

    require_false(
        configured,
        (
            "independent_configuration_authenticity_verified",
            "independent_authority_verified",
            "independent_key_pin_verified",
            "external_provider_authenticated",
            "external_channel_authenticated",
            "independent_acquisition_verified",
            "source_authenticated",
            "model_eligible",
            "execution_authorized",
            "promotion_authorized",
            "release_authorized",
        ),
    )

    require_false(
        assessment,
        (
            "external_provider_authenticated",
            "external_channel_authenticated",
            "independent_acquisition_verified",
            "independent_authority_verified",
            "independent_revocation_status_verified",
            "trusted_signing_time_verified",
            "independent_custody_verified",
            "source_authenticated",
            "model_eligible",
            "execution_authorized",
            "promotion_authorized",
            "release_authorized",
        ),
    )

    if (
        acquired.acquisition_id != request.acquisition_id
        or acquired.declared_source_id != authority_id
        or acquired.source_reference != binding.endpoint
        or hashlib.sha256(
            acquired.original_content
        ).hexdigest() != acquired.original_content_sha256
        or acquired.original_content_sha256
        != request.expected_content_sha256
    ):
        raise HistoricalAcquisitionError(
            "REGISTERED_ACQUISITION_CONTENT_MISMATCH"
        )

    # Recheck signature, validity and current revision after acquisition.

    after = register_anchored_authority_configuration(
        authorization,
        assessed_at_utc=completed,
        **registration_arguments,
    )

    after_digest = validate_registration(
        after, completed
    )

    if (
        after["idempotent_replay"] is not True
        or after["revision_event_sequence"]
        != before["revision_event_sequence"]
        or after["revision_event_sha256"]
        != before["revision_event_sha256"]
        or after["revision_checkpoint"]["archive_id"]
        != before["revision_checkpoint"]["archive_id"]
        or after["revision_checkpoint"]["event_count"]
        < before["revision_checkpoint"]["event_count"]
    ):
        raise HistoricalAcquisitionError(
            "REGISTERED_ACQUISITION_REVISION_CHANGED"
        )

    result = {
        "protocol":
            "PHX_REGISTERED_HISTORICAL_AUTHORITY_ACQUISITION_V1",
        "status":
            "PRELIMINARY_REGISTERED_ACQUISITION_RECONCILED",
        "configuration_id":
            configuration.configuration_id,
        "configuration_sha256":
            configuration_digest,
        "authorization_sha256":
            authorization_digest,
        "anchor_sha256":
            anchor_digest,
        "revision":
            authorization.revision,
        "binding_id":
            binding.binding_id,
        "authority_id":
            authority_id,
        "authority_key_id":
            authority_key_id,
        "acquisition_id":
            acquired.acquisition_id,
        "original_content_sha256":
            acquired.original_content_sha256,
        "registration_before_sha256":
            before_digest,
        "registration_after_sha256":
            after_digest,
        "configured_acquisition_sha256":
            configured_digest,
        "provenance_assessment_sha256":
            provenance_digest,
        "revision_event_sha256":
            after["revision_event_sha256"],
        "revision_checkpoint":
            dict(after["revision_checkpoint"]),
        "started_at_utc":
            started.isoformat(timespec="microseconds"),
        "completed_at_utc":
            completed.isoformat(timespec="microseconds"),
        "configuration_signature_verified":
            True,
        "declared_anchor_reconciled":
            True,
        "local_revision_history_checked":
            True,
        "revision_rechecked_after_acquisition":
            True,
        "trusted_signer_key_verified":
            False,
        "independent_anchor_authenticity_verified":
            False,
        "independent_signer_identity_verified":
            False,
        "independent_signer_key_ownership_verified":
            False,
        "independent_checkpoint_custody_verified":
            False,
        "configuration_rollback_protection_verified":
            False,
        "independent_configuration_authenticity_verified":
            False,
        "independent_acquisition_verified":
            False,
        "independent_authority_verified":
            False,
        "independent_key_pin_verified":
            False,
        "external_provider_authenticated":
            False,
        "external_channel_authenticated":
            False,
        "source_authenticated":
            False,
        "model_eligible":
            False,
        "execution_authorized":
            False,
        "promotion_authorized":
            False,
        "release_authorized":
            False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return (
        acquired,
        provenance,
        assessment,
        configured,
        result,
    )
