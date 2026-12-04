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
