"""Offline tests for controlled historical evidence intake."""

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from Core.historical_evidence_acquisition import (
    AcquiredHistoricalContent,
    HistoricalAcquisitionError,
    acquire_historical_content,
)


NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)

CONTENT = b"original historical evidence"

DIGEST = hashlib.sha256(CONTENT).hexdigest()


def acquire(**changes):
    values = {
        "acquisition_id": "ACQ-001",
        "declared_source_id": "SOURCE-001",
        "source_reference": "https://example.invalid/evidence",
        "original_content": CONTENT,
        "acquired_at_utc": NOW,
        "assessed_at_utc": NOW,
        "expected_content_sha256": DIGEST,
    }

    values.update(changes)

    return acquire_historical_content(**values)


def test_valid_acquisition():
    result = acquire()

    assert type(result) is AcquiredHistoricalContent
    assert result.acquisition_id == "ACQ-001"
    assert result.declared_source_id == "SOURCE-001"
    assert result.original_content == CONTENT
    assert result.original_content_sha256 == DIGEST
    assert result.expected_content_sha256 == DIGEST
    assert result.expected_digest_matched is True
    assert result.content_size == len(CONTENT)


def test_missing_expected_digest_is_not_verification():
    result = acquire(expected_content_sha256=None)

    assert result.original_content_sha256 == DIGEST
    assert result.expected_digest_matched is False
    assert result.source_authenticated is False


def test_original_binary_content_preserved():
    raw = bytes(range(256))

    result = acquire(
        original_content=raw,
        expected_content_sha256=hashlib.sha256(raw).hexdigest(),
    )

    assert result.original_content == raw
    assert result.content_size == 256


def test_tampered_content_rejected():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_CONTENT_DIGEST_MISMATCH",
    ):
        acquire(original_content=CONTENT + b"tampered")


@pytest.mark.parametrize(
    "value",
    ["", "a" * 63, "g" * 64, "A" * 64, True, 123],
)
def test_invalid_expected_digest(value):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_EXPECTED_DIGEST_INVALID",
    ):
        acquire(expected_content_sha256=value)


@pytest.mark.parametrize(
    "value",
    [None, "text", bytearray(CONTENT), memoryview(CONTENT)],
)
def test_invalid_content_type(value):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_CONTENT_TYPE_INVALID",
    ):
        acquire(original_content=value)


def test_empty_content_rejected():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_CONTENT_EMPTY",
    ):
        acquire(original_content=b"")


def test_exact_size_limit_accepted():
    result = acquire(max_content_bytes=len(CONTENT))

    assert result.content_size == len(CONTENT)


def test_excess_size_rejected():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_CONTENT_TOO_LARGE",
    ):
        acquire(max_content_bytes=len(CONTENT) - 1)


@pytest.mark.parametrize(
    "value",
    [0, -1, True, 1.5, 16 * 1024 * 1024 + 1],
)
def test_invalid_size_limit(value):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_SIZE_LIMIT_INVALID",
    ):
        acquire(max_content_bytes=value)


@pytest.mark.parametrize(
    "field,error",
    [
        ("acquisition_id", "ACQUISITION_ID_INVALID"),
        ("declared_source_id", "ACQUISITION_SOURCE_ID_INVALID"),
    ],
)
@pytest.mark.parametrize(
    "value",
    ["", "invalid identity", "../source", True, "a" * 257],
)
def test_invalid_identity(field, error, value):
    with pytest.raises(
        HistoricalAcquisitionError,
        match=error,
    ):
        acquire(**{field: value})


@pytest.mark.parametrize(
    "value",
    ["", " leading", "trailing ", "a\nb", "a" * 2049, None],
)
def test_invalid_source_reference(value):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_SOURCE_REFERENCE_INVALID",
    ):
        acquire(source_reference=value)


def test_future_acquisition_rejected():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_TIME_IN_FUTURE",
    ):
        acquire(acquired_at_utc=NOW + timedelta(seconds=1))


@pytest.mark.parametrize(
    "field,error",
    [
        ("acquired_at_utc", "ACQUISITION_ACQUIRED_TIME_INVALID"),
        ("assessed_at_utc", "ACQUISITION_ASSESSED_TIME_INVALID"),
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        None,
        NOW.replace(tzinfo=None),
        NOW.astimezone(timezone(timedelta(hours=1))),
        "2026-12-04",
    ],
)
def test_invalid_timestamp(field, error, value):
    with pytest.raises(
        HistoricalAcquisitionError,
        match=error,
    ):
        acquire(**{field: value})


def test_valid_earlier_acquisition():
    result = acquire(
        acquired_at_utc=NOW - timedelta(days=1),
    )

    assert result.acquired_at_utc < result.assessed_at_utc


def test_result_is_immutable():
    result = acquire()

    with pytest.raises(FrozenInstanceError):
        result.original_content = b"changed"


@pytest.mark.parametrize(
    "expected",
    [None, DIGEST],
)
def test_acquisition_never_authorizes_trading(expected):
    result = acquire(expected_content_sha256=expected)

    assert result.source_authenticated is False
    assert result.independent_acquisition_verified is False
    assert result.model_eligible is False
    assert result.execution_authorized is False
    assert result.promotion_authorized is False
    assert result.release_authorized is False



# B45C22G2 - Economic evidence store integration

from dataclasses import replace

from Core.historical_evidence_acquisition import (
    append_acquired_historical_observation,
)

from Database.economic_evidence_store import (
    EconomicEvidenceStore,
    EconomicEvidenceError,
    DuplicateEconomicEvidenceError,
)


@pytest.fixture
def acquisition_store(tmp_path):
    store = EconomicEvidenceStore(
        tmp_path / "economic_evidence.sqlite"
    )

    try:
        yield store
    finally:
        store.connection.close()


def append_observation(store, **changes):
    values = {
        "store": store,
        "acquisition": acquire(),
        "canonical_symbol": "EURUSD",
        "broker_symbol": "EURUSD",
        "evidence_type": "spread",
        "value": "0.00012",
        "unit": "price_unit",
        "valid_from_utc": NOW - timedelta(days=2),
        "valid_until_utc": NOW - timedelta(days=1),
        "timeframe": "1h",
    }

    values.update(changes)

    return append_acquired_historical_observation(
        **values
    )


def test_import_historical_observation(acquisition_store):
    record = append_observation(acquisition_store)

    assert record.canonical_symbol == "EURUSD"
    assert record.broker_symbol == "EURUSD"
    assert record.evidence_scope == "HISTORICAL"
    assert record.evidence_type == "spread"
    assert record.value == "0.00012"
    assert record.unit == "price_unit"
    assert record.timeframe == "1h"
    assert record.source == "SOURCE-001"
    assert record.source_reference == (
        "https://example.invalid/evidence"
    )
    assert record.original_content_sha256 == DIGEST
    assert record.acquired_at_utc == NOW

    assert acquisition_store.get_record(
        record.evidence_id
    ) == record


def test_import_never_promotes_evidence(acquisition_store):
    record = append_observation(acquisition_store)

    assert record.verification_status == "UNVERIFIED"
    assert record.verified_at_utc is None
    assert record.verified_by is None
    assert record.to_model_evidence().verified is False


def test_import_without_expected_digest(acquisition_store):
    record = append_observation(
        acquisition_store,
        acquisition=acquire(
            expected_content_sha256=None
        ),
    )

    assert record.original_content_sha256 == DIGEST
    assert record.verification_status == "UNVERIFIED"


def test_import_survives_reopen(tmp_path):
    path = tmp_path / "persistent_evidence.sqlite"

    first = EconomicEvidenceStore(path)

    try:
        record = append_observation(first)
    finally:
        first.connection.close()

    second = EconomicEvidenceStore(path)

    try:
        recovered = second.get_record(
            record.evidence_id
        )

        assert recovered == record
        assert recovered.verification_status == "UNVERIFIED"
        assert recovered.original_content_sha256 == DIGEST
    finally:
        second.connection.close()


def test_import_duplicate_rejected(acquisition_store):
    append_observation(acquisition_store)

    with pytest.raises(DuplicateEconomicEvidenceError):
        append_observation(acquisition_store)

    assert len(
        acquisition_store.list_records()
    ) == 1


@pytest.mark.parametrize(
    "changes,error",
    [
        (
            {"original_content": b"tampered"},
            "ACQUISITION_CONTENT_DIGEST_MISMATCH",
        ),
        (
            {"original_content_sha256": "0" * 64},
            "ACQUISITION_RESULT_DIGEST_MISMATCH",
        ),
        (
            {"expected_digest_matched": False},
            "ACQUISITION_RESULT_DIGEST_STATUS_MISMATCH",
        ),
    ],
)
def test_import_tampered_acquisition(
    acquisition_store, changes, error
):
    altered = replace(acquire(), **changes)

    with pytest.raises(
        HistoricalAcquisitionError,
        match=error,
    ):
        append_observation(
            acquisition_store,
            acquisition=altered,
        )

    assert not acquisition_store.list_records()


def test_import_invalid_store():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_STORE_INVALID",
    ):
        append_observation(object())


def test_import_invalid_acquisition(acquisition_store):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_RESULT_INVALID",
    ):
        append_observation(
            acquisition_store,
            acquisition=object(),
        )

    assert not acquisition_store.list_records()


def test_import_reversed_interval(acquisition_store):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_VALIDITY_INTERVAL_INVALID",
    ):
        append_observation(
            acquisition_store,
            valid_from_utc=NOW,
            valid_until_utc=NOW - timedelta(days=1),
        )

    assert not acquisition_store.list_records()


def test_import_future_period_rejected(acquisition_store):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_HISTORICAL_PERIOD_IN_FUTURE",
    ):
        append_observation(
            acquisition_store,
            valid_until_utc=NOW + timedelta(seconds=1),
        )

    assert not acquisition_store.list_records()


def test_import_period_boundary(acquisition_store):
    record = append_observation(
        acquisition_store,
        valid_until_utc=NOW,
    )

    assert record.valid_until_utc == record.acquired_at_utc


@pytest.mark.parametrize(
    "changes",
    [
        {"unit": "unsupported_unit"},
        {"value": "-0.01"},
    ],
)
def test_import_preserves_store_validation(
    acquisition_store, changes
):
    with pytest.raises(EconomicEvidenceError):
        append_observation(
            acquisition_store,
            **changes,
        )

    assert not acquisition_store.list_records()


def test_import_currency_conversion(acquisition_store):
    record = append_observation(
        acquisition_store,
        evidence_type="currency_conversion",
        value="1.08",
        unit="target_currency_per_source_currency",
        currency="USD",
        from_currency="EUR",
        to_currency="USD",
        timeframe=None,
    )

    assert record.value == "1.08"
    assert record.currency == "USD"
    assert record.from_currency == "EUR"
    assert record.to_currency == "USD"
    assert record.verification_status == "UNVERIFIED"


# B45C22I2 - Integrated historical content preservation.

from Core.historical_evidence_acquisition import (
    archive_acquired_historical_content,
    append_archived_historical_observation,
)

from Database.historical_content_archive import (
    HistoricalContentArchive,
    HistoricalContentArchiveError,
    HistoricalContentReceipt,
)


@pytest.fixture
def integrated_content_archive(tmp_path):
    return HistoricalContentArchive.initialize(
        tmp_path / "integrated_archive"
    )


def append_integrated_observation(
    archive, store, **changes
):
    options = {
        "archive": archive,
        "store": store,
        "acquisition": acquire(),
        "canonical_symbol": "EURUSD",
        "broker_symbol": "EURUSD",
        "evidence_type": 'spread',
        "value": "0.00012",
        "unit": "price_unit",
        "valid_from_utc": NOW - timedelta(days=2),
        "valid_until_utc": NOW - timedelta(days=1),
        "timeframe": "1h",
    }

    options.update(changes)

    return append_archived_historical_observation(
        **options
    )


def test_integrated_archive_acquisition(
    integrated_content_archive,
):
    acquisition = acquire()

    receipt = archive_acquired_historical_content(
        archive=integrated_content_archive,
        acquisition=acquisition,
    )

    assert type(receipt) is HistoricalContentReceipt

    assert receipt.content_sha256 == (
        acquisition.original_content_sha256
    )

    assert receipt.content_size == len(
        acquisition.original_content
    )

    assert integrated_content_archive.retrieve(
        receipt.content_sha256
    ) == acquisition.original_content


def test_integrated_archive_without_expected_digest(
    integrated_content_archive,
):
    acquisition = acquire(
        expected_content_sha256=None
    )

    receipt = archive_acquired_historical_content(
        archive=integrated_content_archive,
        acquisition=acquisition,
    )

    assert receipt.content_sha256 == (
        acquisition.original_content_sha256
    )

    assert receipt.source_authenticated is False


def test_integrated_archive_invalid_type():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_ARCHIVE_INVALID",
    ):
        archive_acquired_historical_content(
            archive=None,
            acquisition=acquire(),
        )


def test_integrated_archive_invalid_acquisition(
    integrated_content_archive,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_RESULT_INVALID",
    ):
        archive_acquired_historical_content(
            archive=integrated_content_archive,
            acquisition=None,
        )


def test_integrated_archive_forged_digest(
    integrated_content_archive, tmp_path
):
    acquisition = replace(
        acquire(),
        original_content_sha256="0" * 64,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_ARCHIVE_RESULT_MISMATCH",
    ):
        archive_acquired_historical_content(
            archive=integrated_content_archive,
            acquisition=acquisition,
        )

    assert not list(
        (tmp_path / "integrated_archive").iterdir()
    )


def test_integrated_archive_forged_digest_status(
    integrated_content_archive,
):
    acquisition = replace(
        acquire(),
        expected_digest_matched=False,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_ARCHIVE_RESULT_MISMATCH",
    ):
        archive_acquired_historical_content(
            archive=integrated_content_archive,
            acquisition=acquisition,
        )


def test_integrated_archive_receipt_mismatch(
    integrated_content_archive, monkeypatch
):
    def invalid_receipt(self, *args, **kwargs):
        return HistoricalContentReceipt(
            "0" * 64, 1
        )

    monkeypatch.setattr(
        HistoricalContentArchive,
        "store",
        invalid_receipt,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_ARCHIVE_RECEIPT_MISMATCH",
    ):
        archive_acquired_historical_content(
            archive=integrated_content_archive,
            acquisition=acquire(),
        )


def test_integrated_archive_recovery_mismatch(
    integrated_content_archive, monkeypatch
):
    acquisition = acquire()

    receipt = integrated_content_archive.store(
        acquisition.original_content
    )

    monkeypatch.setattr(
        HistoricalContentArchive,
        "store",
        lambda self, *args, **kwargs: receipt,
    )

    monkeypatch.setattr(
        HistoricalContentArchive,
        "retrieve",
        lambda self, *args, **kwargs: b"wrong content",
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_ARCHIVE_CONTENT_MISMATCH",
    ):
        archive_acquired_historical_content(
            archive=integrated_content_archive,
            acquisition=acquisition,
        )


def test_integrated_observation_and_content(
    integrated_content_archive,
    acquisition_store,
):
    observation, receipt = append_integrated_observation(
        integrated_content_archive,
        acquisition_store,
    )

    assert observation.original_content_sha256 == (
        receipt.content_sha256
    )

    assert observation.verification_status == "UNVERIFIED"

    assert integrated_content_archive.retrieve(
        receipt.content_sha256
    ) == acquire().original_content


def test_integrated_content_survives_reopen(
    integrated_content_archive,
    acquisition_store,
    tmp_path,
):
    observation, receipt = append_integrated_observation(
        integrated_content_archive,
        acquisition_store,
    )

    reopened = HistoricalContentArchive(
        tmp_path / "integrated_archive"
    )

    assert reopened.retrieve(
        observation.original_content_sha256
    ) == acquire().original_content

    assert receipt.content_sha256 == (
        observation.original_content_sha256
    )


def test_integrated_invalid_store_no_archive_write(
    integrated_content_archive, tmp_path
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_STORE_INVALID",
    ):
        append_integrated_observation(
            integrated_content_archive,
            None,
        )

    assert not list(
        (tmp_path / "integrated_archive").iterdir()
    )


def test_integrated_archive_failure_blocks_append(
    integrated_content_archive,
    acquisition_store,
    monkeypatch,
):
    before = tuple(
        acquisition_store.list_records()
    )

    def fail_archive(self, *args, **kwargs):
        raise HistoricalContentArchiveError(
            "SYNTHETIC_ARCHIVE_FAILURE"
        )

    monkeypatch.setattr(
        HistoricalContentArchive,
        "store",
        fail_archive,
    )

    with pytest.raises(
        HistoricalContentArchiveError,
        match="SYNTHETIC_ARCHIVE_FAILURE",
    ):
        append_integrated_observation(
            integrated_content_archive,
            acquisition_store,
        )

    assert tuple(
        acquisition_store.list_records()
    ) == before


def test_integrated_tampered_archive_blocks_append(
    integrated_content_archive,
    acquisition_store,
    tmp_path,
):
    acquisition = acquire()

    receipt = integrated_content_archive.store(
        acquisition.original_content
    )

    path = (
        tmp_path
        / "integrated_archive"
        / (receipt.content_sha256 + ".bin")
    )

    path.write_bytes(b"tampered")

    before = tuple(
        acquisition_store.list_records()
    )

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_INTEGRITY_FAILURE",
    ):
        append_integrated_observation(
            integrated_content_archive,
            acquisition_store,
        )

    assert tuple(
        acquisition_store.list_records()
    ) == before

    assert path.read_bytes() == b"tampered"


def test_integrated_rejected_observation_keeps_content(
    integrated_content_archive,
    acquisition_store,
):
    acquisition = acquire()

    before = tuple(
        acquisition_store.list_records()
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="ACQUISITION_VALIDITY_INTERVAL_INVALID",
    ):
        append_integrated_observation(
            integrated_content_archive,
            acquisition_store,
            valid_from_utc=NOW,
            valid_until_utc=NOW - timedelta(days=1),
        )

    assert tuple(
        acquisition_store.list_records()
    ) == before

    assert integrated_content_archive.retrieve(
        acquisition.original_content_sha256
    ) == acquisition.original_content


def test_integrated_receipt_never_authorizes_trading(
    integrated_content_archive,
    acquisition_store,
):
    observation, receipt = append_integrated_observation(
        integrated_content_archive,
        acquisition_store,
    )

    assert observation.verification_status == "UNVERIFIED"
    assert receipt.independent_custody_verified is False
    assert receipt.source_authenticated is False
    assert receipt.model_eligible is False
    assert receipt.execution_authorized is False
    assert receipt.promotion_authorized is False
    assert receipt.release_authorized is False


# B45C22J2 - Offline external acquisition contract tests.

from Core.historical_evidence_acquisition import (
    ExternalHistoricalAcquisitionRequest,
    ExternalHistoricalAcquisitionResponse,
    validate_external_historical_request,
    acquire_external_historical_content,
)

EXTERNAL_TEST_ENDPOINT = (
    "https://example.invalid/historical-evidence"
)

EXTERNAL_TEST_ALLOWLIST = frozenset({
    EXTERNAL_TEST_ENDPOINT
})


def external_test_request(**changes):
    options = {
        "acquisition_id": "EXT-001",
        "declared_source_id": "SOURCE-001",
        "endpoint": EXTERNAL_TEST_ENDPOINT,
        "expected_content_sha256": (
            acquire().original_content_sha256
        ),
        "max_content_bytes": 1024,
        "timeout_seconds": 10,
    }

    options.update(changes)

    return ExternalHistoricalAcquisitionRequest(
        **options
    )


def external_test_transport(request):
    return ExternalHistoricalAcquisitionResponse(
        endpoint=request.endpoint,
        status_code=200,
        original_content=acquire().original_content,
    )


def external_test_acquire(**changes):
    options = {
        "request": external_test_request(),
        "approved_endpoints": EXTERNAL_TEST_ALLOWLIST,
        "transport": external_test_transport,
    }

    options.update(changes)

    return acquire_external_historical_content(
        **options
    )


def test_external_contract_valid_request():
    request = external_test_request()

    assert validate_external_historical_request(
        request,
        approved_endpoints=EXTERNAL_TEST_ALLOWLIST,
    ) is request


def test_external_contract_valid_acquisition():
    result = external_test_acquire()

    assert result.original_content == (
        acquire().original_content
    )

    assert result.original_content_sha256 == (
        acquire().original_content_sha256
    )

    assert result.source_reference == (
        EXTERNAL_TEST_ENDPOINT
    )

    assert result.expected_digest_matched is True

    assert result.acquired_at_utc <= (
        result.assessed_at_utc
    )


def test_external_contract_without_expected_digest():
    result = external_test_acquire(
        request=external_test_request(
            expected_content_sha256=None
        )
    )

    assert result.expected_digest_matched is False
    assert result.source_authenticated is False


def test_external_contract_invalid_request():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_REQUEST_INVALID",
    ):
        external_test_acquire(request=None)


@pytest.mark.parametrize("allowlist", [
    None,
    set(),
    frozenset(),
    frozenset({1}),
    [EXTERNAL_TEST_ENDPOINT],
])
def test_external_contract_invalid_allowlist(allowlist):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_ALLOWLIST_INVALID",
    ):
        external_test_acquire(
            approved_endpoints=allowlist
        )


def test_external_contract_unapproved_endpoint():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_NOT_APPROVED",
    ):
        external_test_acquire(
            approved_endpoints=frozenset({
                "https://other.invalid/evidence"
            })
        )


@pytest.mark.parametrize("endpoint", [
    "http://example.invalid/evidence",
    "ftp://example.invalid/evidence",
    "https://user@example.invalid/evidence",
    "https://user:password@example.invalid/evidence",
    "https://example.invalid:8443/evidence",
    "https://example.invalid:invalid/evidence",
    "https://example.invalid/evidence?token=secret",
    "https://example.invalid/evidence#fragment",
    "https://example.invalid/evidence?",
    "https://example.invalid/evidence#",
    "https:///evidence",
    "https://example.invalid/a b",
    "https://example.invalid/a" + chr(92) + "b",
    "https://example.invalid/a" + chr(10) + "b",
])
def test_external_contract_invalid_endpoint(endpoint):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_INVALID",
    ):
        external_test_acquire(
            request=external_test_request(
                endpoint=endpoint
            ),
            approved_endpoints=frozenset({
                endpoint
            }),
        )


@pytest.mark.parametrize("identity_field", [
    "acquisition_id",
    "declared_source_id",
])
@pytest.mark.parametrize("value", [
    "",
    None,
    "invalid identity",
])
def test_external_contract_invalid_identity(
    identity_field, value
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_IDENTITY_INVALID",
    ):
        external_test_acquire(
            request=external_test_request(
                **{identity_field: value}
            )
        )


@pytest.mark.parametrize("limit", [
    0,
    -1,
    True,
    1.5,
    16 * 1024 * 1024 + 1,
])
def test_external_contract_invalid_content_limit(limit):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_CONTENT_LIMIT_INVALID",
    ):
        external_test_acquire(
            request=external_test_request(
                max_content_bytes=limit
            )
        )


@pytest.mark.parametrize("timeout", [
    0,
    -1,
    True,
    1.5,
    61,
])
def test_external_contract_invalid_timeout(timeout):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_TIMEOUT_INVALID",
    ):
        external_test_acquire(
            request=external_test_request(
                timeout_seconds=timeout
            )
        )


@pytest.mark.parametrize("digest", [
    "",
    "0" * 63,
    "G" * 64,
    "A" * 64,
    123,
])
def test_external_contract_invalid_digest(digest):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_EXPECTED_DIGEST_INVALID",
    ):
        external_test_acquire(
            request=external_test_request(
                expected_content_sha256=digest
            )
        )


def test_external_contract_invalid_transport():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_TRANSPORT_INVALID",
    ):
        external_test_acquire(transport=None)


def test_external_contract_transport_failure():
    def failed_transport(request):
        raise OSError("Synthetic transport failure")

    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_TRANSPORT_FAILURE",
    ):
        external_test_acquire(
            transport=failed_transport
        )


def test_external_contract_invalid_response():
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_RESPONSE_INVALID",
    ):
        external_test_acquire(
            transport=lambda request: None
        )


def test_external_contract_endpoint_mismatch():
    def wrong_endpoint(request):
        return ExternalHistoricalAcquisitionResponse(
            endpoint="https://other.invalid/evidence",
            status_code=200,
            original_content=acquire().original_content,
        )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_RESPONSE_ENDPOINT_MISMATCH",
    ):
        external_test_acquire(
            transport=wrong_endpoint
        )


@pytest.mark.parametrize("status_code", [
    201,
    204,
    206,
    301,
    302,
    401,
    404,
    429,
    500,
    True,
    "200",
])
def test_external_contract_invalid_response_status(
    status_code
):
    def wrong_status(request):
        return ExternalHistoricalAcquisitionResponse(
            endpoint=request.endpoint,
            status_code=status_code,
            original_content=acquire().original_content,
        )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_RESPONSE_STATUS_INVALID",
    ):
        external_test_acquire(
            transport=wrong_status
        )


def test_external_contract_content_limit_boundary():
    result = external_test_acquire(
        request=external_test_request(
            max_content_bytes=len(
                acquire().original_content
            )
        )
    )

    assert result.content_size == len(
        acquire().original_content
    )


def test_external_contract_excess_content():
    with pytest.raises(HistoricalAcquisitionError):
        external_test_acquire(
            request=external_test_request(
                max_content_bytes=1
            )
        )


def test_external_contract_tampered_content():
    def tampered_transport(request):
        return ExternalHistoricalAcquisitionResponse(
            endpoint=request.endpoint,
            status_code=200,
            original_content=b"tampered",
        )

    with pytest.raises(HistoricalAcquisitionError):
        external_test_acquire(
            transport=tampered_transport
        )


def test_external_contract_empty_content():
    def empty_transport(request):
        return ExternalHistoricalAcquisitionResponse(
            endpoint=request.endpoint,
            status_code=200,
            original_content=b"",
        )

    with pytest.raises(HistoricalAcquisitionError):
        external_test_acquire(
            transport=empty_transport
        )


def test_external_contract_unapproved_request_no_call():
    calls = []

    def recording_transport(request):
        calls.append(request)
        return external_test_transport(request)

    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_NOT_APPROVED",
    ):
        external_test_acquire(
            approved_endpoints=frozenset({
                "https://other.invalid/evidence"
            }),
            transport=recording_transport,
        )

    assert calls == []


def test_external_contract_transport_called_once():
    calls = []

    def recording_transport(request):
        calls.append(request)
        return external_test_transport(request)

    request = external_test_request()

    external_test_acquire(
        request=request,
        transport=recording_transport,
    )

    assert calls == [request]


def test_external_contract_no_authorization():
    result = external_test_acquire()

    assert result.source_authenticated is False
    assert result.independent_acquisition_verified is False
    assert result.model_eligible is False
    assert result.execution_authorized is False
    assert result.promotion_authorized is False
    assert result.release_authorized is False


def test_external_contract_archive_and_observation(
    integrated_content_archive,
    acquisition_store,
):
    acquisition = external_test_acquire()

    observation, receipt = append_integrated_observation(
        integrated_content_archive,
        acquisition_store,
        acquisition=acquisition,
    )

    assert observation.verification_status == "UNVERIFIED"

    assert observation.original_content_sha256 == (
        acquisition.original_content_sha256
    )

    assert receipt.content_sha256 == (
        observation.original_content_sha256
    )

    assert integrated_content_archive.retrieve(
        receipt.content_sha256
    ) == acquisition.original_content

    assert receipt.source_authenticated is False


# B45C22K2 - Protected HTTPS transport offline tests.

import socket as transport_socket
import ssl as transport_ssl
import http.client as transport_http
import time as transport_time

from unittest.mock import Mock as TransportMock

from Core.historical_evidence_acquisition import (
    ProtectedHistoricalHTTPSTransport,
    _resolve_external_public_addresses,
    _external_remaining_time,
)


def https_test_dns_record(address):
    if ":" in address:
        family = transport_socket.AF_INET6
        sockaddr = (address, 443, 0, 0)
    else:
        family = transport_socket.AF_INET
        sockaddr = (address, 443)

    return (
        family,
        transport_socket.SOCK_STREAM,
        transport_socket.IPPROTO_TCP,
        "",
        sockaddr,
    )


@pytest.fixture
def https_test_environment(monkeypatch):
    content = acquire().original_content

    dns = TransportMock(
        return_value=[
            https_test_dns_record("8.8.8.8")
        ]
    )

    raw = TransportMock()
    raw.getpeername.return_value = ("8.8.8.8", 443)

    tls = TransportMock()

    context = TransportMock()
    context.wrap_socket.return_value = tls

    response = TransportMock()
    response.status = 200

    headers = [
        ("Content-Length", str(len(content))),
    ]

    response.getheaders.return_value = headers

    def getheader(name):
        values = [
            value
            for key, value in response.getheaders.return_value
            if key.lower() == name.lower()
        ]

        return ", ".join(values) if values else None

    response.getheader.side_effect = getheader

    response.read1.side_effect = [content]

    connection = TransportMock()
    connection.getresponse.return_value = response

    socket_factory = TransportMock(return_value=raw)
    context_factory = TransportMock(return_value=context)

    connection_factory = TransportMock(
        return_value=connection
    )

    monkeypatch.setattr(
        transport_socket,
        "getaddrinfo",
        dns,
    )

    monkeypatch.setattr(
        transport_socket,
        "socket",
        socket_factory,
    )

    monkeypatch.setattr(
        transport_ssl,
        "create_default_context",
        context_factory,
    )

    monkeypatch.setattr(
        transport_http,
        "HTTPSConnection",
        connection_factory,
    )

    return {
        "content": content,
        "dns": dns,
        "raw": raw,
        "tls": tls,
        "context": context,
        "response": response,
        "connection": connection,
        "socket_factory": socket_factory,
        "context_factory": context_factory,
        "connection_factory": connection_factory,
    }


def https_test_execute(**changes):
    request = changes.pop(
        "request", external_test_request()
    )

    allowlist = changes.pop(
        "approved_endpoints",
        EXTERNAL_TEST_ALLOWLIST,
    )

    assert not changes

    transport = ProtectedHistoricalHTTPSTransport(
        approved_endpoints=allowlist,
    )

    return transport(request)


def test_https_transport_valid_response(
    https_test_environment,
):
    env = https_test_environment

    result = https_test_execute()

    assert result.endpoint == EXTERNAL_TEST_ENDPOINT
    assert result.status_code == 200
    assert result.original_content == env["content"]

    env["raw"].connect.assert_called_once_with(
        ("8.8.8.8", 443)
    )

    env["dns"].assert_called_once()

    env["response"].close.assert_called_once()
    env["connection"].close.assert_called_once()
    env["tls"].close.assert_called_once()


def test_https_transport_tls_configuration(
    https_test_environment,
):
    env = https_test_environment

    https_test_execute()

    context = env["context"]

    assert context.minimum_version == (
        transport_ssl.TLSVersion.TLSv1_2
    )

    assert context.check_hostname is True

    assert context.verify_mode == (
        transport_ssl.CERT_REQUIRED
    )

    context.wrap_socket.assert_called_once_with(
        env["raw"],
        server_hostname="example.invalid",
    )

    assert env["connection"].sock is env["tls"]
    assert env["connection"].auto_open is False


def test_https_transport_read_only_request(
    https_test_environment,
):
    env = https_test_environment

    https_test_execute()

    args, kwargs = (
        env["connection"].request.call_args
    )

    assert args == (
        "GET",
        "/historical-evidence",
    )

    headers = kwargs["headers"]

    assert headers["Host"] == "example.invalid"
    assert headers["Accept-Encoding"] == "identity"
    assert headers["Connection"] == "close"

    forbidden = {
        "authorization",
        "proxy-authorization",
        "cookie",
    }

    assert not forbidden.intersection(
        key.lower() for key in headers
    )


@pytest.mark.parametrize("address", [
    "127.0.0.1",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.169.254",
    "100.64.0.1",
    "0.0.0.0",
    "224.0.0.1",
    "240.0.0.1",
    "192.0.2.1",
    "::1",
    "::",
    "fe80::1",
    "fc00::1",
    "ff02::1",
    "::ffff:8.8.8.8",
    "2002:0808:0808::1",
])
def test_https_transport_nonpublic_dns(
    https_test_environment,
    address,
):
    env = https_test_environment

    env["dns"].return_value = [
        https_test_dns_record(address)
    ]

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_NONPUBLIC_ADDRESS_REJECTED",
    ):
        https_test_execute()

    env["socket_factory"].assert_not_called()


def test_https_transport_mixed_dns_rejected(
    https_test_environment,
):
    env = https_test_environment

    env["dns"].return_value = [
        https_test_dns_record("8.8.8.8"),
        https_test_dns_record("127.0.0.1"),
    ]

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_NONPUBLIC_ADDRESS_REJECTED",
    ):
        https_test_execute()

    env["socket_factory"].assert_not_called()


def test_https_transport_duplicate_dns_addresses(
    https_test_environment,
):
    env = https_test_environment

    record = https_test_dns_record("8.8.8.8")

    env["dns"].return_value = [
        record,
        record,
    ]

    addresses = (
        _resolve_external_public_addresses(
            "example.invalid"
        )
    )

    assert len(addresses) == 1


def test_https_transport_public_ipv6_resolution(
    https_test_environment,
):
    env = https_test_environment

    address = "2606:4700:4700::1111"

    env["dns"].return_value = [
        https_test_dns_record(address)
    ]

    addresses = (
        _resolve_external_public_addresses(
            "example.invalid"
        )
    )

    assert addresses == (
        (
            transport_socket.AF_INET6,
            (address, 443, 0, 0),
        ),
    )


def test_https_transport_dns_failure(
    https_test_environment,
):
    env = https_test_environment

    env["dns"].side_effect = OSError(
        "Synthetic DNS failure"
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_DNS_RESOLUTION_FAILED",
    ):
        https_test_execute()

    env["socket_factory"].assert_not_called()


def test_https_transport_empty_dns(
    https_test_environment,
):
    env = https_test_environment

    env["dns"].return_value = []

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_DNS_EMPTY_RESPONSE",
    ):
        https_test_execute()

    env["socket_factory"].assert_not_called()


@pytest.mark.parametrize("endpoint", [
    "https://8.8.8.8/evidence",
    "https://[2606:4700:4700::1111]/evidence",
])
def test_https_transport_literal_ip_rejected(
    https_test_environment,
    endpoint,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_LITERAL_IP_REJECTED",
    ):
        https_test_execute(
            request=external_test_request(
                endpoint=endpoint
            ),
            approved_endpoints=frozenset({
                endpoint
            }),
        )

    https_test_environment["dns"].assert_not_called()


@pytest.mark.parametrize("endpoint", [
    "https://localhost/evidence",
    "https://bad_host.invalid/evidence",
    "https://-bad.invalid/evidence",
    "https://bad-.invalid/evidence",
    "https://example.invalid./evidence",
    "https://example.123/evidence",
])
def test_https_transport_invalid_hostname(
    https_test_environment,
    endpoint,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_HOSTNAME_INVALID",
    ):
        https_test_execute(
            request=external_test_request(
                endpoint=endpoint
            ),
            approved_endpoints=frozenset({
                endpoint
            }),
        )

    https_test_environment["dns"].assert_not_called()


def test_https_transport_unapproved_endpoint(
    https_test_environment,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_NOT_APPROVED",
    ):
        https_test_execute(
            approved_endpoints=frozenset({
                "https://other.invalid/evidence"
            }),
        )

    https_test_environment["dns"].assert_not_called()


def test_https_transport_peer_mismatch(
    https_test_environment,
):
    env = https_test_environment

    env["raw"].getpeername.return_value = (
        "1.1.1.1", 443
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_PEER_ADDRESS_MISMATCH",
    ):
        https_test_execute()

    env["context"].wrap_socket.assert_not_called()
    env["raw"].close.assert_called_once()


def test_https_transport_tls_failure(
    https_test_environment,
):
    env = https_test_environment

    env["context"].wrap_socket.side_effect = (
        transport_ssl.SSLCertVerificationError(
            "Synthetic certificate rejection"
        )
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_TRANSPORT_FAILURE",
    ):
        https_test_execute()

    env["connection_factory"].assert_not_called()
    env["raw"].close.assert_called_once()


@pytest.mark.parametrize("status", [
    201,
    204,
    206,
    301,
    302,
    303,
    307,
    308,
    401,
    404,
    429,
    500,
])
def test_https_transport_rejects_status(
    https_test_environment,
    status,
):
    env = https_test_environment

    env["response"].status = status

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_RESPONSE_STATUS_REJECTED",
    ):
        https_test_execute()

    env["response"].read1.assert_not_called()
    env["connection"].request.assert_called_once()
    env["response"].close.assert_called_once()


@pytest.mark.parametrize("encoding", [
    "gzip",
    "br",
    "deflate",
    "identity, gzip",
])
def test_https_transport_rejects_encoding(
    https_test_environment,
    encoding,
):
    env = https_test_environment

    env["response"].getheaders.return_value.append(
        ("Content-Encoding", encoding)
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_CONTENT_ENCODING_REJECTED",
    ):
        https_test_execute()

    env["response"].read1.assert_not_called()


def test_https_transport_rejects_chunked(
    https_test_environment,
):
    env = https_test_environment

    env["response"].getheaders.return_value.append(
        ("Transfer-Encoding", "chunked")
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_TRANSFER_ENCODING_REJECTED",
    ):
        https_test_execute()

    env["response"].read1.assert_not_called()


@pytest.mark.parametrize("length_headers", [
    [],
    [
        ("Content-Length", "10"),
        ("Content-Length", "10"),
    ],
    [
        ("Content-Length", "10"),
        ("content-length", "20"),
    ],
])
def test_https_transport_ambiguous_length(
    https_test_environment,
    length_headers,
):
    env = https_test_environment

    env["response"].getheaders.return_value = (
        length_headers
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_CONTENT_LENGTH_REQUIRED",
    ):
        https_test_execute()

    env["response"].read1.assert_not_called()


@pytest.mark.parametrize("length", [
    "",
    "-1",
    "+10",
    "1.5",
    "10, 10",
    "12345678901",
])
def test_https_transport_invalid_length(
    https_test_environment,
    length,
):
    env = https_test_environment

    env["response"].getheaders.return_value = [
        ("Content-Length", length)
    ]

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_CONTENT_LENGTH_INVALID",
    ):
        https_test_execute()

    env["response"].read1.assert_not_called()


@pytest.mark.parametrize("length", [
    "0",
    "1025",
    "16777217",
])
def test_https_transport_length_limit(
    https_test_environment,
    length,
):
    env = https_test_environment

    env["response"].getheaders.return_value = [
        ("Content-Length", length)
    ]

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_CONTENT_LENGTH_LIMIT",
    ):
        https_test_execute()

    env["response"].read1.assert_not_called()


def test_https_transport_progressive_read(
    https_test_environment,
):
    env = https_test_environment

    content = env["content"]

    env["response"].read1.side_effect = [
        content[:5],
        content[5:],
    ]

    result = https_test_execute()

    assert result.original_content == content

    calls = env["response"].read1.call_args_list

    assert len(calls) == 2

    assert calls[0].args == (len(content),)
    assert calls[1].args == (len(content) - 5,)


def test_https_transport_truncated_content(
    https_test_environment,
):
    env = https_test_environment

    env["response"].read1.side_effect = [
        b"short",
        b"",
    ]

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_CONTENT_TRUNCATED",
    ):
        https_test_execute()

    env["response"].close.assert_called_once()


def test_https_transport_excess_content(
    https_test_environment,
):
    env = https_test_environment

    env["response"].read1.side_effect = [
        env["content"] + b"excess"
    ]

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_CONTENT_LIMIT_EXCEEDED",
    ):
        https_test_execute()


def test_https_transport_read_timeout(
    https_test_environment,
):
    env = https_test_environment

    env["response"].read1.side_effect = (
        TimeoutError("Synthetic read timeout")
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_TRANSPORT_FAILURE",
    ):
        https_test_execute()

    env["response"].close.assert_called_once()
    env["connection"].close.assert_called_once()
    env["tls"].close.assert_called_once()


def test_https_transport_expired_deadline(
    monkeypatch,
):
    monkeypatch.setattr(
        transport_time,
        "monotonic",
        lambda: 101.0,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_TRANSPORT_DEADLINE_EXCEEDED",
    ):
        _external_remaining_time(100.0)


def test_https_transport_remaining_deadline(
    monkeypatch,
):
    monkeypatch.setattr(
        transport_time,
        "monotonic",
        lambda: 95.0,
    )

    assert _external_remaining_time(100.0) == 5.0


def test_https_transport_dns_deadline(
    https_test_environment,
    monkeypatch,
):
    clock = TransportMock(
        side_effect=[100.0, 111.0]
    )

    monkeypatch.setattr(
        transport_time,
        "monotonic",
        clock,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_TRANSPORT_DEADLINE_EXCEEDED",
    ):
        https_test_execute()

    https_test_environment[
        "socket_factory"
    ].assert_not_called()


def test_https_transport_acquisition_integration(
    https_test_environment,
):
    transport = ProtectedHistoricalHTTPSTransport(
        approved_endpoints=EXTERNAL_TEST_ALLOWLIST,
    )

    result = external_test_acquire(
        transport=transport
    )

    assert result.original_content == (
        https_test_environment["content"]
    )

    assert result.expected_digest_matched is True

    assert result.source_authenticated is False
    assert result.independent_acquisition_verified is False
    assert result.model_eligible is False
    assert result.execution_authorized is False
    assert result.promotion_authorized is False
    assert result.release_authorized is False


def test_https_transport_archive_integration(
    https_test_environment,
    integrated_content_archive,
    acquisition_store,
):
    transport = ProtectedHistoricalHTTPSTransport(
        approved_endpoints=EXTERNAL_TEST_ALLOWLIST,
    )

    acquisition = external_test_acquire(
        transport=transport
    )

    observation, receipt = append_integrated_observation(
        integrated_content_archive,
        acquisition_store,
        acquisition=acquisition,
    )

    assert observation.verification_status == "UNVERIFIED"

    assert observation.original_content_sha256 == (
        receipt.content_sha256
    )

    assert integrated_content_archive.retrieve(
        receipt.content_sha256
    ) == https_test_environment["content"]

    assert receipt.independent_custody_verified is False
    assert receipt.source_authenticated is False
    assert receipt.release_authorized is False


# B45C22L2 - Isolated transport supervision tests.

import io as supervisor_io
import json as supervisor_json
import os as supervisor_os
import subprocess as supervisor_subprocess
import sys as supervisor_sys
import time as supervisor_time

from Core.historical_evidence_acquisition import (
    SupervisedHistoricalHTTPSTransport,
    _isolated_https_worker,
)


@pytest.fixture
def supervisor_test_environment(monkeypatch):
    process = TransportMock()

    process.communicate.return_value = (
        acquire().original_content,
        None,
    )

    process.returncode = 0
    process.poll.return_value = 0

    process.stdin = TransportMock()
    process.stdout = TransportMock()

    response_files = []

    def create_process(command, **kwargs):
        response_file = kwargs["stdout"]
        response_files.append(response_file)

        original_communicate = process.communicate

        def communicate_to_file(*args, **options):
            output, error = original_communicate(
                *args, **options
            )

            if type(output) is bytes:
                response_file.write(output)
                response_file.flush()

            return None, error

        process.communicate = TransportMock(
            side_effect=communicate_to_file
        )

        process.original_communicate = (
            original_communicate
        )

        return process

    factory = TransportMock(
        side_effect=create_process
    )

    monkeypatch.setattr(
        supervisor_subprocess,
        "Popen",
        factory,
    )

    return {
        "process": process,
        "factory": factory,
        "response_files": response_files,
    }


def supervisor_test_execute(**changes):
    request = changes.pop(
        "request", external_test_request()
    )

    allowlist = changes.pop(
        "approved_endpoints",
        EXTERNAL_TEST_ALLOWLIST,
    )

    assert not changes

    transport = SupervisedHistoricalHTTPSTransport(
        approved_endpoints=allowlist,
    )

    return transport(request)


def test_supervisor_valid_response(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    result = supervisor_test_execute()

    assert result.endpoint == EXTERNAL_TEST_ENDPOINT
    assert result.status_code == 200
    assert result.original_content == (
        acquire().original_content
    )

    env["factory"].assert_called_once()

    env["process"].kill.assert_not_called()

    env["process"].stdin.close.assert_called_once()
    env["process"].stdout.close.assert_called_once()


def test_supervisor_request_serialization(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    request = external_test_request()

    supervisor_test_execute(request=request)

    kwargs = (
        env["process"].communicate.call_args.kwargs
    )

    payload = supervisor_json.loads(
        kwargs["input"]
    )

    assert payload == {
        "acquisition_id": request.acquisition_id,
        "declared_source_id": request.declared_source_id,
        "endpoint": request.endpoint,
        "expected_content_sha256":
            request.expected_content_sha256,
        "max_content_bytes": request.max_content_bytes,
        "timeout_seconds": request.timeout_seconds,
    }

    assert 0 < kwargs["timeout"] <= (
        request.timeout_seconds
    )


def test_supervisor_process_configuration(
    supervisor_test_environment,
    monkeypatch,
):
    env = supervisor_test_environment

    monkeypatch.setenv(
        "PHOENIX_TEST_SECRET",
        "synthetic-secret",
    )

    monkeypatch.setenv(
        "HTTPS_PROXY",
        "http://example.invalid:8080",
    )

    supervisor_test_execute()

    args, kwargs = env["factory"].call_args

    command = args[0]

    assert command[0] == supervisor_sys.executable
    assert "-I" in command
    assert "-B" in command
    assert "-c" in command

    assert kwargs["shell"] is False
    assert kwargs["close_fds"] is True

    assert kwargs["stdin"] == (
        supervisor_subprocess.PIPE
    )

    assert kwargs["stdout"] is (
        env["response_files"][0]
    )

    assert kwargs["stdout"].closed is True

    assert kwargs["stderr"] == (
        supervisor_subprocess.DEVNULL
    )

    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "TEMP",
        "TMP",
    }

    assert {
        key.upper()
        for key in kwargs["env"]
    } <= allowed


@pytest.mark.parametrize("allowlist", [
    None,
    set(),
    frozenset(),
    frozenset({1}),
])
def test_supervisor_invalid_allowlist(
    supervisor_test_environment,
    allowlist,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_ALLOWLIST_INVALID",
    ):
        supervisor_test_execute(
            approved_endpoints=allowlist
        )

    supervisor_test_environment[
        "factory"
    ].assert_not_called()


def test_supervisor_unapproved_endpoint(
    supervisor_test_environment,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_ENDPOINT_NOT_APPROVED",
    ):
        supervisor_test_execute(
            approved_endpoints=frozenset({
                "https://other.invalid/evidence"
            }),
        )

    supervisor_test_environment[
        "factory"
    ].assert_not_called()


def test_supervisor_invalid_request(
    supervisor_test_environment,
):
    with pytest.raises(
        HistoricalAcquisitionError,
        match="EXTERNAL_REQUEST_INVALID",
    ):
        supervisor_test_execute(request=None)

    supervisor_test_environment[
        "factory"
    ].assert_not_called()


def test_supervisor_process_start_failure(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    env["factory"].side_effect = OSError(
        "Synthetic process creation failure"
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_PROCESS_FAILURE",
    ):
        supervisor_test_execute()


def test_supervisor_worker_failure(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    env["process"].returncode = 1
    env["process"].poll.return_value = 1

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_WORKER_FAILED",
    ):
        supervisor_test_execute()

    env["process"].kill.assert_not_called()
    env["process"].stdout.close.assert_called_once()


@pytest.mark.parametrize("output", [
    b"",
    b"x" * 1025,
    None,
    "not bytes",
])
def test_supervisor_invalid_content(
    supervisor_test_environment,
    output,
):
    env = supervisor_test_environment

    env["process"].communicate.return_value = (
        output,
        None,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CONTENT_INVALID",
    ):
        supervisor_test_execute()


def test_supervisor_digest_mismatch(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    env["process"].communicate.return_value = (
        b"tampered",
        None,
    )

    with pytest.raises(
        HistoricalAcquisitionError
    ):
        supervisor_test_execute()


def test_supervisor_without_expected_digest(
    supervisor_test_environment,
):
    result = supervisor_test_execute(
        request=external_test_request(
            expected_content_sha256=None
        )
    )

    assert result.original_content == (
        acquire().original_content
    )


def test_supervisor_timeout_kills_worker(
    supervisor_test_environment,
):
    env = supervisor_test_environment
    process = env["process"]

    process.poll.return_value = None

    process.communicate.side_effect = (
        supervisor_subprocess.TimeoutExpired(
            cmd="synthetic-worker",
            timeout=1,
            output=b"partial",
        )
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_TIMEOUT",
    ):
        supervisor_test_execute()

    process.kill.assert_called_once()
    process.wait.assert_called_once_with(timeout=2)

    process.stdin.close.assert_called_once()
    process.stdout.close.assert_called_once()


def test_supervisor_cleanup_failure(
    supervisor_test_environment,
):
    env = supervisor_test_environment
    process = env["process"]

    process.poll.return_value = None

    process.communicate.side_effect = (
        supervisor_subprocess.TimeoutExpired(
            cmd="synthetic-worker",
            timeout=1,
        )
    )

    process.wait.side_effect = (
        supervisor_subprocess.TimeoutExpired(
            cmd="synthetic-worker",
            timeout=2,
        )
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CLEANUP_FAILED",
    ):
        supervisor_test_execute()

    process.kill.assert_called_once()


def test_supervisor_late_response_rejected(
    supervisor_test_environment,
    monkeypatch,
):
    clock = TransportMock(
        side_effect=[
            100.0,
            100.1,
            100.2,
            100.3,
            111.0,
        ]
    )

    monkeypatch.setattr(
        supervisor_time,
        "monotonic",
        clock,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_TRANSPORT_DEADLINE_EXCEEDED",
    ):
        supervisor_test_execute()


def test_supervisor_acquisition_integration(
    supervisor_test_environment,
):
    transport = SupervisedHistoricalHTTPSTransport(
        approved_endpoints=EXTERNAL_TEST_ALLOWLIST,
    )

    result = external_test_acquire(
        transport=transport
    )

    assert result.expected_digest_matched is True
    assert result.source_authenticated is False
    assert result.independent_acquisition_verified is False
    assert result.model_eligible is False
    assert result.execution_authorized is False
    assert result.promotion_authorized is False
    assert result.release_authorized is False


def test_supervisor_archive_integration(
    supervisor_test_environment,
    integrated_content_archive,
    acquisition_store,
):
    transport = SupervisedHistoricalHTTPSTransport(
        approved_endpoints=EXTERNAL_TEST_ALLOWLIST,
    )

    acquisition = external_test_acquire(
        transport=transport
    )

    observation, receipt = append_integrated_observation(
        integrated_content_archive,
        acquisition_store,
        acquisition=acquisition,
    )

    assert observation.verification_status == "UNVERIFIED"

    assert observation.original_content_sha256 == (
        receipt.content_sha256
    )

    assert integrated_content_archive.retrieve(
        receipt.content_sha256
    ) == acquisition.original_content

    assert receipt.independent_custody_verified is False
    assert receipt.release_authorized is False


def test_supervisor_worker_valid_response(
    https_test_environment,
    monkeypatch,
):
    request = external_test_request()

    payload = {
        "acquisition_id": request.acquisition_id,
        "declared_source_id": request.declared_source_id,
        "endpoint": request.endpoint,
        "expected_content_sha256":
            request.expected_content_sha256,
        "max_content_bytes": request.max_content_bytes,
        "timeout_seconds": request.timeout_seconds,
    }

    input_buffer = supervisor_io.BytesIO(
        supervisor_json.dumps(payload).encode("ascii")
    )

    output_buffer = supervisor_io.BytesIO()

    fake_input = TransportMock()
    fake_input.buffer = input_buffer

    fake_output = TransportMock()
    fake_output.buffer = output_buffer

    monkeypatch.setattr(
        supervisor_sys,
        "stdin",
        fake_input,
    )

    monkeypatch.setattr(
        supervisor_sys,
        "stdout",
        fake_output,
    )

    assert _isolated_https_worker() == 0

    assert output_buffer.getvalue() == (
        https_test_environment["content"]
    )


@pytest.mark.parametrize("payload", [
    b"",
    b"invalid json",
    b"null",
    b"[]",
    b"{}",
    b"x" * 32769,
], ids=[
    "empty",
    "invalid-json",
    "null",
    "list",
    "empty-object",
    "oversized-32769-bytes",
])
def test_supervisor_worker_invalid_payload(
    monkeypatch,
    payload,
):
    input_buffer = supervisor_io.BytesIO(payload)
    output_buffer = supervisor_io.BytesIO()

    fake_input = TransportMock()
    fake_input.buffer = input_buffer

    fake_output = TransportMock()
    fake_output.buffer = output_buffer

    monkeypatch.setattr(
        supervisor_sys,
        "stdin",
        fake_input,
    )

    monkeypatch.setattr(
        supervisor_sys,
        "stdout",
        fake_output,
    )

    assert _isolated_https_worker() == 1
    assert output_buffer.getvalue() == b""


def test_supervisor_real_local_process_timeout(
    monkeypatch,
):
    real_popen = supervisor_subprocess.Popen

    processes = []

    def offline_popen(command, **kwargs):
        # Replace the network worker with a local
        # sleeping process. No network is accessed.
        safe_command = [
            supervisor_sys.executable,
            "-I",
            "-B",
            "-c",
            "import time; time.sleep(30)",
        ]

        process = real_popen(
            safe_command,
            **kwargs,
        )

        processes.append(process)

        return process

    monkeypatch.setattr(
        supervisor_subprocess,
        "Popen",
        offline_popen,
    )

    started = supervisor_time.monotonic()

    try:
        with pytest.raises(
            HistoricalAcquisitionError,
            match=(
                "HTTPS_SUPERVISOR_TIMEOUT"
                "|HTTPS_TRANSPORT_DEADLINE_EXCEEDED"
            ),
        ):
            supervisor_test_execute(
                request=external_test_request(
                    timeout_seconds=2
                )
            )

        elapsed = (
            supervisor_time.monotonic() - started
        )

        assert len(processes) == 1
        assert processes[0].poll() is not None

        # Allow scheduling and OS cleanup overhead.
        # This is not a universal hard-timeout proof.
        assert elapsed < 10

    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)

            if process.stdin is not None:
                process.stdin.close()

            if process.stdout is not None:
                process.stdout.close()


# B45C22M3A - Supervisor resource protection tests.

import tempfile as supervisor_tempfile


def test_supervisor_response_file_closed(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    supervisor_test_execute()

    assert len(env["response_files"]) == 1

    assert env["response_files"][0].closed


def test_supervisor_oversized_file_closed(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    env["process"].communicate.return_value = (
        b"x" * 1025,
        None,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CONTENT_INVALID",
    ):
        supervisor_test_execute()

    assert env["response_files"][0].closed


def test_supervisor_empty_file_closed(
    supervisor_test_environment,
):
    env = supervisor_test_environment

    env["process"].communicate.return_value = (
        b"",
        None,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CONTENT_INVALID",
    ):
        supervisor_test_execute()

    assert env["response_files"][0].closed


def test_supervisor_cleanup_after_wait_failure(
    supervisor_test_environment,
):
    env = supervisor_test_environment
    process = env["process"]

    process.poll.return_value = None

    process.communicate.side_effect = (
        supervisor_subprocess.TimeoutExpired(
            cmd="synthetic-worker",
            timeout=1,
        )
    )

    process.wait.side_effect = (
        supervisor_subprocess.TimeoutExpired(
            cmd="synthetic-worker",
            timeout=2,
        )
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CLEANUP_FAILED",
    ):
        supervisor_test_execute()

    process.stdin.close.assert_called_once()
    process.stdout.close.assert_called_once()

    assert env["response_files"][0].closed


def test_supervisor_cleanup_after_kill_failure(
    supervisor_test_environment,
):
    env = supervisor_test_environment
    process = env["process"]

    process.poll.return_value = None

    process.communicate.side_effect = (
        supervisor_subprocess.TimeoutExpired(
            cmd="synthetic-worker",
            timeout=1,
        )
    )

    process.kill.side_effect = OSError(
        "Synthetic termination failure"
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CLEANUP_FAILED",
    ):
        supervisor_test_execute()

    process.stdin.close.assert_called_once()
    process.stdout.close.assert_called_once()

    assert env["response_files"][0].closed


def test_supervisor_independent_channel_cleanup(
    supervisor_test_environment,
):
    env = supervisor_test_environment
    process = env["process"]

    process.stdin.close.side_effect = OSError(
        "Synthetic stdin closure failure"
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CLEANUP_FAILED",
    ):
        supervisor_test_execute()

    process.stdout.close.assert_called_once()

    assert env["response_files"][0].closed


def test_supervisor_bounded_file_read(
    supervisor_test_environment,
    monkeypatch,
):
    real_factory = supervisor_tempfile.TemporaryFile

    read_sizes = []

    class TrackedFile:
        def __init__(self, file):
            self.file = file

        def read(self, size=-1):
            read_sizes.append(size)
            return self.file.read(size)

        def __getattr__(self, name):
            return getattr(self.file, name)

    def tracked_factory(*args, **kwargs):
        return TrackedFile(
            real_factory(*args, **kwargs)
        )

    monkeypatch.setattr(
        supervisor_tempfile,
        "TemporaryFile",
        tracked_factory,
    )

    result = supervisor_test_execute()

    assert result.original_content == (
        acquire().original_content
    )

    assert read_sizes == [1025]


def test_supervisor_oversized_file_not_read(
    supervisor_test_environment,
    monkeypatch,
):
    env = supervisor_test_environment

    env["process"].communicate.return_value = (
        b"x" * 1025,
        None,
    )

    real_factory = supervisor_tempfile.TemporaryFile

    read_sizes = []

    class TrackedFile:
        def __init__(self, file):
            self.file = file

        def read(self, size=-1):
            read_sizes.append(size)
            return self.file.read(size)

        def __getattr__(self, name):
            return getattr(self.file, name)

    def tracked_factory(*args, **kwargs):
        return TrackedFile(
            real_factory(*args, **kwargs)
        )

    monkeypatch.setattr(
        supervisor_tempfile,
        "TemporaryFile",
        tracked_factory,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CONTENT_INVALID",
    ):
        supervisor_test_execute()

    assert read_sizes == []


def test_supervisor_incomplete_file_rejected(
    supervisor_test_environment,
    monkeypatch,
):
    real_factory = supervisor_tempfile.TemporaryFile

    class TruncatedReadFile:
        def __init__(self, file):
            self.file = file

        def read(self, size=-1):
            return self.file.read(size)[:-1]

        def __getattr__(self, name):
            return getattr(self.file, name)

    def truncated_factory(*args, **kwargs):
        return TruncatedReadFile(
            real_factory(*args, **kwargs)
        )

    monkeypatch.setattr(
        supervisor_tempfile,
        "TemporaryFile",
        truncated_factory,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_CONTENT_INCOMPLETE",
    ):
        supervisor_test_execute()


def test_supervisor_temporary_file_creation_failure(
    supervisor_test_environment,
    monkeypatch,
):
    factory = TransportMock(
        side_effect=OSError(
            "Synthetic temporary file failure"
        )
    )

    monkeypatch.setattr(
        supervisor_tempfile,
        "TemporaryFile",
        factory,
    )

    with pytest.raises(
        HistoricalAcquisitionError,
        match="HTTPS_SUPERVISOR_PROCESS_FAILURE",
    ):
        supervisor_test_execute()

    supervisor_test_environment[
        "factory"
    ].assert_not_called()


def test_supervisor_real_local_process_response(
    monkeypatch,
):
    real_popen = supervisor_subprocess.Popen

    content = acquire().original_content

    def offline_popen(command, **kwargs):
        safe_command = [
            supervisor_sys.executable,
            "-I",
            "-B",
            "-c",
            (
                "import sys; "
                "sys.stdin.buffer.read(); "
                "sys.stdout.buffer.write("
                + repr(content)
                + "); sys.stdout.buffer.flush()"
            ),
        ]

        return real_popen(
            safe_command,
            **kwargs,
        )

    monkeypatch.setattr(
        supervisor_subprocess,
        "Popen",
        offline_popen,
    )

    result = supervisor_test_execute()

    assert result.original_content == content
    assert result.status_code == 200
    assert result.endpoint == EXTERNAL_TEST_ENDPOINT


# B45C22P3 - Valid JSON worker input size boundaries.

@pytest.mark.parametrize(
    "payload_size, expected_exit",
    [
        (32767, 0),
        (32768, 0),
        (32769, 1),
        (65536, 1),
    ],
    ids=[
        "below-limit",
        "exact-limit",
        "one-byte-over",
        "double-limit",
    ],
)
def test_supervisor_worker_valid_json_size_boundary(
    https_test_environment,
    monkeypatch,
    payload_size,
    expected_exit,
):
    request = external_test_request()

    payload = {
        "acquisition_id": request.acquisition_id,
        "declared_source_id": request.declared_source_id,
        "endpoint": request.endpoint,
        "expected_content_sha256":
            request.expected_content_sha256,
        "max_content_bytes": request.max_content_bytes,
        "timeout_seconds": request.timeout_seconds,
    }

    encoded = supervisor_json.dumps(
        payload
    ).encode("ascii")

    assert len(encoded) < payload_size

    encoded += b" " * (
        payload_size - len(encoded)
    )

    assert len(encoded) == payload_size

    assert supervisor_json.loads(encoded) == payload

    input_buffer = supervisor_io.BytesIO(encoded)
    output_buffer = supervisor_io.BytesIO()

    fake_input = TransportMock()
    fake_input.buffer = input_buffer

    fake_output = TransportMock()
    fake_output.buffer = output_buffer

    monkeypatch.setattr(
        supervisor_sys,
        "stdin",
        fake_input,
    )

    monkeypatch.setattr(
        supervisor_sys,
        "stdout",
        fake_output,
    )

    assert _isolated_https_worker() == expected_exit

    if expected_exit == 0:
        assert output_buffer.getvalue() == (
            https_test_environment["content"]
        )
    else:
        assert output_buffer.getvalue() == b""

        https_test_environment[
            "socket_factory"
        ].assert_not_called()

        https_test_environment[
            "context_factory"
        ].assert_not_called()


@pytest.fixture(scope="module")
def q4_tls_contexts(tmp_path_factory):
    """Trust only a short-lived test certificate for the synthetic endpoint."""
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    directory = tmp_path_factory.mktemp("q4-tls")
    key = ec.generate_private_key(ec.SECP256R1())
    hostname = "example.invalid"
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path = directory / "cert.pem"
    key_path = directory / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    server = transport_ssl.SSLContext(transport_ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert_path, key_path)
    client = transport_ssl.create_default_context(cafile=str(cert_path))
    return client, server


@pytest.mark.parametrize("connection_header", ["close", "keep-alive"])
@pytest.mark.parametrize("body_case", ["complete", "truncated", "timeout"])
def test_https_transport_q4_real_parser(monkeypatch, q4_tls_contexts, connection_header, body_case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    client_context, server_context = q4_tls_contexts
    # socketpair uses local endpoints only. Substitute the already-connected
    # pair at the TCP boundary; TLS, makefile, getresponse and read1 are real.
    client, peer = transport_socket.socketpair()
    tls_peer = server_context.wrap_socket(peer, server_side=True, do_handshake_on_connect=False)
    tls_peer.settimeout(8)
    release_peer = Event()
    body = b"x" * 32768  # More than one TLS application-data record.
    observed = {}
    reads = []

    def serve():
        with tls_peer:
            tls_peer.do_handshake()
            request = b""
            while b"\r\n\r\n" not in request:
                data = tls_peer.recv(4096)
                assert data
                request += data
            assert b"Connection: close\r\n" in request
            headers = (f"HTTP/1.1 200 OK\r\nConnection: {connection_header}\r\n"
                       f"Content-Length: {len(body)}\r\n\r\n").encode("ascii")
            tls_peer.sendall(headers)
            if body_case == "truncated":
                tls_peer.sendall(body[:17])
                return
            if body_case == "complete":
                tls_peer.sendall(body)
            assert release_peer.wait(10)

    class ObservedResponse(transport_http.HTTPResponse):
        def read1(self, size):
            sock = observed["socket"]
            reads.append((sock.fileno(), sock.gettimeout()))
            return super().read1(size)

    # B45C22Q48 - Preserve the stdlib class identity.
    original_getresponse = transport_http.HTTPSConnection.getresponse

    def observed_getresponse(self):
        observed["socket"] = self.sock
        response = original_getresponse(self)
        observed.update(detached=self.sock is None, reader=response.fp, response=response)
        return response

    raw = TransportMock()
    raw.getpeername.return_value = ("8.8.8.8", 443)
    wrap_socket = client_context.wrap_socket

    def wrap_local(raw_socket, *, server_hostname):
        assert raw_socket is raw
        client.settimeout(raw.settimeout.call_args.args[0])
        return wrap_socket(client, server_hostname=server_hostname)

    monkeypatch.setattr(transport_socket, "getaddrinfo", lambda *a, **kw: [https_test_dns_record("8.8.8.8")])
    monkeypatch.setattr(transport_socket, "socket", lambda *a: raw)
    monkeypatch.setattr(transport_ssl, "create_default_context", lambda: client_context)
    monkeypatch.setattr(client_context, "wrap_socket", wrap_local)
    monkeypatch.setattr(
        transport_http.HTTPSConnection,
        "response_class",
        ObservedResponse,
    )
    monkeypatch.setattr(
        transport_http.HTTPSConnection,
        "getresponse",
        observed_getresponse,
    )
    timeout = 1 if body_case == "timeout" else 5
    request = external_test_request(max_content_bytes=len(body), timeout_seconds=timeout)
    with client, ThreadPoolExecutor(max_workers=1) as pool:
        server_run = pool.submit(serve)
        try:
            if body_case == "complete":
                assert https_test_execute(request=request).original_content == body
                assert len(reads) >= 2
            elif body_case == "truncated":
                with pytest.raises(HistoricalAcquisitionError, match="^HTTPS_CONTENT_TRUNCATED$"):
                    https_test_execute(request=request)
            else:
                with pytest.raises(HistoricalAcquisitionError, match="^HTTPS_TRANSPORT_FAILURE$") as exc:
                    https_test_execute(request=request)
                assert isinstance(exc.value.__cause__, TimeoutError)
            assert observed["detached"] is (connection_header == "close")
            assert reads and all(fd != -1 and 0 < delay <= timeout for fd, delay in reads)
            assert observed["reader"].closed
            assert observed["response"].isclosed()
            assert observed["socket"].fileno() == -1
        finally:
            release_peer.set()
        server_run.result()
    assert tls_peer.fileno() == -1
