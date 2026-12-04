
"""Offline synthetic authority acquisition tests."""

import hashlib
import json

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from Core.mt5_broker_trust_registry import (
    HistoricalAuthorityRoot,
    HistoricalAuthorityRegistry,
    HistoricalAuthorityAcquisition,
    canonical_historical_authority_key_document,
    canonical_historical_authority_acquisition,
    assess_historical_authority_acquisition,
)


def utc(year):
    return datetime(year, 1, 1, tzinfo=timezone.utc)


def digest(content):
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def acquisition_case():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()

    root = HistoricalAuthorityRoot(
        authority_id="TEST_AUTHORITY",
        key_id="ROOT_A",
        public_key_bytes=public,
        expected_fingerprint=digest(public),
        valid_from_utc=utc(2020),
        valid_until_utc=utc(2030),
        acquisition_reference="TEST_REFERENCE",
    )

    document = canonical_historical_authority_key_document(
        root
    )

    acquisition = HistoricalAuthorityAcquisition(
        acquisition_id="ACQUISITION_A",
        authority_id=root.authority_id,
        authority_key_id=root.key_id,
        authority_key_fingerprint=root.fingerprint,
        acquisition_reference=root.acquisition_reference,
        origin="SYNTHETIC",
        provider_id="TEST_PROVIDER",
        channel_id="TEST_CHANNEL",
        document_sha256=digest(document),
        acquired_at_utc=utc(2024),
    )

    return root, acquisition, document


def assess(
    case,
    *,
    acquisition=None,
    document=None,
    registry=None,
    assessed_at=None,
):
    root, original, content = case

    return assess_historical_authority_acquisition(
        original if acquisition is None else acquisition,
        registry=(
            HistoricalAuthorityRegistry([root])
            if registry is None else registry
        ),
        original_content=(
            content if document is None else document
        ),
        assessed_at_utc=(
            utc(2025)
            if assessed_at is None else assessed_at
        ),
    )


@pytest.mark.parametrize("origin", [
    "SYNTHETIC",
    "LOCAL_DECLARATION",
    "EXTERNAL_DECLARATION",
])
def test_valid_declared_origins(acquisition_case, origin):
    root, acquisition, document = acquisition_case

    acquisition = replace(acquisition, origin=origin)

    result = assess(
        acquisition_case,
        acquisition=acquisition,
    )

    assert result["status"] == (
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
    )

    assert result["origin"] == origin
    assert result["authority_key_fingerprint"] == root.fingerprint
    assert result["document_sha256"] == digest(document)

    assert result["external_origin_claimed"] is (
        origin == "EXTERNAL_DECLARATION"
    )

    for field in (
        "declared_root_matched",
        "declared_acquisition_reference_matched",
        "declared_key_pin_matched",
        "original_content_hash_verified",
        "canonical_key_document_matched",
        "declared_chronology_valid",
    ):
        assert result[field] is True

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
        assert result[field] is False


def test_canonical_digest(acquisition_case):
    root, acquisition, document = acquisition_case

    result = assess(acquisition_case)

    assert result == assess(acquisition_case)

    assert result["acquisition_sha256"] == digest(
        canonical_historical_authority_acquisition(
            acquisition
        )
    )

    unsigned = dict(result)
    expected = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest(encoded) == expected

    payload = json.loads(document)

    assert payload["public_key_hex"] == (
        root.public_key_bytes.hex()
    )


@pytest.mark.parametrize("field,value,reason", [
    (
        "authority_id",
        "OTHER_AUTHORITY",
        "AUTHORITY_ROOT_NOT_REGISTERED",
    ),
    (
        "authority_key_id",
        "OTHER_KEY",
        "AUTHORITY_ROOT_NOT_REGISTERED",
    ),
    (
        "acquisition_reference",
        "OTHER_REFERENCE",
        "AUTHORITY_ACQUISITION_REFERENCE_MISMATCH",
    ),
    (
        "authority_key_fingerprint",
        "0" * 64,
        "AUTHORITY_ACQUISITION_KEY_PIN_MISMATCH",
    ),
    (
        "document_sha256",
        "0" * 64,
        "AUTHORITY_ACQUISITION_DOCUMENT_HASH_MISMATCH",
    ),
    (
        "origin",
        "INDEPENDENT_VERIFIED",
        "AUTHORITY_ACQUISITION_ORIGIN_INVALID",
    ),
    (
        "provider_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "channel_id",
        "INVALID CHANNEL",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "acquisition_id",
        "",
        "AUTHORITY_IDENTITY_INVALID",
    ),
    (
        "document_sha256",
        "NOT_A_HASH",
        "AUTHORITY_ACQUISITION_HASH_INVALID",
    ),
    (
        "authority_key_fingerprint",
        "A" * 64,
        "AUTHORITY_ACQUISITION_HASH_INVALID",
    ),
])
def test_invalid_metadata(
    acquisition_case, field, value, reason
):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        **{field: value},
    )

    with pytest.raises(ValueError, match=reason):
        assess(
            acquisition_case,
            acquisition=changed,
        )


@pytest.mark.parametrize("document", [
    b"",
    pytest.param(b"x" * 65537, id="oversized-document"),
    "not-bytes",
    bytearray(b"document"),
])
def test_invalid_document_format(
    acquisition_case, document
):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_DOCUMENT_INVALID",
    ):
        assess(
            acquisition_case,
            document=document,
        )


def test_document_tampering(acquisition_case):
    root, acquisition, document = acquisition_case

    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_DOCUMENT_HASH_MISMATCH",
    ):
        assess(
            acquisition_case,
            document=document + b" ",
        )


def test_rehashed_false_document(acquisition_case):
    root, acquisition, document = acquisition_case

    payload = json.loads(document)
    payload["public_key_hex"] = "00" * 32

    changed = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")

    forged = replace(
        acquisition,
        document_sha256=digest(changed),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_KEY_DOCUMENT_MISMATCH",
    ):
        assess(
            acquisition_case,
            acquisition=forged,
            document=changed,
        )


def test_future_acquisition(acquisition_case):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=utc(2026),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_ACQUISITION_IN_FUTURE",
    ):
        assess(
            acquisition_case,
            acquisition=changed,
        )


def test_naive_acquisition_time(acquisition_case):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=datetime(2024, 1, 1),
    )

    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIME_INVALID",
    ):
        assess(
            acquisition_case,
            acquisition=changed,
        )


def test_naive_assessment_time(acquisition_case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_TIME_INVALID",
    ):
        assess(
            acquisition_case,
            assessed_at=datetime(2025, 1, 1),
        )


@pytest.mark.parametrize("mode,reason", [
    ("missing", "AUTHORITY_ROOT_NOT_REGISTERED"),
    ("revoked", "AUTHORITY_ROOT_REVOKED"),
    ("expired", "AUTHORITY_ROOT_EXPIRED"),
    ("future", "AUTHORITY_ROOT_NOT_YET_VALID"),
])
def test_blocked_registry(
    acquisition_case, mode, reason
):
    root, acquisition, document = acquisition_case

    assessed_at = utc(2025)

    if mode == "missing":
        roots = []

    elif mode == "revoked":
        roots = [replace(root, revoked=True)]

    elif mode == "expired":
        roots = [root]
        assessed_at = utc(2030)

    else:
        roots = [
            replace(root, valid_from_utc=utc(2026))
        ]

    with pytest.raises(ValueError, match=reason):
        assess(
            acquisition_case,
            registry=HistoricalAuthorityRegistry(roots),
            assessed_at=assessed_at,
        )


def test_invalid_registry_type(acquisition_case):
    with pytest.raises(
        ValueError,
        match="AUTHORITY_REGISTRY_INVALID",
    ):
        assess(
            acquisition_case,
            registry={},
        )


def test_acquisition_time_boundary(acquisition_case):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=utc(2025),
    )

    result = assess(
        acquisition_case,
        acquisition=changed,
    )

    assert result["declared_chronology_valid"] is True
    assert result["trusted_signing_time_verified"] is False


def test_prevalidity_acquisition_is_preliminary(
    acquisition_case
):
    root, acquisition, document = acquisition_case

    changed = replace(
        acquisition,
        acquired_at_utc=root.valid_from_utc - timedelta(days=1),
    )

    result = assess(
        acquisition_case,
        acquisition=changed,
    )

    assert result["declared_chronology_valid"] is True
    assert result["independent_acquisition_verified"] is False
    assert result["release_authorized"] is False



# B45C24B2 - External authority document acquisition tests.

@pytest.fixture
def external_authority_case(
    acquisition_case, monkeypatch
):
    from Core import historical_evidence_acquisition as module

    root, _, document = acquisition_case

    registry = HistoricalAuthorityRegistry([root])

    endpoint = "https://authority.example/key.json"

    request = module.ExternalHistoricalAcquisitionRequest(
        acquisition_id="EXTERNAL_TEST_ACQUISITION",
        declared_source_id=root.authority_id,
        endpoint=endpoint,
        expected_content_sha256=digest(document),
        max_content_bytes=65536,
        timeout_seconds=5,
    )

    calls = []

    class OfflineTransport:

        def __init__(self, *, approved_endpoints):
            assert approved_endpoints == frozenset({
                endpoint
            })

        def __call__(self, received):
            calls.append(received)

            return module.ExternalHistoricalAcquisitionResponse(
                endpoint=received.endpoint,
                status_code=200,
                original_content=document,
            )

    monkeypatch.setattr(
        module,
        "SupervisedHistoricalHTTPSTransport",
        OfflineTransport,
    )

    return (
        module,
        root,
        registry,
        document,
        request,
        calls,
    )


def run_external_authority_case(
    case, *, request=None, registry=None,
    authority_id=None, authority_key_id=None,
    approved_endpoints=None,
):
    module, root, roots, _, original, _ = case

    return module.acquire_external_authority_document(
        request=original if request is None else request,
        approved_endpoints=(
            frozenset({original.endpoint})
            if approved_endpoints is None
            else approved_endpoints
        ),
        registry=roots if registry is None else registry,
        authority_id=(
            root.authority_id
            if authority_id is None
            else authority_id
        ),
        authority_key_id=(
            root.key_id
            if authority_key_id is None
            else authority_key_id
        ),
    )


def test_external_authority_document_reconciled(
    external_authority_case,
):
    case = external_authority_case

    _, root, _, document, request, calls = case

    result = run_external_authority_case(case)

    assert result.original_content == document
    assert result.original_content_sha256 == digest(document)
    assert result.declared_source_id == root.authority_id
    assert result.source_reference == request.endpoint
    assert result.expected_digest_matched is True
    assert calls == [request]

    for field in (
        "source_authenticated",
        "independent_acquisition_verified",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert getattr(result, field) is False


@pytest.mark.parametrize("changes,reason", [
    (
        {"declared_source_id": "OTHER_AUTHORITY"},
        "EXTERNAL_AUTHORITY_SOURCE_MISMATCH",
    ),
    (
        {"expected_content_sha256": None},
        "EXTERNAL_AUTHORITY_DIGEST_REQUIRED",
    ),
    (
        {"expected_content_sha256": "0" * 64},
        "EXTERNAL_AUTHORITY_EXPECTED_DIGEST_MISMATCH",
    ),
    (
        {"max_content_bytes": 65537},
        "EXTERNAL_AUTHORITY_DOCUMENT_LIMIT",
    ),
    (
        {"endpoint": "https://other.example/key.json"},
        "EXTERNAL_ENDPOINT_NOT_APPROVED",
    ),
])
def test_external_authority_invalid_request_blocked(
    external_authority_case, changes, reason,
):
    case = external_authority_case

    module, _, _, _, request, calls = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_external_authority_case(
            case,
            request=replace(request, **changes),
        )

    assert calls == []


def test_external_authority_unknown_key_blocked(
    external_authority_case,
):
    case = external_authority_case

    module, _, _, _, _, calls = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_AUTHORITY_ROOT_UNAVAILABLE",
    ):
        run_external_authority_case(
            case,
            authority_key_id="UNKNOWN_KEY",
        )

    assert calls == []


def test_external_authority_invalid_registry_blocked(
    external_authority_case,
):
    case = external_authority_case

    module, _, _, _, _, calls = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_AUTHORITY_REGISTRY_INVALID",
    ):
        run_external_authority_case(
            case,
            registry=object(),
        )

    assert calls == []


def test_external_authority_tampered_content_blocked(
    external_authority_case, monkeypatch,
):
    case = external_authority_case

    module, _, _, document, _, _ = case

    class TamperedTransport:

        def __init__(self, *, approved_endpoints):
            pass

        def __call__(self, request):
            return module.ExternalHistoricalAcquisitionResponse(
                endpoint=request.endpoint,
                status_code=200,
                original_content=document + b"tampered",
            )

    monkeypatch.setattr(
        module,
        "SupervisedHistoricalHTTPSTransport",
        TamperedTransport,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="ACQUISITION_CONTENT_DIGEST_MISMATCH",
    ):
        run_external_authority_case(case)



# B45C24B4 - External authority temporal safety.

@pytest.mark.parametrize("year", [2019, 2031])
def test_external_authority_invalid_key_period(
    external_authority_case, monkeypatch, year,
):
    case = external_authority_case

    module, _, _, _, _, calls = case

    class ControlledClock(datetime):

        @classmethod
        def now(cls, tz=None):
            return datetime(
                year, 1, 1,
                tzinfo=timezone.utc,
            )

    monkeypatch.setattr(
        module, "datetime", ControlledClock
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_AUTHORITY_ROOT_UNAVAILABLE",
    ):
        run_external_authority_case(case)

    assert calls == []


def test_external_authority_key_expires_during_acquisition(
    external_authority_case, monkeypatch,
):
    case = external_authority_case

    module, root, _, document, request, calls = case

    before_expiry = (
        root.valid_until_utc
        - timedelta(seconds=1)
    )

    expiry = root.valid_until_utc

    class ControlledClock(datetime):

        @classmethod
        def now(cls, tz=None):
            return before_expiry

    monkeypatch.setattr(
        module, "datetime", ControlledClock
    )

    def controlled_acquisition(**kwargs):

        calls.append(kwargs["request"])

        return module.AcquiredHistoricalContent(
            acquisition_id=request.acquisition_id,
            declared_source_id=root.authority_id,
            source_reference=request.endpoint,
            original_content=document,
            original_content_sha256=digest(document),
            expected_content_sha256=digest(document),
            expected_digest_matched=True,
            acquired_at_utc=expiry,
            assessed_at_utc=expiry,
        )

    monkeypatch.setattr(
        module,
        "acquire_external_historical_content",
        controlled_acquisition,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_AUTHORITY_ROOT_CHANGED",
    ):
        run_external_authority_case(case)

    assert calls == [request]


def test_external_authority_root_unavailable_after_acquisition(
    external_authority_case, monkeypatch,
):
    case = external_authority_case

    module, _, _, _, request, calls = case

    original_resolve = HistoricalAuthorityRegistry.resolve

    resolutions = []

    def controlled_resolve(self, *args, **kwargs):

        resolutions.append(kwargs)

        if len(resolutions) == 1:
            return original_resolve(
                self, *args, **kwargs
            )

        return {
            "status": "UNAVAILABLE",
            "reason": "TEST_ROOT_UNAVAILABLE",
        }

    monkeypatch.setattr(
        HistoricalAuthorityRegistry,
        "resolve",
        controlled_resolve,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_AUTHORITY_ROOT_CHANGED",
    ):
        run_external_authority_case(case)

    assert len(resolutions) == 2
    assert calls == [request]



# B45C24C2 - External authority provenance integration.

def run_external_provenance_case(case, **changes):

    module, root, registry, _, request, _ = case

    arguments = {
        "request": request,
        "approved_endpoints": frozenset({
            request.endpoint
        }),
        "registry": registry,
        "authority_id": root.authority_id,
        "authority_key_id": root.key_id,
        "acquisition_reference": (
            root.acquisition_reference
        ),
        "provider_id": "TEST_PROVIDER",
        "channel_id": "TEST_CHANNEL",
    }

    arguments.update(changes)

    return module.acquire_external_authority_provenance(
        **arguments
    )


def test_external_provenance_valid_integration(
    external_authority_case,
):
    case = external_authority_case

    _, root, registry, document, request, calls = case

    acquired, provenance, assessment = (
        run_external_provenance_case(case)
    )

    assert acquired.original_content == document
    assert provenance.acquisition_id == request.acquisition_id
    assert provenance.authority_id == root.authority_id
    assert provenance.authority_key_id == root.key_id
    assert provenance.authority_key_fingerprint == root.fingerprint

    assert provenance.document_sha256 == digest(document)
    assert provenance.acquired_at_utc == acquired.acquired_at_utc
    assert provenance.origin == "EXTERNAL_DECLARATION"

    assert assessment["status"] == (
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED"
    )

    assert assessment == (
        assess_historical_authority_acquisition(
            provenance,
            registry=registry,
            original_content=document,
            assessed_at_utc=acquired.assessed_at_utc,
        )
    )

    assert calls == [request]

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
        assert assessment[field] is False


def test_external_provenance_reference_mismatch(
    external_authority_case,
):
    case = external_authority_case

    module, _, _, _, _, calls = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_PROVENANCE_REFERENCE_MISMATCH",
    ):
        run_external_provenance_case(
            case,
            acquisition_reference="OTHER_REFERENCE",
        )

    assert calls == []


@pytest.mark.parametrize("field", [
    "provider_id",
    "channel_id",
])
def test_external_provenance_invalid_identity(
    external_authority_case, field,
):
    case = external_authority_case

    _, _, _, _, _, calls = case

    with pytest.raises(ValueError):
        run_external_provenance_case(
            case,
            **{field: ""},
        )

    assert calls == []


def test_external_provenance_invalid_registry(
    external_authority_case,
):
    case = external_authority_case

    module, _, _, _, _, calls = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_PROVENANCE_REGISTRY_INVALID",
    ):
        run_external_provenance_case(
            case,
            registry=object(),
        )

    assert calls == []


def test_external_provenance_unknown_root(
    external_authority_case,
):
    case = external_authority_case

    module, _, _, _, _, calls = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_PROVENANCE_ROOT_UNAVAILABLE",
    ):
        run_external_provenance_case(
            case,
            authority_key_id="UNKNOWN_KEY",
        )

    assert calls == []


def test_external_provenance_invalid_acquisition_result(
    external_authority_case, monkeypatch,
):
    case = external_authority_case

    module, _, _, _, _, _ = case

    monkeypatch.setattr(
        module,
        "acquire_external_authority_document",
        lambda **kwargs: object(),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_PROVENANCE_RESULT_INVALID",
    ):
        run_external_provenance_case(case)


@pytest.mark.parametrize("field", [
    "acquisition_id",
    "declared_source_id",
    "source_reference",
])
def test_external_provenance_acquisition_mismatch(
    external_authority_case, monkeypatch, field,
):
    case = external_authority_case

    module, _, _, _, _, _ = case

    original_acquire = (
        module.acquire_external_authority_document
    )

    def modified_acquisition(**kwargs):

        result = original_acquire(**kwargs)

        return replace(
            result,
            **{field: "OTHER_VALUE"},
        )

    monkeypatch.setattr(
        module,
        "acquire_external_authority_document",
        modified_acquisition,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_PROVENANCE_ACQUISITION_MISMATCH",
    ):
        run_external_provenance_case(case)


@pytest.mark.parametrize("field", [
    "source_authenticated",
    "model_eligible",
    "execution_authorized",
    "promotion_authorized",
    "release_authorized",
])
def test_external_provenance_unauthorized_state(
    external_authority_case, monkeypatch, field,
):
    case = external_authority_case

    module, _, _, _, _, _ = case

    from Core import mt5_broker_trust_registry as trust

    original_assess = (
        trust.assess_historical_authority_acquisition
    )

    def modified_assessment(*args, **kwargs):

        result = original_assess(*args, **kwargs)

        result[field] = True

        return result

    monkeypatch.setattr(
        trust,
        "assess_historical_authority_acquisition",
        modified_assessment,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_PROVENANCE_UNAUTHORIZED_STATE",
    ):
        run_external_provenance_case(case)



# B45C24D2 - External authority V3 bridge tests.

@pytest.fixture
def external_v3_case(external_authority_case):

    from Core.mt5_broker_trust_registry import (
        HistoricalAuthorityAttestation,
    )

    case = external_authority_case

    module, root, registry, _, _, _ = case

    acquired, provenance, assessment = (
        run_external_provenance_case(case)
    )

    issued = (
        acquired.assessed_at_utc
        + timedelta(seconds=1)
    )

    attestation = HistoricalAuthorityAttestation(
        authority_id=root.authority_id,
        authority_key_id=root.key_id,
        attestation_id="TEST_ATTESTATION",
        source_id="TEST_SOURCE",
        broker_id="TEST_BROKER",
        server_id="TEST_SERVER",
        account_profile_id="TEST_PROFILE",
        canonical_symbol="EURUSD",
        broker_symbol="EURUSD",
        evidence_type="contract_size",
        source_key_id="TEST_SOURCE_KEY",
        source_key_fingerprint="a" * 64,
        target_start_utc=utc(2024),
        target_end_utc=utc(2025),
        issued_at_utc=issued,
        expires_at_utc=issued + timedelta(days=1),
    )

    arguments = {
        "acquired": acquired,
        "provenance": provenance,
        "assessment": assessment,
        "authority_registry": registry,
        "authority_attestation": attestation,
        "assessed_at_utc": (
            issued + timedelta(seconds=1)
        ),
    }

    return module, arguments


def run_external_v3_case(case, **changes):

    module, arguments = case

    return module.prepare_external_authority_v3_inputs(
        **(arguments | changes)
    )


def test_external_v3_bridge_valid(external_v3_case):

    case = external_v3_case

    _, arguments = case

    result = run_external_v3_case(case)

    assert set(result) == {
        "authority_acquisition",
        "authority_key_document",
    }

    assert result["authority_acquisition"] == (
        arguments["provenance"]
    )

    assert result["authority_key_document"] == (
        arguments["acquired"].original_content
    )

    assert arguments["assessment"][
        "source_authenticated"
    ] is False

    assert arguments["assessment"][
        "release_authorized"
    ] is False


@pytest.mark.parametrize("field,reason", [
    (
        "acquired",
        "EXTERNAL_V3_ACQUISITION_INVALID",
    ),
    (
        "provenance",
        "EXTERNAL_V3_PROVENANCE_INVALID",
    ),
    (
        "assessment",
        "EXTERNAL_V3_ASSESSMENT_INVALID",
    ),
    (
        "authority_registry",
        "EXTERNAL_V3_REGISTRY_INVALID",
    ),
    (
        "authority_attestation",
        "EXTERNAL_V3_ATTESTATION_INVALID",
    ),
])
def test_external_v3_bridge_invalid_types(
    external_v3_case, field, reason,
):
    case = external_v3_case

    module, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_external_v3_case(
            case,
            **{field: object()},
        )


@pytest.mark.parametrize("field,value", [
    ("origin", "SYNTHETIC"),
    ("acquisition_id", "OTHER_ACQUISITION"),
    ("authority_id", "OTHER_AUTHORITY"),
    ("document_sha256", "0" * 64),
])
def test_external_v3_bridge_provenance_mismatch(
    external_v3_case, field, value,
):
    case = external_v3_case

    module, arguments = case

    changed = replace(
        arguments["provenance"],
        **{field: value},
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_PROVENANCE_BINDING_MISMATCH",
    ):
        run_external_v3_case(
            case,
            provenance=changed,
        )


@pytest.mark.parametrize("field", [
    "assessment_sha256",
    "source_authenticated",
    "model_eligible",
    "execution_authorized",
    "promotion_authorized",
    "release_authorized",
])
def test_external_v3_bridge_assessment_tampering(
    external_v3_case, field,
):
    case = external_v3_case

    module, arguments = case

    changed = dict(arguments["assessment"])

    changed[field] = (
        "0" * 64
        if field == "assessment_sha256"
        else True
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_ASSESSMENT_MISMATCH",
    ):
        run_external_v3_case(
            case,
            assessment=changed,
        )


@pytest.mark.parametrize("field", [
    "authority_id",
    "authority_key_id",
])
def test_external_v3_bridge_attestation_mismatch(
    external_v3_case, field,
):
    case = external_v3_case

    module, arguments = case

    changed = replace(
        arguments["authority_attestation"],
        **{field: "OTHER_ID"},
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_ATTESTATION_AUTHORITY_MISMATCH",
    ):
        run_external_v3_case(
            case,
            authority_attestation=changed,
        )


def test_external_v3_bridge_acquired_after_issuance(
    external_v3_case,
):
    case = external_v3_case

    module, arguments = case

    changed = replace(
        arguments["authority_attestation"],
        issued_at_utc=(
            arguments["acquired"].acquired_at_utc
            - timedelta(microseconds=1)
        ),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_CHRONOLOGY_INVALID",
    ):
        run_external_v3_case(
            case,
            authority_attestation=changed,
        )


def test_external_v3_bridge_future_issuance(
    external_v3_case,
):
    case = external_v3_case

    module, arguments = case

    changed = replace(
        arguments["authority_attestation"],
        issued_at_utc=(
            arguments["assessed_at_utc"]
            + timedelta(seconds=1)
        ),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_CHRONOLOGY_INVALID",
    ):
        run_external_v3_case(
            case,
            authority_attestation=changed,
        )


def test_external_v3_bridge_assessment_before_acquisition(
    external_v3_case,
):
    case = external_v3_case

    module, arguments = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_CHRONOLOGY_INVALID",
    ):
        run_external_v3_case(
            case,
            assessed_at_utc=(
                arguments["acquired"].acquired_at_utc
                - timedelta(seconds=1)
            ),
        )


def test_external_v3_bridge_naive_time(
    external_v3_case,
):
    case = external_v3_case

    module, arguments = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_TIME_INVALID",
    ):
        run_external_v3_case(
            case,
            assessed_at_utc=(
                arguments["assessed_at_utc"].replace(
                    tzinfo=None
                )
            ),
        )


def test_external_v3_bridge_tampered_content(
    external_v3_case,
):
    case = external_v3_case

    module, arguments = case

    acquired = arguments["acquired"]

    changed = replace(
        acquired,
        original_content=(
            acquired.original_content + b"tampered"
        ),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="ACQUISITION_CONTENT_DIGEST_MISMATCH",
    ):
        run_external_v3_case(
            case,
            acquired=changed,
        )


def test_external_v3_bridge_missing_expected_digest(
    external_v3_case,
):
    case = external_v3_case

    module, arguments = case

    acquired = arguments["acquired"]

    changed = module.acquire_historical_content(
        acquisition_id=acquired.acquisition_id,
        declared_source_id=acquired.declared_source_id,
        source_reference=acquired.source_reference,
        original_content=acquired.original_content,
        acquired_at_utc=acquired.acquired_at_utc,
        assessed_at_utc=acquired.assessed_at_utc,
        expected_content_sha256=None,
        max_content_bytes=65536,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_EXPECTED_DIGEST_REQUIRED",
    ):
        run_external_v3_case(
            case,
            acquired=changed,
        )



# B45C24E2 - External economic V3 integration tests.

EXTERNAL_ECONOMIC_V3_FLAGS = (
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
)


def external_economic_v3_digest(payload):

    unsigned = dict(payload)
    unsigned.pop("assessment_sha256", None)

    return digest(
        json.dumps(
            unsigned,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")
    )


@pytest.fixture
def external_economic_v3_case(
    external_v3_case, monkeypatch,
):

    from Core import economic_evidence_verifier as verifier

    module, arguments = external_v3_case

    record = object()
    calls = []

    result = {
        "protocol": (
            "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V3"
        ),
        "status": (
            "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
        ),
        **{
            field: False
            for field in EXTERNAL_ECONOMIC_V3_FLAGS
        },
    }

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    def simulated_verifier(received_record, **kwargs):

        calls.append(
            (received_record, kwargs)
        )

        return dict(result)

    monkeypatch.setattr(
        verifier,
        "assess_integrated_historical_economic_evidence_v3",
        simulated_verifier,
    )

    return module, arguments, record, calls, result


def run_external_economic_v3_case(case, **changes):

    module, arguments, record, _, _ = case

    return (
        module.assess_external_authority_economic_evidence_v3(
            record,
            **(arguments | changes),
        )
    )


def test_external_economic_v3_valid_integration(
    external_economic_v3_case,
):

    case = external_economic_v3_case

    _, arguments, record, calls, expected = case

    result = run_external_economic_v3_case(
        case,
        expected_scope="TEST_SCOPE",
    )

    assert result == expected

    assert len(calls) == 1

    received_record, received = calls[0]

    assert received_record is record

    assert received["authority_acquisition"] == (
        arguments["provenance"]
    )

    assert received["authority_key_document"] == (
        arguments["acquired"].original_content
    )

    assert received["authority_registry"] is (
        arguments["authority_registry"]
    )

    assert received["authority_attestation"] == (
        arguments["authority_attestation"]
    )

    assert received["assessed_at_utc"] == (
        arguments["assessed_at_utc"]
    )

    assert received["expected_scope"] == "TEST_SCOPE"

    for field in EXTERNAL_ECONOMIC_V3_FLAGS:
        assert result[field] is False


@pytest.mark.parametrize("field", [
    "authority_acquisition",
    "authority_key_document",
])
def test_external_economic_v3_reserved_input(
    external_economic_v3_case, field,
):

    case = external_economic_v3_case

    module, _, _, calls, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_RESERVED_INPUT",
    ):
        run_external_economic_v3_case(
            case,
            **{field: object()},
        )

    assert calls == []


def test_external_economic_v3_invalid_provenance(
    external_economic_v3_case,
):

    case = external_economic_v3_case

    module, arguments, _, calls, _ = case

    changed = replace(
        arguments["provenance"],
        acquisition_id="OTHER_ACQUISITION",
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_V3_PROVENANCE_BINDING_MISMATCH",
    ):
        run_external_economic_v3_case(
            case,
            provenance=changed,
        )

    assert calls == []


def test_external_economic_v3_invalid_result(
    external_economic_v3_case, monkeypatch,
):

    case = external_economic_v3_case

    module, _, _, _, _ = case

    from Core import economic_evidence_verifier as verifier

    monkeypatch.setattr(
        verifier,
        "assess_integrated_historical_economic_evidence_v3",
        lambda *args, **kwargs: object(),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_RESULT_INVALID",
    ):
        run_external_economic_v3_case(case)


def test_external_economic_v3_invalid_protocol(
    external_economic_v3_case,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result["protocol"] = "OTHER_PROTOCOL"

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_PROTOCOL_INVALID",
    ):
        run_external_economic_v3_case(case)


@pytest.mark.parametrize(
    "field",
    EXTERNAL_ECONOMIC_V3_FLAGS,
)
def test_external_economic_v3_unauthorized_state(
    external_economic_v3_case, field,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result[field] = True

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_UNAUTHORIZED_STATE",
    ):
        run_external_economic_v3_case(case)


@pytest.mark.parametrize(
    "field",
    EXTERNAL_ECONOMIC_V3_FLAGS,
)
def test_external_economic_v3_missing_security_flag(
    external_economic_v3_case, field,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result.pop(field)

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_UNAUTHORIZED_STATE",
    ):
        run_external_economic_v3_case(case)


@pytest.mark.parametrize("value", [
    None,
    "",
    123,
])
def test_external_economic_v3_invalid_digest(
    external_economic_v3_case, value,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result["assessment_sha256"] = value

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_DIGEST_INVALID",
    ):
        run_external_economic_v3_case(case)


def test_external_economic_v3_tampered_digest(
    external_economic_v3_case,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result["assessment_sha256"] = "0" * 64

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_DIGEST_MISMATCH",
    ):
        run_external_economic_v3_case(case)


def test_external_economic_v3_verifier_error(
    external_economic_v3_case, monkeypatch,
):

    case = external_economic_v3_case

    from Core import economic_evidence_verifier as verifier

    def rejected(*args, **kwargs):
        raise ValueError("TEST_V3_REJECTION")

    monkeypatch.setattr(
        verifier,
        "assess_integrated_historical_economic_evidence_v3",
        rejected,
    )

    with pytest.raises(
        ValueError,
        match="TEST_V3_REJECTION",
    ):
        run_external_economic_v3_case(case)



# B45C24F2 - Complete economic V3 trust contract.

@pytest.mark.parametrize("value", [
    None,
    "AUTHENTICATED",
    "ACCEPTED",
    "RELEASE_AUTHORIZED",
])
def test_external_economic_v3_invalid_status(
    external_economic_v3_case, value,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result["status"] = value

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_STATUS_INVALID",
    ):
        run_external_economic_v3_case(case)


def test_external_economic_v3_missing_status(
    external_economic_v3_case,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result.pop("status")

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_STATUS_INVALID",
    ):
        run_external_economic_v3_case(case)


def test_external_economic_v3_checkpoint_false(
    external_economic_v3_case,
):

    case = external_economic_v3_case

    _, _, _, _, result = case

    result[
        "independent_checkpoint_current_verified"
    ] = False

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    assessed = run_external_economic_v3_case(case)

    assert assessed[
        "independent_checkpoint_current_verified"
    ] is False


@pytest.mark.parametrize("value", [
    True,
    None,
    0,
    "FALSE",
])
def test_external_economic_v3_checkpoint_invalid(
    external_economic_v3_case, value,
):

    case = external_economic_v3_case

    module, _, _, _, result = case

    result[
        "independent_checkpoint_current_verified"
    ] = value

    result["assessment_sha256"] = (
        external_economic_v3_digest(result)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="EXTERNAL_ECONOMIC_V3_UNAUTHORIZED_STATE",
    ):
        run_external_economic_v3_case(case)



# B45C25B - Authority endpoint binding validation.

@pytest.fixture
def authority_endpoint_binding_case(
    external_authority_case,
):
    from datetime import datetime, timezone

    module, root, registry, _, request, _ = (
        external_authority_case
    )

    binding = module.HistoricalAuthorityEndpointBinding(
        binding_id="BINDING_TEST",
        authority_id=root.authority_id,
        authority_key_id=root.key_id,
        authority_key_fingerprint=root.fingerprint,
        endpoint=request.endpoint,
        provider_id="TEST_PROVIDER",
        channel_id="TEST_CHANNEL",
        acquisition_reference=root.acquisition_reference,
        valid_from_utc=datetime(
            2024, 1, 1, tzinfo=timezone.utc
        ),
        valid_until_utc=datetime(
            2026, 1, 1, tzinfo=timezone.utc
        ),
    )

    arguments = {
        "binding": binding,
        "request": request,
        "registry": registry,
        "provider_id": binding.provider_id,
        "channel_id": binding.channel_id,
        "acquisition_reference":
            binding.acquisition_reference,
        "assessed_at_utc": datetime(
            2025, 1, 1, tzinfo=timezone.utc
        ),
    }

    return module, arguments


def run_authority_endpoint_binding_case(
    case, **changes,
):
    module, arguments = case

    return (
        module.assess_historical_authority_endpoint_binding(
            **(arguments | changes)
        )
    )


def test_authority_endpoint_binding_valid(
    authority_endpoint_binding_case,
):
    import json
    import hashlib

    case = authority_endpoint_binding_case

    _, arguments = case

    result = run_authority_endpoint_binding_case(case)

    assert result["protocol"] == (
        "PHX_HISTORICAL_AUTHORITY_ENDPOINT_BINDING_V1"
    )

    assert result["status"] == (
        "PRELIMINARY_DECLARED_ENDPOINT_BINDING_RECONCILED"
    )

    assert result[
        "declared_endpoint_binding_reconciled"
    ] is True

    binding = arguments["binding"]

    for field in (
        "binding_id",
        "authority_id",
        "authority_key_id",
        "authority_key_fingerprint",
        "endpoint",
        "provider_id",
        "channel_id",
        "acquisition_reference",
    ):
        assert result[field] == getattr(binding, field)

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
        assert result[field] is False

    unsigned = dict(result)

    claimed = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert claimed == hashlib.sha256(
        encoded
    ).hexdigest()

    assert result == run_authority_endpoint_binding_case(
        case
    )


def test_authority_endpoint_binding_immutable(
    authority_endpoint_binding_case,
):
    from dataclasses import FrozenInstanceError

    _, arguments = authority_endpoint_binding_case

    binding = arguments["binding"]

    with pytest.raises(FrozenInstanceError):
        binding.provider_id = "ALTERED_PROVIDER"


@pytest.mark.parametrize("field, value, reason", [
    (
        "binding",
        None,
        "AUTHORITY_ENDPOINT_BINDING_INVALID",
    ),
    (
        "registry",
        None,
        "AUTHORITY_ENDPOINT_REGISTRY_INVALID",
    ),
    (
        "provider_id",
        "OTHER_PROVIDER",
        "AUTHORITY_ENDPOINT_PROVIDER_MISMATCH",
    ),
    (
        "channel_id",
        "OTHER_CHANNEL",
        "AUTHORITY_ENDPOINT_CHANNEL_MISMATCH",
    ),
    (
        "acquisition_reference",
        "OTHER_REFERENCE",
        "AUTHORITY_ENDPOINT_REFERENCE_MISMATCH",
    ),
])
def test_authority_endpoint_binding_invalid_input(
    authority_endpoint_binding_case,
    field,
    value,
    reason,
):
    case = authority_endpoint_binding_case

    module, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_authority_endpoint_binding_case(
            case, **{field: value}
        )


@pytest.mark.parametrize("field, value, reason", [
    (
        "authority_key_fingerprint",
        "invalid",
        "AUTHORITY_ENDPOINT_FINGERPRINT_INVALID",
    ),
    (
        "authority_key_fingerprint",
        "0" * 64,
        "AUTHORITY_ENDPOINT_KEY_MISMATCH",
    ),
    (
        "authority_key_id",
        "UNKNOWN_KEY",
        "AUTHORITY_ENDPOINT_ROOT_UNAVAILABLE",
    ),
    (
        "authority_id",
        "UNKNOWN_AUTHORITY",
        "AUTHORITY_ENDPOINT_SOURCE_MISMATCH",
    ),
    (
        "endpoint",
        None,
        "AUTHORITY_ENDPOINT_INVALID",
    ),
])
def test_authority_endpoint_binding_tampered(
    authority_endpoint_binding_case,
    field,
    value,
    reason,
):
    from dataclasses import replace

    case = authority_endpoint_binding_case

    module, arguments = case

    binding = replace(
        arguments["binding"],
        **{field: value},
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_authority_endpoint_binding_case(
            case, binding=binding
        )


@pytest.mark.parametrize("year", [2023, 2027])
def test_authority_endpoint_binding_outside_validity(
    authority_endpoint_binding_case,
    year,
):
    from datetime import datetime, timezone

    case = authority_endpoint_binding_case

    module, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_BINDING_EXPIRED",
    ):
        run_authority_endpoint_binding_case(
            case,
            assessed_at_utc=datetime(
                year, 1, 1, tzinfo=timezone.utc
            ),
        )


@pytest.mark.parametrize("boundary", [
    "valid_from_utc",
    "valid_until_utc",
])
def test_authority_endpoint_binding_boundary(
    authority_endpoint_binding_case,
    boundary,
):
    case = authority_endpoint_binding_case

    _, arguments = case

    binding = arguments["binding"]

    result = run_authority_endpoint_binding_case(
        case,
        assessed_at_utc=getattr(binding, boundary),
    )

    assert result[
        "declared_endpoint_binding_reconciled"
    ] is True


def test_authority_endpoint_binding_invalid_interval(
    authority_endpoint_binding_case,
):
    from dataclasses import replace

    case = authority_endpoint_binding_case

    module, arguments = case

    binding = arguments["binding"]

    invalid = replace(
        binding,
        valid_until_utc=binding.valid_from_utc,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_VALIDITY_INVALID",
    ):
        run_authority_endpoint_binding_case(
            case, binding=invalid
        )


def test_authority_endpoint_binding_root_reference(
    authority_endpoint_binding_case,
):
    from dataclasses import replace

    case = authority_endpoint_binding_case

    module, arguments = case

    binding = replace(
        arguments["binding"],
        acquisition_reference="ALTERED_REFERENCE",
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_ROOT_REFERENCE_MISMATCH",
    ):
        run_authority_endpoint_binding_case(
            case,
            binding=binding,
            acquisition_reference="ALTERED_REFERENCE",
        )


def test_authority_endpoint_binding_unapproved_endpoint(
    authority_endpoint_binding_case,
):
    from dataclasses import replace

    case = authority_endpoint_binding_case

    module, arguments = case

    request = replace(
        arguments["request"],
        endpoint="https://other.example/key.json",
    )

    with pytest.raises(
        module.HistoricalAcquisitionError
    ):
        run_authority_endpoint_binding_case(
            case, request=request
        )


def test_authority_endpoint_binding_naive_timestamp(
    authority_endpoint_binding_case,
):
    case = authority_endpoint_binding_case

    module, arguments = case

    with pytest.raises(
        module.HistoricalAcquisitionError
    ):
        run_authority_endpoint_binding_case(
            case,
            assessed_at_utc=arguments[
                "assessed_at_utc"
            ].replace(tzinfo=None),
        )



# B45C25C2 - Bound external acquisition validation.

@pytest.fixture
def bound_authority_case(external_authority_case):
    from datetime import datetime, timezone, timedelta

    module, root, registry, _, request, calls = (
        external_authority_case
    )

    now = datetime.now(timezone.utc)

    binding = module.HistoricalAuthorityEndpointBinding(
        binding_id="BOUND_TEST",
        authority_id=root.authority_id,
        authority_key_id=root.key_id,
        authority_key_fingerprint=root.fingerprint,
        endpoint=request.endpoint,
        provider_id="TEST_PROVIDER",
        channel_id="TEST_CHANNEL",
        acquisition_reference=root.acquisition_reference,
        valid_from_utc=now - timedelta(days=1),
        valid_until_utc=now + timedelta(days=1),
    )

    arguments = {
        "binding": binding,
        "request": request,
        "registry": registry,
        "provider_id": binding.provider_id,
        "channel_id": binding.channel_id,
        "acquisition_reference":
            binding.acquisition_reference,
    }

    return module, arguments, calls


def run_bound_authority_case(case, **changes):

    module, arguments, _ = case

    return module.acquire_bound_external_authority_provenance(
        **(arguments | changes)
    )


def test_bound_authority_valid(bound_authority_case):

    case = bound_authority_case

    _, arguments, calls = case

    acquired, provenance, assessment, before, after = (
        run_bound_authority_case(case)
    )

    binding = arguments["binding"]

    assert len(calls) == 1

    assert acquired.source_reference == binding.endpoint

    assert provenance.authority_id == binding.authority_id

    assert provenance.authority_key_id == (
        binding.authority_key_id
    )

    assert provenance.provider_id == binding.provider_id

    assert provenance.channel_id == binding.channel_id

    assert before[
        "declared_endpoint_binding_reconciled"
    ] is True

    assert after[
        "declared_endpoint_binding_reconciled"
    ] is True

    assert before["binding_id"] == after["binding_id"]

    for result in (assessment, before, after):
        for field in (
            "source_authenticated",
            "model_eligible",
            "execution_authorized",
            "promotion_authorized",
            "release_authorized",
        ):
            assert result[field] is False


@pytest.mark.parametrize("field, value", [
    ("provider_id", "OTHER_PROVIDER"),
    ("channel_id", "OTHER_CHANNEL"),
    ("acquisition_reference", "OTHER_REFERENCE"),
    ("registry", None),
    ("binding", None),
])
def test_bound_authority_precheck_rejection(
    bound_authority_case,
    field,
    value,
):

    case = bound_authority_case

    module, _, calls = case

    with pytest.raises(module.HistoricalAcquisitionError):
        run_bound_authority_case(
            case, **{field: value}
        )

    assert len(calls) == 0


def test_bound_authority_expired_before_acquisition(
    bound_authority_case,
):
    from dataclasses import replace
    from datetime import timedelta

    case = bound_authority_case

    module, arguments, calls = case

    binding = arguments["binding"]

    expired = replace(
        binding,
        valid_until_utc=(
            binding.valid_from_utc
            + timedelta(seconds=1)
        ),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_BINDING_EXPIRED",
    ):
        run_bound_authority_case(
            case, binding=expired
        )

    assert len(calls) == 0


def test_bound_authority_postcheck_rejection(
    bound_authority_case,
    monkeypatch,
):

    case = bound_authority_case

    module, _, calls = case

    original = (
        module.assess_historical_authority_endpoint_binding
    )

    assessments = []

    def reject_second(*args, **kwargs):

        assessments.append(1)

        if len(assessments) == 2:
            raise module.HistoricalAcquisitionError(
                "AUTHORITY_ENDPOINT_BINDING_EXPIRED"
            )

        return original(*args, **kwargs)

    monkeypatch.setattr(
        module,
        "assess_historical_authority_endpoint_binding",
        reject_second,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_BINDING_EXPIRED",
    ):
        run_bound_authority_case(case)

    assert len(assessments) == 2
    assert len(calls) == 1


def test_bound_authority_changed_binding(
    bound_authority_case,
    monkeypatch,
):

    case = bound_authority_case

    module, _, _ = case

    original = (
        module.assess_historical_authority_endpoint_binding
    )

    assessments = []

    def alter_second(*args, **kwargs):

        result = original(*args, **kwargs)

        assessments.append(1)

        if len(assessments) == 2:
            result["binding_id"] = "ALTERED_BINDING"

        return result

    monkeypatch.setattr(
        module,
        "assess_historical_authority_endpoint_binding",
        alter_second,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_BINDING_CHANGED",
    ):
        run_bound_authority_case(case)


@pytest.mark.parametrize("field, value", [
    ("authority_id", "OTHER_AUTHORITY"),
    ("authority_key_id", "OTHER_KEY"),
    ("authority_key_fingerprint", "0" * 64),
    ("provider_id", "OTHER_PROVIDER"),
    ("channel_id", "OTHER_CHANNEL"),
    ("acquisition_reference", "OTHER_REFERENCE"),
    ("acquisition_id", "OTHER_ACQUISITION"),
    ("document_sha256", "0" * 64),
    ("origin", "SYNTHETIC"),
])
def test_bound_authority_tampered_provenance(
    bound_authority_case,
    monkeypatch,
    field,
    value,
):
    from dataclasses import replace

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        provenance = replace(
            provenance, **{field: value}
        )

        return acquired, provenance, assessment

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_PROVENANCE_MISMATCH",
    ):
        run_bound_authority_case(case)


@pytest.mark.parametrize("field, value", [
    ("acquisition_id", "OTHER_ACQUISITION"),
    ("declared_source_id", "OTHER_AUTHORITY"),
    ("source_reference", "https://other.example/key.json"),
])
def test_bound_authority_tampered_content_identity(
    bound_authority_case,
    monkeypatch,
    field,
    value,
):
    from dataclasses import replace

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        return (
            replace(acquired, **{field: value}),
            provenance,
            assessment,
        )

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_CONTENT_IDENTITY_MISMATCH",
    ):
        run_bound_authority_case(case)


def test_bound_authority_tampered_original_bytes(
    bound_authority_case,
    monkeypatch,
):
    from dataclasses import replace

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        return (
            replace(
                acquired,
                original_content=(
                    acquired.original_content + b" altered"
                ),
            ),
            provenance,
            assessment,
        )

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(module.HistoricalAcquisitionError):
        run_bound_authority_case(case)


def test_bound_authority_invalid_chronology(
    bound_authority_case,
    monkeypatch,
):
    from dataclasses import replace
    from datetime import timedelta

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        return (
            replace(
                acquired,
                acquired_at_utc=(
                    acquired.assessed_at_utc
                    + timedelta(days=1)
                ),
            ),
            provenance,
            assessment,
        )

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_CHRONOLOGY_INVALID",
    ):
        run_bound_authority_case(case)


@pytest.mark.parametrize("field", [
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
])
@pytest.mark.parametrize("operation", [
    "set_true",
    "remove",
])
def test_bound_authority_unauthorized_assessment(
    bound_authority_case,
    monkeypatch,
    field,
    operation,
):

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        assessment = dict(assessment)

        if operation == "set_true":
            assessment[field] = True
        else:
            assessment.pop(field)

        return acquired, provenance, assessment

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_UNAUTHORIZED_STATE",
    ):
        run_bound_authority_case(case)


def test_bound_authority_invalid_assessment_status(
    bound_authority_case,
    monkeypatch,
):

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        assessment = dict(assessment)

        assessment["status"] = "AUTHENTICATED"

        return acquired, provenance, assessment

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_ASSESSMENT_STATUS_INVALID",
    ):
        run_bound_authority_case(case)



# B45C25C4 - Complete provenance assessment reconciliation.

@pytest.mark.parametrize("operation", [
    "digest_changed",
    "digest_removed",
    "extra_field",
    "forged_identity",
    "forged_identity_rehashed",
    "missing_protocol",
    "invalid_protocol",
])
def test_bound_authority_assessment_reconciliation(
    bound_authority_case,
    monkeypatch,
    operation,
):
    import json
    import hashlib

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        assessment = dict(assessment)

        if operation == "digest_changed":
            assessment["assessment_sha256"] = "0" * 64

        elif operation == "digest_removed":
            assessment.pop("assessment_sha256")

        elif operation == "extra_field":
            assessment["unexpected_field"] = True

        elif operation in (
            "forged_identity",
            "forged_identity_rehashed",
        ):
            assessment["authority_id"] = "FORGED_AUTHORITY"

            if operation == "forged_identity_rehashed":

                unsigned = dict(assessment)

                unsigned.pop("assessment_sha256")

                encoded = json.dumps(
                    unsigned,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                    allow_nan=False,
                ).encode("ascii")

                assessment["assessment_sha256"] = (
                    hashlib.sha256(encoded).hexdigest()
                )

        elif operation == "missing_protocol":
            assessment.pop("protocol")

        elif operation == "invalid_protocol":
            assessment["protocol"] = "FORGED_PROTOCOL"

        return acquired, provenance, assessment

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_ASSESSMENT_MISMATCH",
    ):
        run_bound_authority_case(case)


@pytest.mark.parametrize("invalid_value", [
    float("nan"),
    float("inf"),
    object(),
    b"invalid_bytes",
])
def test_bound_authority_assessment_invalid_encoding(
    bound_authority_case,
    monkeypatch,
    invalid_value,
):

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    def tampered(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        assessment = dict(assessment)

        assessment["invalid_field"] = invalid_value

        return acquired, provenance, assessment

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="BOUND_AUTHORITY_ASSESSMENT_ENCODING_INVALID",
    ):
        run_bound_authority_case(case)


def test_bound_authority_assessment_recomputed_return(
    bound_authority_case,
    monkeypatch,
):

    case = bound_authority_case

    module, _, _ = case

    original = module.acquire_external_authority_provenance

    supplied = []

    def capture(**kwargs):

        acquired, provenance, assessment = original(
            **kwargs
        )

        supplied.append(assessment)

        return acquired, provenance, assessment

    monkeypatch.setattr(
        module,
        "acquire_external_authority_provenance",
        capture,
    )

    _, _, assessment, _, _ = (
        run_bound_authority_case(case)
    )

    assert len(supplied) == 1

    assert assessment == supplied[0]

    assert assessment is not supplied[0]

    assert assessment["source_authenticated"] is False

    assert assessment["release_authorized"] is False



# B45C25D2 - Controlled authority configuration validation.

@pytest.fixture
def authority_configuration_case(
    authority_endpoint_binding_case,
):
    import hashlib

    module, arguments = authority_endpoint_binding_case

    binding = arguments["binding"]

    configuration = (
        module.HistoricalAuthorityEndpointConfiguration(
            configuration_id="CONFIGURATION_TEST",
            bindings=(binding,),
        )
    )

    document = (
        module.canonical_authority_endpoint_configuration(
            configuration
        )
    )

    resolver_arguments = {
        "configuration": configuration,
        "expected_configuration_sha256":
            hashlib.sha256(document).hexdigest(),
        "binding_id": binding.binding_id,
        "authority_id": binding.authority_id,
        "authority_key_id": binding.authority_key_id,
        "request": arguments["request"],
        "registry": arguments["registry"],
        "assessed_at_utc": arguments["assessed_at_utc"],
    }

    return module, resolver_arguments


def run_authority_configuration_case(
    case, **changes,
):
    module, arguments = case

    return module.resolve_configured_authority_endpoint(
        **(arguments | changes)
    )


def test_authority_configuration_valid(
    authority_configuration_case,
):
    case = authority_configuration_case

    _, arguments = case

    binding, assessment = (
        run_authority_configuration_case(case)
    )

    assert binding == (
        arguments["configuration"].bindings[0]
    )

    assert assessment["status"] == (
        "PRELIMINARY_DECLARED_ENDPOINT_BINDING_RECONCILED"
    )

    for field in (
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert assessment[field] is False


def test_authority_configuration_immutable(
    authority_configuration_case,
):
    from dataclasses import FrozenInstanceError

    _, arguments = authority_configuration_case

    configuration = arguments["configuration"]

    with pytest.raises(FrozenInstanceError):
        configuration.configuration_id = "ALTERED"

    assert configuration.source_authenticated is False

    assert configuration.release_authorized is False


def test_authority_configuration_order_independent(
    authority_configuration_case,
):
    from dataclasses import replace

    module, arguments = authority_configuration_case

    configuration = arguments["configuration"]

    first = configuration.bindings[0]

    second = replace(
        first,
        binding_id="SECOND_BINDING",
        endpoint="https://second.example/key.json",
    )

    forward = replace(
        configuration,
        bindings=(first, second),
    )

    reverse = replace(
        configuration,
        bindings=(second, first),
    )

    assert (
        module.canonical_authority_endpoint_configuration(
            forward
        )
        ==
        module.canonical_authority_endpoint_configuration(
            reverse
        )
    )


@pytest.mark.parametrize("operation, reason", [
    (
        "invalid_configuration",
        "AUTHORITY_CONFIGURATION_INVALID",
    ),
    (
        "empty_bindings",
        "AUTHORITY_CONFIGURATION_BINDINGS_INVALID",
    ),
    (
        "mutable_bindings",
        "AUTHORITY_CONFIGURATION_BINDINGS_INVALID",
    ),
    (
        "invalid_binding",
        "AUTHORITY_CONFIGURATION_BINDING_INVALID",
    ),
    (
        "too_many_bindings",
        "AUTHORITY_CONFIGURATION_BINDINGS_INVALID",
    ),
    (
        "duplicate_id",
        "AUTHORITY_CONFIGURATION_DUPLICATE_ID",
    ),
    (
        "duplicate_route",
        "AUTHORITY_CONFIGURATION_DUPLICATE_ROUTE",
    ),
])
def test_authority_configuration_invalid_structure(
    authority_configuration_case,
    operation,
    reason,
):
    from dataclasses import replace

    module, arguments = authority_configuration_case

    configuration = arguments["configuration"]

    binding = configuration.bindings[0]

    if operation == "invalid_configuration":
        configuration = None

    elif operation == "empty_bindings":
        configuration = replace(
            configuration, bindings=()
        )

    elif operation == "mutable_bindings":
        configuration = replace(
            configuration, bindings=[binding]
        )

    elif operation == "invalid_binding":
        configuration = replace(
            configuration, bindings=(None,)
        )

    elif operation == "too_many_bindings":
        configuration = replace(
            configuration, bindings=(binding,) * 1025
        )

    elif operation == "duplicate_id":
        configuration = replace(
            configuration,
            bindings=(binding, binding),
        )

    elif operation == "duplicate_route":
        configuration = replace(
            configuration,
            bindings=(
                binding,
                replace(
                    binding,
                    binding_id="SECOND_BINDING",
                ),
            ),
        )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        module.canonical_authority_endpoint_configuration(
            configuration
        )


@pytest.mark.parametrize("endpoint", [
    "http://authority.example/key.json",
    "https://user:password@authority.example/key.json",
    "https://authority.example:8443/key.json",
    "https://authority.example/key.json?query=1",
    "https://authority.example/key.json#fragment",
    "https://authority.example/key.json?",
    "https://authority.example/key.json#",
    "https://authority.example/key file.json",
    "https://authority.example/" + chr(92) + "key.json",
    "https://authority.example/" + chr(10) + "key.json",
])
def test_authority_configuration_invalid_endpoint(
    authority_configuration_case,
    endpoint,
):
    from dataclasses import replace

    module, arguments = authority_configuration_case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        endpoint=endpoint,
    )

    configuration = replace(
        configuration,
        bindings=(binding,),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_CONFIGURATION_ENDPOINT_INVALID",
    ):
        module.canonical_authority_endpoint_configuration(
            configuration
        )


@pytest.mark.parametrize("pin", [
    None,
    "invalid",
    "0" * 64,
])
def test_authority_configuration_invalid_pin(
    authority_configuration_case,
    pin,
):
    case = authority_configuration_case

    module, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_CONFIGURATION_(PIN_INVALID|DIGEST_MISMATCH)",
    ):
        run_authority_configuration_case(
            case,
            expected_configuration_sha256=pin,
        )


@pytest.mark.parametrize("field, value, reason", [
    (
        "binding_id",
        "UNKNOWN_BINDING",
        "AUTHORITY_CONFIGURATION_BINDING_UNAVAILABLE",
    ),
    (
        "authority_id",
        "UNKNOWN_AUTHORITY",
        "AUTHORITY_CONFIGURATION_IDENTITY_MISMATCH",
    ),
    (
        "authority_key_id",
        "UNKNOWN_KEY",
        "AUTHORITY_CONFIGURATION_IDENTITY_MISMATCH",
    ),
])
def test_authority_configuration_unknown_identity(
    authority_configuration_case,
    field,
    value,
    reason,
):
    case = authority_configuration_case

    module, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_authority_configuration_case(
            case, **{field: value}
        )


def test_authority_configuration_tampered_binding(
    authority_configuration_case,
):
    from dataclasses import replace

    case = authority_configuration_case

    module, arguments = case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        provider_id="UNAPPROVED_PROVIDER",
    )

    altered = replace(
        configuration,
        bindings=(binding,),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_CONFIGURATION_DIGEST_MISMATCH",
    ):
        run_authority_configuration_case(
            case, configuration=altered
        )


def test_authority_configuration_unapproved_request(
    authority_configuration_case,
):
    from dataclasses import replace

    case = authority_configuration_case

    module, arguments = case

    request = replace(
        arguments["request"],
        endpoint="https://unapproved.example/key.json",
    )

    with pytest.raises(module.HistoricalAcquisitionError):
        run_authority_configuration_case(
            case, request=request
        )


def test_authority_configuration_expired_binding(
    authority_configuration_case,
):
    from datetime import timedelta

    case = authority_configuration_case

    module, arguments = case

    binding = arguments["configuration"].bindings[0]

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_BINDING_EXPIRED",
    ):
        run_authority_configuration_case(
            case,
            assessed_at_utc=(
                binding.valid_until_utc
                + timedelta(seconds=1)
            ),
        )


def test_authority_configuration_invalid_fingerprint(
    authority_configuration_case,
):
    from dataclasses import replace

    module, arguments = authority_configuration_case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        authority_key_fingerprint="invalid",
    )

    altered = replace(
        configuration,
        bindings=(binding,),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_CONFIGURATION_FINGERPRINT_INVALID",
    ):
        module.canonical_authority_endpoint_configuration(
            altered
        )



# B45C25D4 - Configured acquisition integration tests.

@pytest.fixture
def configured_authority_case(bound_authority_case):
    import hashlib

    module, arguments, calls = bound_authority_case

    binding = arguments["binding"]

    configuration = (
        module.HistoricalAuthorityEndpointConfiguration(
            configuration_id="CONFIGURED_ACQUISITION_TEST",
            bindings=(binding,),
        )
    )

    document = (
        module.canonical_authority_endpoint_configuration(
            configuration
        )
    )

    configured_arguments = {
        "configuration": configuration,
        "expected_configuration_sha256":
            hashlib.sha256(document).hexdigest(),
        "binding_id": binding.binding_id,
        "authority_id": binding.authority_id,
        "authority_key_id": binding.authority_key_id,
        "request": arguments["request"],
        "registry": arguments["registry"],
    }

    return module, configured_arguments, calls


def run_configured_authority_case(case, **changes):

    module, arguments, _ = case

    return module.acquire_configured_external_authority_provenance(
        **(arguments | changes)
    )


def test_configured_authority_valid(
    configured_authority_case,
):
    import json
    import hashlib

    case = configured_authority_case

    _, arguments, calls = case

    acquired, provenance, assessment, configured = (
        run_configured_authority_case(case)
    )

    binding = arguments["configuration"].bindings[0]

    assert len(calls) == 1

    assert configured["status"] == (
        "PRELIMINARY_CONFIGURED_ACQUISITION_RECONCILED"
    )

    assert configured["configuration_sha256"] == (
        arguments["expected_configuration_sha256"]
    )

    assert configured["binding_id"] == binding.binding_id

    assert provenance.provider_id == binding.provider_id

    assert provenance.channel_id == binding.channel_id

    assert acquired.source_reference == binding.endpoint

    assert configured["original_content_sha256"] == (
        acquired.original_content_sha256
    )

    assert configured["provenance_assessment_sha256"] == (
        assessment["assessment_sha256"]
    )

    assert configured[
        "declared_configuration_reconciled"
    ] is True

    assert configured[
        "independent_configuration_authenticity_verified"
    ] is False

    unsigned = dict(configured)

    digest = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest == hashlib.sha256(encoded).hexdigest()

    for field in (
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert configured[field] is False


@pytest.mark.parametrize("field, value", [
    ("configuration", None),
    ("expected_configuration_sha256", "0" * 64),
    ("expected_configuration_sha256", None),
    ("binding_id", "UNKNOWN_BINDING"),
    ("authority_id", "UNKNOWN_AUTHORITY"),
    ("authority_key_id", "UNKNOWN_KEY"),
    ("registry", None),
])
def test_configured_authority_precheck_rejection(
    configured_authority_case,
    field,
    value,
):

    case = configured_authority_case

    module, _, calls = case

    with pytest.raises(module.HistoricalAcquisitionError):
        run_configured_authority_case(
            case, **{field: value}
        )

    assert len(calls) == 0


def test_configured_authority_unapproved_endpoint(
    configured_authority_case,
):
    from dataclasses import replace

    case = configured_authority_case

    module, arguments, calls = case

    request = replace(
        arguments["request"],
        endpoint="https://unapproved.example/key.json",
    )

    with pytest.raises(module.HistoricalAcquisitionError):
        run_configured_authority_case(
            case, request=request
        )

    assert len(calls) == 0


def test_configured_authority_tampered_configuration(
    configured_authority_case,
):
    from dataclasses import replace

    case = configured_authority_case

    module, arguments, calls = case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        provider_id="UNAPPROVED_PROVIDER",
    )

    altered = replace(
        configuration,
        bindings=(binding,),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_CONFIGURATION_DIGEST_MISMATCH",
    ):
        run_configured_authority_case(
            case, configuration=altered
        )

    assert len(calls) == 0


def test_configured_authority_postcheck_rejection(
    configured_authority_case,
    monkeypatch,
):

    case = configured_authority_case

    module, _, calls = case

    original = module.resolve_configured_authority_endpoint

    checks = []

    def reject_second(*args, **kwargs):

        checks.append(1)

        if len(checks) == 2:
            raise module.HistoricalAcquisitionError(
                "AUTHORITY_ENDPOINT_BINDING_EXPIRED"
            )

        return original(*args, **kwargs)

    monkeypatch.setattr(
        module,
        "resolve_configured_authority_endpoint",
        reject_second,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="AUTHORITY_ENDPOINT_BINDING_EXPIRED",
    ):
        run_configured_authority_case(case)

    assert len(checks) == 2

    assert len(calls) == 1


@pytest.mark.parametrize("invalid_result", [
    None,
    (),
    (None,) * 4,
    [None] * 5,
])
def test_configured_authority_invalid_result(
    configured_authority_case,
    monkeypatch,
    invalid_result,
):

    case = configured_authority_case

    module, _, _ = case

    monkeypatch.setattr(
        module,
        "acquire_bound_external_authority_provenance",
        lambda **kwargs: invalid_result,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURED_AUTHORITY_RESULT_INVALID",
    ):
        run_configured_authority_case(case)


@pytest.mark.parametrize("field, value", [
    ("authority_id", "OTHER_AUTHORITY"),
    ("authority_key_id", "OTHER_KEY"),
    ("provider_id", "OTHER_PROVIDER"),
    ("channel_id", "OTHER_CHANNEL"),
    ("acquisition_reference", "OTHER_REFERENCE"),
    ("document_sha256", "0" * 64),
])
def test_configured_authority_tampered_provenance(
    configured_authority_case,
    monkeypatch,
    field,
    value,
):
    from dataclasses import replace

    case = configured_authority_case

    module, _, _ = case

    original = (
        module.acquire_bound_external_authority_provenance
    )

    def tampered(**kwargs):

        acquired, provenance, assessment, before, after = (
            original(**kwargs)
        )

        provenance = replace(
            provenance, **{field: value}
        )

        return acquired, provenance, assessment, before, after

    monkeypatch.setattr(
        module,
        "acquire_bound_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURED_AUTHORITY_IDENTITY_MISMATCH",
    ):
        run_configured_authority_case(case)


@pytest.mark.parametrize("field, value, reason", [
    (
        "assessment_sha256",
        "0" * 64,
        "CONFIGURED_AUTHORITY_BINDING_DIGEST_MISMATCH",
    ),
    (
        "binding_id",
        "ALTERED_BINDING",
        "CONFIGURED_AUTHORITY_BINDING_ASSESSMENT_MISMATCH",
    ),
    (
        "status",
        "AUTHENTICATED",
        "CONFIGURED_AUTHORITY_BINDING_STATUS_INVALID",
    ),
    (
        "declared_endpoint_binding_reconciled",
        False,
        "CONFIGURED_AUTHORITY_BINDING_UNRECONCILED",
    ),
])
def test_configured_authority_tampered_binding_assessment(
    configured_authority_case,
    monkeypatch,
    field,
    value,
    reason,
):

    case = configured_authority_case

    module, _, _ = case

    original = (
        module.acquire_bound_external_authority_provenance
    )

    def tampered(**kwargs):

        acquired, provenance, assessment, before, after = (
            original(**kwargs)
        )

        after = dict(after)

        after[field] = value

        return acquired, provenance, assessment, before, after

    monkeypatch.setattr(
        module,
        "acquire_bound_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_configured_authority_case(case)


@pytest.mark.parametrize("field", [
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
])
def test_configured_authority_unauthorized_binding_state(
    configured_authority_case,
    monkeypatch,
    field,
):

    case = configured_authority_case

    module, _, _ = case

    original = (
        module.acquire_bound_external_authority_provenance
    )

    def tampered(**kwargs):

        acquired, provenance, assessment, before, after = (
            original(**kwargs)
        )

        after = dict(after)

        after[field] = True

        return acquired, provenance, assessment, before, after

    monkeypatch.setattr(
        module,
        "acquire_bound_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURED_AUTHORITY_UNAUTHORIZED_BINDING_STATE",
    ):
        run_configured_authority_case(case)


@pytest.mark.parametrize("field", [
    "source_authenticated",
    "model_eligible",
    "execution_authorized",
    "promotion_authorized",
    "release_authorized",
])
def test_configured_authority_unauthorized_provenance_state(
    configured_authority_case,
    monkeypatch,
    field,
):

    case = configured_authority_case

    module, _, _ = case

    original = (
        module.acquire_bound_external_authority_provenance
    )

    def tampered(**kwargs):

        acquired, provenance, assessment, before, after = (
            original(**kwargs)
        )

        assessment = dict(assessment)

        assessment[field] = True

        return acquired, provenance, assessment, before, after

    monkeypatch.setattr(
        module,
        "acquire_bound_external_authority_provenance",
        tampered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURED_AUTHORITY_UNAUTHORIZED_STATE",
    ):
        run_configured_authority_case(case)



# B45C26B - Configuration authorization contract tests.


@pytest.fixture
def configuration_authorization_case(
    authority_configuration_case,
):
    from datetime import datetime, timezone

    module, arguments = authority_configuration_case

    configuration = arguments["configuration"]

    authorization = (
        module.HistoricalAuthorityConfigurationAuthorization(
            authorization_id="AUTHORIZATION_TEST",
            configuration_id=configuration.configuration_id,
            configuration_sha256=(
                arguments["expected_configuration_sha256"]
            ),
            signer_id="CONFIGURATION_SIGNER_TEST",
            signer_key_id="SIGNER_KEY_TEST",
            signer_key_fingerprint="a" * 64,
            revision=1,
            issued_at_utc=datetime(
                2024, 12, 1, tzinfo=timezone.utc
            ),
            valid_from_utc=datetime(
                2024, 12, 2, tzinfo=timezone.utc
            ),
            valid_until_utc=datetime(
                2026, 1, 1, tzinfo=timezone.utc
            ),
        )
    )

    return module, {
        "authorization": authorization,
        "configuration": configuration,
        "assessed_at_utc": datetime(
            2025, 1, 1, tzinfo=timezone.utc
        ),
    }


def run_configuration_authorization_case(
    case,
    **changes,
):

    module, arguments = case

    return (
        module.reconcile_authority_configuration_authorization(
            **(arguments | changes)
        )
    )


def test_b45c26_authorization_valid(
    configuration_authorization_case,
):
    import hashlib
    import json

    case = configuration_authorization_case

    module, arguments = case

    authorization = arguments["authorization"]

    result = run_configuration_authorization_case(case)

    assert result["status"] == (
        "PRELIMINARY_CONFIGURATION_AUTHORIZATION_RECONCILED"
    )

    assert result["authorization_id"] == (
        authorization.authorization_id
    )

    assert result["configuration_id"] == (
        authorization.configuration_id
    )

    assert result["configuration_sha256"] == (
        authorization.configuration_sha256
    )

    assert result["signer_id"] == authorization.signer_id

    assert result["signer_key_id"] == (
        authorization.signer_key_id
    )

    assert result["signer_key_fingerprint"] == (
        authorization.signer_key_fingerprint
    )

    assert result["revision"] == 1

    assert result[
        "declared_configuration_authorization_reconciled"
    ] is True

    document = (
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    assert result["authorization_sha256"] == (
        hashlib.sha256(document).hexdigest()
    )

    unsigned = dict(result)

    digest = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest == hashlib.sha256(encoded).hexdigest()

    assert result == run_configuration_authorization_case(
        case
    )

    for field in (
        "configuration_signature_verified",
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
        assert result[field] is False


def test_b45c26_authorization_immutable(
    configuration_authorization_case,
):
    from dataclasses import FrozenInstanceError

    _, arguments = configuration_authorization_case

    authorization = arguments["authorization"]

    with pytest.raises(FrozenInstanceError):
        authorization.revision = 2


def test_b45c26_authorization_canonical_document(
    configuration_authorization_case,
):
    import json

    module, arguments = configuration_authorization_case

    authorization = arguments["authorization"]

    canonical = (
        module.canonical_authority_configuration_authorization
    )

    document = canonical(authorization)

    assert type(document) is bytes

    assert document == canonical(authorization)

    payload = json.loads(document)

    assert payload["protocol"] == (
        "PHX_HISTORICAL_AUTHORITY_CONFIGURATION_AUTHORIZATION_V1"
    )

    assert payload["revision"] == 1

    assert payload["configuration_sha256"] == (
        authorization.configuration_sha256
    )

    assert document == json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


@pytest.mark.parametrize("field, value", [
    ("authorization_id", ""),
    ("authorization_id", "invalid identity"),
    ("configuration_id", None),
    ("configuration_id", "invalid identity"),
    ("signer_id", ""),
    ("signer_id", "invalid identity"),
    ("signer_key_id", None),
    ("signer_key_id", "invalid identity"),
])
def test_b45c26_authorization_invalid_identity(
    configuration_authorization_case,
    field,
    value,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    altered = replace(
        arguments["authorization"],
        **{field: value},
    )

    with pytest.raises(module.HistoricalAcquisitionError):
        run_configuration_authorization_case(
            case, authorization=altered
        )


@pytest.mark.parametrize("field, value", [
    ("configuration_sha256", None),
    ("configuration_sha256", "a" * 63),
    ("configuration_sha256", "A" * 64),
    ("configuration_sha256", "z" * 64),
    ("signer_key_fingerprint", None),
    ("signer_key_fingerprint", "a" * 63),
    ("signer_key_fingerprint", "A" * 64),
    ("signer_key_fingerprint", "z" * 64),
])
def test_b45c26_authorization_invalid_digest(
    configuration_authorization_case,
    field,
    value,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    altered = replace(
        arguments["authorization"],
        **{field: value},
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_DIGEST_INVALID",
    ):
        run_configuration_authorization_case(
            case, authorization=altered
        )


@pytest.mark.parametrize("revision", [
    0,
    -1,
    True,
    False,
    1.0,
    "1",
    None,
    9223372036854775808,
])
def test_b45c26_authorization_invalid_revision(
    configuration_authorization_case,
    revision,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    altered = replace(
        arguments["authorization"],
        revision=revision,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_REVISION_INVALID",
    ):
        run_configuration_authorization_case(
            case, authorization=altered
        )


@pytest.mark.parametrize("revision", [
    1,
    9223372036854775807,
])
def test_b45c26_authorization_revision_boundary(
    configuration_authorization_case,
    revision,
):
    from dataclasses import replace

    case = configuration_authorization_case

    _, arguments = case

    altered = replace(
        arguments["authorization"],
        revision=revision,
    )

    result = run_configuration_authorization_case(
        case, authorization=altered
    )

    assert result["revision"] == revision

    assert result[
        "configuration_rollback_protection_verified"
    ] is False


@pytest.mark.parametrize("field", [
    "issued_at_utc",
    "valid_from_utc",
    "valid_until_utc",
])
def test_b45c26_authorization_naive_timestamp(
    configuration_authorization_case,
    field,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    authorization = arguments["authorization"]

    naive = getattr(
        authorization, field
    ).replace(tzinfo=None)

    altered = replace(
        authorization,
        **{field: naive},
    )

    with pytest.raises(module.HistoricalAcquisitionError):
        run_configuration_authorization_case(
            case, authorization=altered
        )


@pytest.mark.parametrize("scenario", [
    "issued_after_valid_from",
    "equal_validity_bounds",
    "reversed_validity_bounds",
])
def test_b45c26_authorization_invalid_chronology(
    configuration_authorization_case,
    scenario,
):
    from dataclasses import replace
    from datetime import timedelta

    case = configuration_authorization_case

    module, arguments = case

    authorization = arguments["authorization"]

    if scenario == "issued_after_valid_from":

        altered = replace(
            authorization,
            issued_at_utc=(
                authorization.valid_from_utc
                + timedelta(seconds=1)
            ),
        )

    elif scenario == "equal_validity_bounds":

        altered = replace(
            authorization,
            valid_until_utc=authorization.valid_from_utc,
        )

    else:

        altered = replace(
            authorization,
            valid_until_utc=(
                authorization.valid_from_utc
                - timedelta(seconds=1)
            ),
        )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_CHRONOLOGY_INVALID",
    ):
        run_configuration_authorization_case(
            case, authorization=altered
        )


@pytest.mark.parametrize("boundary", [
    "before",
    "after",
])
def test_b45c26_authorization_outside_validity(
    configuration_authorization_case,
    boundary,
):
    from datetime import timedelta

    case = configuration_authorization_case

    module, arguments = case

    authorization = arguments["authorization"]

    if boundary == "before":

        assessed = (
            authorization.valid_from_utc
            - timedelta(microseconds=1)
        )

    else:

        assessed = (
            authorization.valid_until_utc
            + timedelta(microseconds=1)
        )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_OUTSIDE_VALIDITY",
    ):
        run_configuration_authorization_case(
            case, assessed_at_utc=assessed
        )


@pytest.mark.parametrize("boundary", [
    "valid_from_utc",
    "valid_until_utc",
])
def test_b45c26_authorization_validity_boundary(
    configuration_authorization_case,
    boundary,
):

    case = configuration_authorization_case

    _, arguments = case

    assessed = getattr(
        arguments["authorization"],
        boundary,
    )

    result = run_configuration_authorization_case(
        case, assessed_at_utc=assessed
    )

    assert result[
        "declared_configuration_authorization_reconciled"
    ] is True

    assert result["source_authenticated"] is False


def test_b45c26_authorization_configuration_id_mismatch(
    configuration_authorization_case,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    altered = replace(
        arguments["authorization"],
        configuration_id="OTHER_CONFIGURATION",
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_ID_MISMATCH",
    ):
        run_configuration_authorization_case(
            case, authorization=altered
        )


def test_b45c26_authorization_configuration_digest_mismatch(
    configuration_authorization_case,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    altered = replace(
        arguments["authorization"],
        configuration_sha256="0" * 64,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_DIGEST_MISMATCH",
    ):
        run_configuration_authorization_case(
            case, authorization=altered
        )


def test_b45c26_authorization_tampered_configuration(
    configuration_authorization_case,
):
    from dataclasses import replace

    case = configuration_authorization_case

    module, arguments = case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        provider_id="ALTERED_PROVIDER",
    )

    altered = replace(
        configuration,
        bindings=(binding,),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_DIGEST_MISMATCH",
    ):
        run_configuration_authorization_case(
            case, configuration=altered
        )


@pytest.mark.parametrize("field", [
    "authorization",
    "configuration",
    "assessed_at_utc",
])
def test_b45c26_authorization_invalid_input(
    configuration_authorization_case,
    field,
):

    case = configuration_authorization_case

    module, _ = case

    with pytest.raises(module.HistoricalAcquisitionError):
        run_configuration_authorization_case(
            case, **{field: None}
        )


def test_b45c26_authorization_declared_digest_not_trust(
    configuration_authorization_case,
):
    from dataclasses import replace
    import hashlib

    case = configuration_authorization_case

    module, arguments = case

    configuration = arguments["configuration"]

    altered_binding = replace(
        configuration.bindings[0],
        provider_id="OTHER_PROVIDER",
    )

    altered_configuration = replace(
        configuration,
        bindings=(altered_binding,),
    )

    document = (
        module.canonical_authority_endpoint_configuration(
            altered_configuration
        )
    )

    altered_authorization = replace(
        arguments["authorization"],
        configuration_sha256=(
            hashlib.sha256(document).hexdigest()
        ),
    )

    result = run_configuration_authorization_case(
        case,
        configuration=altered_configuration,
        authorization=altered_authorization,
    )

    assert result[
        "declared_configuration_authorization_reconciled"
    ] is True

    assert result["configuration_signature_verified"] is False

    assert result[
        "independent_configuration_authenticity_verified"
    ] is False

    assert result["source_authenticated"] is False

    assert result["release_authorized"] is False



# B45C26C2 - Real Ed25519 configuration signature tests.


@pytest.fixture
def configuration_signature_case(
    configuration_authorization_case,
):
    from dataclasses import replace
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )

    module, arguments = configuration_authorization_case

    private_key = Ed25519PrivateKey.generate()

    public_key = private_key.public_key().public_bytes(
        Encoding.Raw,
        PublicFormat.Raw,
    )

    authorization = replace(
        arguments["authorization"],
        signer_key_fingerprint=(
            hashlib.sha256(public_key).hexdigest()
        ),
    )

    document = (
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    signature = private_key.sign(document)

    return module, {
        **arguments,
        "authorization": authorization,
        "signer_public_key": public_key,
        "signature": signature,
    }, private_key


def run_configuration_signature_case(
    case,
    **changes,
):

    module, arguments, _ = case

    return (
        module.verify_authority_configuration_authorization_signature(
            **(arguments | changes)
        )
    )


def test_b45c26_signature_valid(
    configuration_signature_case,
):
    import hashlib
    import json

    case = configuration_signature_case

    module, arguments, _ = case

    authorization = arguments["authorization"]

    result = run_configuration_signature_case(case)

    assert result["status"] == (
        "PRELIMINARY_DECLARED_CONFIGURATION_SIGNATURE_VALID"
    )

    assert result["protocol"] == (
        "PHX_HISTORICAL_CONFIGURATION_SIGNATURE_ASSESSMENT_V1"
    )

    assert result["signature_algorithm"] == "Ed25519"

    assert result["configuration_signature_verified"] is True

    assert result["declared_signer_fingerprint_matched"] is True

    assert result[
        "declared_configuration_authorization_reconciled"
    ] is True

    assert result["configuration_id"] == (
        authorization.configuration_id
    )

    assert result["configuration_sha256"] == (
        authorization.configuration_sha256
    )

    assert result["signer_id"] == authorization.signer_id

    assert result["signer_key_id"] == (
        authorization.signer_key_id
    )

    assert result["signer_key_fingerprint"] == (
        hashlib.sha256(
            arguments["signer_public_key"]
        ).hexdigest()
    )

    assert result["signature_sha256"] == (
        hashlib.sha256(
            arguments["signature"]
        ).hexdigest()
    )

    document = (
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    assert result["authorization_sha256"] == (
        hashlib.sha256(document).hexdigest()
    )

    preliminary = (
        module.reconcile_authority_configuration_authorization(
            authorization,
            configuration=arguments["configuration"],
            assessed_at_utc=arguments["assessed_at_utc"],
        )
    )

    assert result["authorization_assessment_sha256"] == (
        preliminary["assessment_sha256"]
    )

    unsigned = dict(result)

    digest = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest == hashlib.sha256(encoded).hexdigest()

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
        assert result[field] is False


def test_b45c26_signature_deterministic(
    configuration_signature_case,
):

    case = configuration_signature_case

    first = run_configuration_signature_case(case)

    second = run_configuration_signature_case(case)

    assert first == second

    assert first is not second


@pytest.mark.parametrize("public_key", [
    None,
    "",
    b"",
    b"x" * 31,
    b"x" * 33,
    bytearray(32),
])
def test_b45c26_signature_invalid_public_key(
    configuration_signature_case,
    public_key,
):

    case = configuration_signature_case

    module, _, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_SIGNER_PUBLIC_KEY_INVALID",
    ):
        run_configuration_signature_case(
            case,
            signer_public_key=public_key,
        )


@pytest.mark.parametrize("signature", [
    None,
    "",
    b"",
    b"x" * 63,
    b"x" * 65,
    bytearray(64),
])
def test_b45c26_signature_invalid_encoding(
    configuration_signature_case,
    signature,
):

    case = configuration_signature_case

    module, _, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_SIGNATURE_INVALID",
    ):
        run_configuration_signature_case(
            case,
            signature=signature,
        )


def test_b45c26_signature_tampered(
    configuration_signature_case,
):

    case = configuration_signature_case

    module, arguments, _ = case

    signature = arguments["signature"]

    altered = bytes([
        signature[0] ^ 1
    ]) + signature[1:]

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_SIGNATURE_REJECTED",
    ):
        run_configuration_signature_case(
            case,
            signature=altered,
        )


def test_b45c26_signature_wrong_public_key(
    configuration_signature_case,
):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )

    case = configuration_signature_case

    module, _, _ = case

    other_key = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(
            Encoding.Raw,
            PublicFormat.Raw,
        )
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_SIGNER_FINGERPRINT_MISMATCH",
    ):
        run_configuration_signature_case(
            case,
            signer_public_key=other_key,
        )


@pytest.mark.parametrize("field", [
    "authorization_id",
    "signer_id",
    "signer_key_id",
    "revision",
    "issued_at_utc",
    "valid_from_utc",
    "valid_until_utc",
    "signer_key_fingerprint",
])
def test_b45c26_signature_signed_field_tampering(
    configuration_signature_case,
    field,
):
    from dataclasses import replace
    from datetime import timedelta

    case = configuration_signature_case

    module, arguments, _ = case

    authorization = arguments["authorization"]

    if field == "revision":

        value = authorization.revision + 1

    elif field.endswith("_utc"):

        value = (
            getattr(authorization, field)
            - timedelta(seconds=1)
        )

    elif field == "signer_key_fingerprint":

        fingerprint = authorization.signer_key_fingerprint

        value = (
            ("1" if fingerprint[0] == "0" else "0")
            + fingerprint[1:]
        )

    else:

        value = "ALTERED_IDENTITY"

    altered = replace(
        authorization,
        **{field: value},
    )

    reason = (
        "CONFIGURATION_SIGNER_FINGERPRINT_MISMATCH"
        if field == "signer_key_fingerprint"
        else "CONFIGURATION_AUTHORIZATION_SIGNATURE_REJECTED"
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_configuration_signature_case(
            case,
            authorization=altered,
        )


def test_b45c26_signature_tampered_configuration(
    configuration_signature_case,
):
    from dataclasses import replace

    case = configuration_signature_case

    module, arguments, _ = case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        provider_id="ALTERED_PROVIDER",
    )

    altered = replace(
        configuration,
        bindings=(binding,),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_DIGEST_MISMATCH",
    ):
        run_configuration_signature_case(
            case,
            configuration=altered,
        )


def test_b45c26_signature_configuration_and_digest_replaced(
    configuration_signature_case,
):
    from dataclasses import replace
    import hashlib

    case = configuration_signature_case

    module, arguments, _ = case

    configuration = arguments["configuration"]

    binding = replace(
        configuration.bindings[0],
        provider_id="REPLACED_PROVIDER",
    )

    altered_configuration = replace(
        configuration,
        bindings=(binding,),
    )

    document = (
        module.canonical_authority_endpoint_configuration(
            altered_configuration
        )
    )

    altered_authorization = replace(
        arguments["authorization"],
        configuration_sha256=(
            hashlib.sha256(document).hexdigest()
        ),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_SIGNATURE_REJECTED",
    ):
        run_configuration_signature_case(
            case,
            configuration=altered_configuration,
            authorization=altered_authorization,
        )


@pytest.mark.parametrize("boundary", [
    "before",
    "after",
    "valid_from",
    "valid_until",
])
def test_b45c26_signature_validity(
    configuration_signature_case,
    boundary,
):
    from datetime import timedelta

    case = configuration_signature_case

    module, arguments, _ = case

    authorization = arguments["authorization"]

    if boundary == "before":

        assessed = (
            authorization.valid_from_utc
            - timedelta(microseconds=1)
        )

    elif boundary == "after":

        assessed = (
            authorization.valid_until_utc
            + timedelta(microseconds=1)
        )

    elif boundary == "valid_from":

        assessed = authorization.valid_from_utc

    else:

        assessed = authorization.valid_until_utc

    if boundary in ("before", "after"):

        with pytest.raises(
            module.HistoricalAcquisitionError,
            match="CONFIGURATION_AUTHORIZATION_OUTSIDE_VALIDITY",
        ):
            run_configuration_signature_case(
                case,
                assessed_at_utc=assessed,
            )

    else:

        result = run_configuration_signature_case(
            case,
            assessed_at_utc=assessed,
        )

        assert result[
            "configuration_signature_verified"
        ] is True

        assert result["source_authenticated"] is False


def test_b45c26_signature_self_signed_not_trusted(
    configuration_signature_case,
):
    from dataclasses import replace
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )

    case = configuration_signature_case

    module, arguments, _ = case

    other_private = Ed25519PrivateKey.generate()

    other_public = (
        other_private.public_key().public_bytes(
            Encoding.Raw,
            PublicFormat.Raw,
        )
    )

    authorization = replace(
        arguments["authorization"],
        signer_key_fingerprint=(
            hashlib.sha256(other_public).hexdigest()
        ),
    )

    document = (
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    signature = other_private.sign(document)

    result = run_configuration_signature_case(
        case,
        authorization=authorization,
        signer_public_key=other_public,
        signature=signature,
    )

    assert result[
        "configuration_signature_verified"
    ] is True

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
        assert result[field] is False



# B45C26D2 - Configuration trust anchor tests.


@pytest.fixture
def configuration_anchor_case(
    configuration_signature_case,
):
    from datetime import datetime, timezone
    import hashlib

    module, arguments, private_key = (
        configuration_signature_case
    )

    authorization = arguments["authorization"]

    anchor = (
        module.HistoricalAuthorityConfigurationTrustAnchor(
            anchor_id="CONFIGURATION_ANCHOR_TEST",
            signer_id=authorization.signer_id,
            signer_key_id=authorization.signer_key_id,
            signer_public_key=arguments["signer_public_key"],
            signer_key_fingerprint=(
                authorization.signer_key_fingerprint
            ),
            configuration_id=authorization.configuration_id,
            purpose=(
                "HISTORICAL_AUTHORITY_CONFIGURATION_SIGNING"
            ),
            valid_from_utc=datetime(
                2024, 1, 1, tzinfo=timezone.utc
            ),
            valid_until_utc=datetime(
                2027, 1, 1, tzinfo=timezone.utc
            ),
        )
    )

    document = (
        module.canonical_authority_configuration_trust_anchor(
            anchor
        )
    )

    return module, {
        "authorization": authorization,
        "configuration": arguments["configuration"],
        "anchor": anchor,
        "expected_anchor_sha256": (
            hashlib.sha256(document).hexdigest()
        ),
        "signature": arguments["signature"],
        "assessed_at_utc": arguments["assessed_at_utc"],
    }, private_key


def run_configuration_anchor_case(case, **changes):

    module, arguments, _ = case

    return (
        module.verify_anchored_authority_configuration_authorization(
            **(arguments | changes)
        )
    )


def configuration_anchor_digest(module, anchor):

    import hashlib

    return hashlib.sha256(
        module.canonical_authority_configuration_trust_anchor(
            anchor
        )
    ).hexdigest()


def test_b45c26_anchor_valid(configuration_anchor_case):

    import hashlib
    import json

    case = configuration_anchor_case

    module, arguments, _ = case

    anchor = arguments["anchor"]

    result = run_configuration_anchor_case(case)

    assert result["protocol"] == (
        "PHX_HISTORICAL_ANCHORED_CONFIGURATION_ASSESSMENT_V1"
    )

    assert result["status"] == (
        "PRELIMINARY_DECLARED_ANCHOR_SIGNATURE_VALID"
    )

    assert result["anchor_id"] == anchor.anchor_id

    assert result["anchor_sha256"] == (
        arguments["expected_anchor_sha256"]
    )

    assert result["configuration_id"] == (
        anchor.configuration_id
    )

    assert result["signer_key_fingerprint"] == (
        anchor.signer_key_fingerprint
    )

    for field in (
        "declared_anchor_digest_matched",
        "declared_anchor_scope_matched",
        "declared_anchor_signer_matched",
        "configuration_signature_verified",
    ):
        assert result[field] is True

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
        assert result[field] is False

    unsigned = dict(result)

    digest = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert digest == hashlib.sha256(encoded).hexdigest()

    assert result == run_configuration_anchor_case(case)


def test_b45c26_anchor_immutable(configuration_anchor_case):

    from dataclasses import FrozenInstanceError

    _, arguments, _ = configuration_anchor_case

    with pytest.raises(FrozenInstanceError):
        arguments["anchor"].anchor_id = "ALTERED"


@pytest.mark.parametrize("pin", [
    None,
    "",
    "a" * 63,
    "A" * 64,
    "z" * 64,
    b"a" * 64,
])
def test_b45c26_anchor_invalid_pin(
    configuration_anchor_case,
    pin,
):

    case = configuration_anchor_case

    module, _, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_TRUST_ANCHOR_PIN_INVALID",
    ):
        run_configuration_anchor_case(
            case,
            expected_anchor_sha256=pin,
        )


def test_b45c26_anchor_wrong_pin(configuration_anchor_case):

    case = configuration_anchor_case

    module, _, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_TRUST_ANCHOR_DIGEST_MISMATCH",
    ):
        run_configuration_anchor_case(
            case,
            expected_anchor_sha256="0" * 64,
        )


@pytest.mark.parametrize("field,value", [
    ("anchor_id", ""),
    ("signer_id", "invalid identity"),
    ("signer_key_id", None),
    ("configuration_id", ""),
    ("purpose", "OTHER_PURPOSE"),
    ("purpose", None),
    ("signer_public_key", b"x" * 31),
    ("signer_public_key", b"x" * 33),
    ("signer_public_key", bytearray(32)),
    ("signer_key_fingerprint", "A" * 64),
    ("signer_key_fingerprint", "z" * 64),
    ("signer_key_fingerprint", "0" * 64),
])
def test_b45c26_anchor_invalid_contract(
    configuration_anchor_case,
    field,
    value,
):

    from dataclasses import replace

    case = configuration_anchor_case

    module, arguments, _ = case

    altered = replace(
        arguments["anchor"],
        **{field: value},
    )

    with pytest.raises(module.HistoricalAcquisitionError):

        run_configuration_anchor_case(
            case,
            anchor=altered,
        )


@pytest.mark.parametrize("field", [
    "anchor_id",
    "signer_id",
    "signer_key_id",
    "configuration_id",
])
def test_b45c26_anchor_tampered_document(
    configuration_anchor_case,
    field,
):

    from dataclasses import replace

    case = configuration_anchor_case

    module, arguments, _ = case

    altered = replace(
        arguments["anchor"],
        **{field: "ALTERED_IDENTITY"},
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_TRUST_ANCHOR_DIGEST_MISMATCH",
    ):
        run_configuration_anchor_case(
            case,
            anchor=altered,
        )


@pytest.mark.parametrize("field,reason", [
    (
        "signer_id",
        "CONFIGURATION_TRUST_ANCHOR_SIGNER_MISMATCH",
    ),
    (
        "signer_key_id",
        "CONFIGURATION_TRUST_ANCHOR_KEY_ID_MISMATCH",
    ),
    (
        "configuration_id",
        "CONFIGURATION_TRUST_ANCHOR_SCOPE_MISMATCH",
    ),
])
def test_b45c26_anchor_rehashed_scope_mismatch(
    configuration_anchor_case,
    field,
    reason,
):

    from dataclasses import replace

    case = configuration_anchor_case

    module, arguments, _ = case

    altered = replace(
        arguments["anchor"],
        **{field: "OTHER_IDENTITY"},
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_configuration_anchor_case(
            case,
            anchor=altered,
            expected_anchor_sha256=(
                configuration_anchor_digest(module, altered)
            ),
        )


@pytest.mark.parametrize("boundary", [
    "before",
    "after",
])
def test_b45c26_anchor_outside_validity(
    configuration_anchor_case,
    boundary,
):

    from datetime import timedelta

    case = configuration_anchor_case

    module, arguments, _ = case

    anchor = arguments["anchor"]

    assessed = (
        anchor.valid_from_utc - timedelta(microseconds=1)
        if boundary == "before"
        else anchor.valid_until_utc + timedelta(microseconds=1)
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_TRUST_ANCHOR_OUTSIDE_VALIDITY",
    ):
        run_configuration_anchor_case(
            case,
            assessed_at_utc=assessed,
        )


@pytest.mark.parametrize("scenario", [
    "equal_bounds",
    "reversed_bounds",
    "naive_from",
    "naive_until",
])
def test_b45c26_anchor_invalid_chronology(
    configuration_anchor_case,
    scenario,
):

    from dataclasses import replace
    from datetime import timedelta

    case = configuration_anchor_case

    module, arguments, _ = case

    anchor = arguments["anchor"]

    if scenario == "equal_bounds":

        altered = replace(
            anchor,
            valid_until_utc=anchor.valid_from_utc,
        )

    elif scenario == "reversed_bounds":

        altered = replace(
            anchor,
            valid_until_utc=(
                anchor.valid_from_utc - timedelta(seconds=1)
            ),
        )

    elif scenario == "naive_from":

        altered = replace(
            anchor,
            valid_from_utc=(
                anchor.valid_from_utc.replace(tzinfo=None)
            ),
        )

    else:

        altered = replace(
            anchor,
            valid_until_utc=(
                anchor.valid_until_utc.replace(tzinfo=None)
            ),
        )

    with pytest.raises(module.HistoricalAcquisitionError):

        run_configuration_anchor_case(
            case,
            anchor=altered,
        )


@pytest.mark.parametrize("boundary", [
    "issued",
    "expires",
])
def test_b45c26_anchor_authorization_containment(
    configuration_anchor_case,
    boundary,
):

    from dataclasses import replace
    from datetime import timedelta

    case = configuration_anchor_case

    module, arguments, _ = case

    anchor = arguments["anchor"]

    authorization = arguments["authorization"]

    if boundary == "issued":

        altered = replace(
            anchor,
            valid_from_utc=(
                authorization.issued_at_utc
                + timedelta(microseconds=1)
            ),
        )

    else:

        altered = replace(
            anchor,
            valid_until_utc=(
                authorization.valid_until_utc
                - timedelta(microseconds=1)
            ),
        )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_OUTSIDE_ANCHOR_VALIDITY",
    ):
        run_configuration_anchor_case(
            case,
            anchor=altered,
            expected_anchor_sha256=(
                configuration_anchor_digest(module, altered)
            ),
        )


def test_b45c26_anchor_containment_inclusive(
    configuration_anchor_case,
):

    from dataclasses import replace

    case = configuration_anchor_case

    module, arguments, _ = case

    authorization = arguments["authorization"]

    anchor = replace(
        arguments["anchor"],
        valid_from_utc=authorization.issued_at_utc,
        valid_until_utc=authorization.valid_until_utc,
    )

    result = run_configuration_anchor_case(
        case,
        anchor=anchor,
        expected_anchor_sha256=(
            configuration_anchor_digest(module, anchor)
        ),
        assessed_at_utc=authorization.valid_until_utc,
    )

    assert result["configuration_signature_verified"] is True

    assert result["source_authenticated"] is False


def test_b45c26_anchor_tampered_signature(
    configuration_anchor_case,
):

    case = configuration_anchor_case

    module, arguments, _ = case

    signature = arguments["signature"]

    altered = bytes([
        signature[0] ^ 1
    ]) + signature[1:]

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_AUTHORIZATION_SIGNATURE_REJECTED",
    ):
        run_configuration_anchor_case(
            case,
            signature=altered,
        )


@pytest.mark.parametrize("replace_pin", [False, True])
def test_b45c26_anchor_replacement_key_rejected(
    configuration_anchor_case,
    replace_pin,
):

    from dataclasses import replace
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )

    case = configuration_anchor_case

    module, arguments, _ = case

    other_public = (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(Encoding.Raw, PublicFormat.Raw)
    )

    altered = replace(
        arguments["anchor"],
        signer_public_key=other_public,
        signer_key_fingerprint=(
            hashlib.sha256(other_public).hexdigest()
        ),
    )

    pin = (
        configuration_anchor_digest(module, altered)
        if replace_pin
        else arguments["expected_anchor_sha256"]
    )

    reason = (
        "CONFIGURATION_TRUST_ANCHOR_KEY_MISMATCH"
        if replace_pin
        else "CONFIGURATION_TRUST_ANCHOR_DIGEST_MISMATCH"
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match=reason,
    ):
        run_configuration_anchor_case(
            case,
            anchor=altered,
            expected_anchor_sha256=pin,
        )


def test_b45c26_anchor_coordinated_replacement_not_independent(
    configuration_anchor_case,
):

    from dataclasses import replace
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )

    case = configuration_anchor_case

    module, arguments, _ = case

    private_key = Ed25519PrivateKey.generate()

    public_key = private_key.public_key().public_bytes(
        Encoding.Raw,
        PublicFormat.Raw,
    )

    fingerprint = hashlib.sha256(public_key).hexdigest()

    anchor = replace(
        arguments["anchor"],
        signer_public_key=public_key,
        signer_key_fingerprint=fingerprint,
    )

    authorization = replace(
        arguments["authorization"],
        signer_key_fingerprint=fingerprint,
    )

    signature = private_key.sign(
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    result = run_configuration_anchor_case(
        case,
        anchor=anchor,
        authorization=authorization,
        signature=signature,
        expected_anchor_sha256=(
            configuration_anchor_digest(module, anchor)
        ),
    )

    assert result["configuration_signature_verified"] is True

    assert result["declared_anchor_digest_matched"] is True

    for field in (
        "trusted_signer_key_verified",
        "independent_anchor_authenticity_verified",
        "independent_configuration_authenticity_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert result[field] is False


@pytest.mark.parametrize("field", [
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
])
@pytest.mark.parametrize("mutation", ["true", "missing"])
def test_b45c26_anchor_unauthorized_assessment(
    configuration_anchor_case,
    monkeypatch,
    field,
    mutation,
):

    case = configuration_anchor_case

    module, _, _ = case

    original = (
        module.verify_authority_configuration_authorization_signature
    )

    def altered_verifier(*args, **kwargs):

        result = original(*args, **kwargs)

        if mutation == "true":

            result[field] = True

        else:

            result.pop(field)

        return result

    monkeypatch.setattr(
        module,
        "verify_authority_configuration_authorization_signature",
        altered_verifier,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_ANCHORED_UNAUTHORIZED_STATE",
    ):
        run_configuration_anchor_case(case)


@pytest.mark.parametrize("scenario", [
    "not_dictionary",
    "invalid_status",
    "signature_false",
])
def test_b45c26_anchor_invalid_signature_assessment(
    configuration_anchor_case,
    monkeypatch,
    scenario,
):

    case = configuration_anchor_case

    module, _, _ = case

    original = (
        module.verify_authority_configuration_authorization_signature
    )

    def altered_verifier(*args, **kwargs):

        result = original(*args, **kwargs)

        if scenario == "not_dictionary":

            return None

        if scenario == "invalid_status":

            result["status"] = "INVALID"

        else:

            result["configuration_signature_verified"] = False

        return result

    monkeypatch.setattr(
        module,
        "verify_authority_configuration_authorization_signature",
        altered_verifier,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_ANCHORED_SIGNATURE_INVALID",
    ):
        run_configuration_anchor_case(case)



# B45C26F3A - Integrated configuration registration.


@pytest.fixture
def registered_configuration_case(
    configuration_anchor_case,
    tmp_path,
):

    from Database.historical_configuration_revision_store import (
        HistoricalConfigurationRevisionStore,
    )

    module, arguments, private_key = (
        configuration_anchor_case
    )

    store = HistoricalConfigurationRevisionStore.initialize(
        tmp_path / "registered_configuration.sqlite"
    )

    return module, {
        **arguments,
        "revision_store": store,
    }, private_key


def run_registered_configuration_case(case, **changes):

    module, arguments, _ = case

    return module.register_anchored_authority_configuration(
        **(arguments | changes)
    )


def signed_configuration_revision(case, revision, **changes):

    from dataclasses import replace

    module, arguments, private_key = case

    authorization = replace(
        arguments["authorization"],
        revision=revision,
        **changes,
    )

    signature = private_key.sign(
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    return {
        "authorization": authorization,
        "signature": signature,
    }


def test_b45c26_registered_valid(
    registered_configuration_case,
):

    import hashlib
    import json

    case = registered_configuration_case

    _, arguments, _ = case

    result = run_registered_configuration_case(case)

    assert result["protocol"] == (
        "PHX_HISTORICAL_REGISTERED_CONFIGURATION_V1"
    )

    assert result["status"] == (
        "PRELIMINARY_ANCHORED_CONFIGURATION_REGISTERED"
    )

    assert result["revision"] == (
        arguments["authorization"].revision
    )

    assert result["revision_event_sequence"] == 1

    assert result["idempotent_replay"] is False

    for field in (
        "configuration_signature_verified",
        "declared_anchor_reconciled",
        "local_revision_history_checked",
    ):
        assert result[field] is True

    for field in (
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
    ):
        assert result[field] is False

    assert result["revision_checkpoint"] == (
        arguments["revision_store"].checkpoint()
    )

    unsigned = dict(result)

    supplied = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert supplied == hashlib.sha256(encoded).hexdigest()


def test_b45c26_registered_idempotent(
    registered_configuration_case,
):

    case = registered_configuration_case

    first = run_registered_configuration_case(case)

    second = run_registered_configuration_case(case)

    assert first["idempotent_replay"] is False

    assert second["idempotent_replay"] is True

    assert first["revision_event_sha256"] == (
        second["revision_event_sha256"]
    )

    assert second["revision_checkpoint"]["event_count"] == 1


def test_b45c26_registered_new_revision(
    registered_configuration_case,
):

    case = registered_configuration_case

    run_registered_configuration_case(case)

    result = run_registered_configuration_case(
        case,
        **signed_configuration_revision(case, 2),
    )

    assert result["revision"] == 2

    assert result["revision_event_sequence"] == 2

    assert result["idempotent_replay"] is False


def test_b45c26_registered_signed_rollback(
    registered_configuration_case,
):

    case = registered_configuration_case

    module, arguments, _ = case

    run_registered_configuration_case(
        case,
        **signed_configuration_revision(case, 2),
    )

    before = arguments["revision_store"].checkpoint()

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        run_registered_configuration_case(case)

    assert arguments["revision_store"].checkpoint() == before


def test_b45c26_registered_signed_conflict(
    registered_configuration_case,
):

    case = registered_configuration_case

    module, arguments, _ = case

    run_registered_configuration_case(case)

    before = arguments["revision_store"].checkpoint()

    altered = signed_configuration_revision(
        case,
        1,
        authorization_id="CONFLICTING_AUTHORIZATION",
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_CONFLICT",
    ):
        run_registered_configuration_case(
            case,
            **altered,
        )

    assert arguments["revision_store"].checkpoint() == before


@pytest.mark.parametrize("signature", [
    None,
    b"",
    b"x" * 63,
    b"x" * 65,
    b"x" * 64,
])
def test_b45c26_registered_invalid_signature_no_write(
    registered_configuration_case,
    signature,
):

    case = registered_configuration_case

    module, arguments, _ = case

    before = arguments["revision_store"].checkpoint()

    with pytest.raises(module.HistoricalAcquisitionError):

        run_registered_configuration_case(
            case,
            signature=signature,
        )

    assert arguments["revision_store"].checkpoint() == before


def test_b45c26_registered_invalid_pin_no_write(
    registered_configuration_case,
):

    case = registered_configuration_case

    module, arguments, _ = case

    before = arguments["revision_store"].checkpoint()

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_TRUST_ANCHOR_DIGEST_MISMATCH",
    ):
        run_registered_configuration_case(
            case,
            expected_anchor_sha256="0" * 64,
        )

    assert arguments["revision_store"].checkpoint() == before


def test_b45c26_registered_expired_no_write(
    registered_configuration_case,
):

    from datetime import timedelta

    case = registered_configuration_case

    module, arguments, _ = case

    before = arguments["revision_store"].checkpoint()

    expired = (
        arguments["authorization"].valid_until_utc
        + timedelta(microseconds=1)
    )

    with pytest.raises(module.HistoricalAcquisitionError):

        run_registered_configuration_case(
            case,
            assessed_at_utc=expired,
        )

    assert arguments["revision_store"].checkpoint() == before


@pytest.mark.parametrize("invalid_store", [
    None,
    {},
    "STORE",
    object(),
])
def test_b45c26_registered_invalid_store(
    registered_configuration_case,
    invalid_store,
):

    case = registered_configuration_case

    module, _, _ = case

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_STORE_INVALID",
    ):
        run_registered_configuration_case(
            case,
            revision_store=invalid_store,
        )


def test_b45c26_registered_reopen_blocks_rollback(
    registered_configuration_case,
):

    from Database.historical_configuration_revision_store import (
        HistoricalConfigurationRevisionStore,
    )

    case = registered_configuration_case

    module, arguments, _ = case

    run_registered_configuration_case(
        case,
        **signed_configuration_revision(case, 2),
    )

    store = arguments["revision_store"]

    reopened = HistoricalConfigurationRevisionStore(
        store.path,
        expected_checkpoint=store.checkpoint(),
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        run_registered_configuration_case(
            case,
            revision_store=reopened,
        )


def test_b45c26_registered_restored_database_rejected(
    registered_configuration_case,
):

    case = registered_configuration_case

    module, arguments, _ = case

    store = arguments["revision_store"]

    run_registered_configuration_case(case)

    old = store.path.read_bytes()

    run_registered_configuration_case(
        case,
        **signed_configuration_revision(case, 2),
    )

    store.path.write_bytes(old)

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_CHECKPOINT_ROLLBACK",
    ):
        run_registered_configuration_case(
            case,
            **signed_configuration_revision(case, 3),
        )


@pytest.mark.parametrize("field", [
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
])
@pytest.mark.parametrize("mutation", ["true", "missing"])
def test_b45c26_registered_unauthorized_anchor_no_write(
    registered_configuration_case,
    monkeypatch,
    field,
    mutation,
):

    case = registered_configuration_case

    module, arguments, _ = case

    before = arguments["revision_store"].checkpoint()

    verifier = (
        module.verify_anchored_authority_configuration_authorization
    )

    def altered(*args, **kwargs):

        result = verifier(*args, **kwargs)

        if mutation == "true":

            result[field] = True

        else:

            result.pop(field)

        return result

    monkeypatch.setattr(
        module,
        "verify_anchored_authority_configuration_authorization",
        altered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_ANCHORED_UNAUTHORIZED_STATE",
    ):
        run_registered_configuration_case(case)

    assert arguments["revision_store"].checkpoint() == before


@pytest.mark.parametrize("field", [
    "configuration_id",
    "configuration_sha256",
    "authorization_id",
    "authorization_sha256",
    "anchor_id",
    "anchor_sha256",
    "signer_id",
    "signer_key_id",
    "signer_key_fingerprint",
    "revision",
    "signature_sha256",
    "assessed_at_utc",
])
def test_b45c26_registered_anchor_identity_mismatch(
    registered_configuration_case,
    monkeypatch,
    field,
):

    case = registered_configuration_case

    module, arguments, _ = case

    before = arguments["revision_store"].checkpoint()

    verifier = (
        module.verify_anchored_authority_configuration_authorization
    )

    def altered(*args, **kwargs):

        result = verifier(*args, **kwargs)

        result[field] = (
            999 if field == "revision" else "ALTERED"
        )

        return result

    monkeypatch.setattr(
        module,
        "verify_anchored_authority_configuration_authorization",
        altered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_ANCHORED_ASSESSMENT_MISMATCH",
    ):
        run_registered_configuration_case(case)

    assert arguments["revision_store"].checkpoint() == before


def test_b45c26_registered_anchor_digest_mismatch(
    registered_configuration_case,
    monkeypatch,
):

    case = registered_configuration_case

    module, arguments, _ = case

    before = arguments["revision_store"].checkpoint()

    verifier = (
        module.verify_anchored_authority_configuration_authorization
    )

    def altered(*args, **kwargs):

        result = verifier(*args, **kwargs)

        result["assessment_sha256"] = "0" * 64

        return result

    monkeypatch.setattr(
        module,
        "verify_anchored_authority_configuration_authorization",
        altered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_ANCHORED_ASSESSMENT_DIGEST_MISMATCH",
    ):
        run_registered_configuration_case(case)

    assert arguments["revision_store"].checkpoint() == before



# B45C26F3B - Registered external acquisition integration.


@pytest.fixture
def registered_external_case(
    configured_authority_case,
    tmp_path,
):

    import hashlib

    from datetime import datetime, timedelta, timezone

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
    )

    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        PublicFormat,
    )

    from Database.historical_configuration_revision_store import (
        HistoricalConfigurationRevisionStore,
    )

    module, configured_arguments, calls = (
        configured_authority_case
    )

    arguments = dict(configured_arguments)

    configuration_digest = arguments.pop(
        "expected_configuration_sha256"
    )

    configuration = arguments["configuration"]

    now = datetime.now(timezone.utc)

    private_key = Ed25519PrivateKey.generate()

    public_key = private_key.public_key().public_bytes(
        Encoding.Raw,
        PublicFormat.Raw,
    )

    fingerprint = hashlib.sha256(
        public_key
    ).hexdigest()

    authorization = (
        module.HistoricalAuthorityConfigurationAuthorization(
            authorization_id="REGISTERED_EXTERNAL_AUTH",
            configuration_id=configuration.configuration_id,
            configuration_sha256=configuration_digest,
            signer_id="REGISTERED_EXTERNAL_SIGNER",
            signer_key_id="REGISTERED_EXTERNAL_KEY",
            signer_key_fingerprint=fingerprint,
            revision=1,
            issued_at_utc=now - timedelta(hours=2),
            valid_from_utc=now - timedelta(hours=1),
            valid_until_utc=now + timedelta(hours=1),
        )
    )

    anchor = module.HistoricalAuthorityConfigurationTrustAnchor(
        anchor_id="REGISTERED_EXTERNAL_ANCHOR",
        signer_id=authorization.signer_id,
        signer_key_id=authorization.signer_key_id,
        signer_public_key=public_key,
        signer_key_fingerprint=fingerprint,
        configuration_id=configuration.configuration_id,
        purpose="HISTORICAL_AUTHORITY_CONFIGURATION_SIGNING",
        valid_from_utc=now - timedelta(days=1),
        valid_until_utc=now + timedelta(days=1),
    )

    signature = private_key.sign(
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    anchor_digest = hashlib.sha256(
        module.canonical_authority_configuration_trust_anchor(
            anchor
        )
    ).hexdigest()

    store = HistoricalConfigurationRevisionStore.initialize(
        tmp_path / "registered_external.sqlite"
    )

    arguments.update({
        "authorization": authorization,
        "anchor": anchor,
        "expected_anchor_sha256": anchor_digest,
        "signature": signature,
        "revision_store": store,
    })

    return module, arguments, calls, private_key


def run_registered_external_case(case, **changes):

    module, arguments, _, _ = case

    return module.acquire_registered_external_authority_provenance(
        **(arguments | changes)
    )


def external_signed_revision(case, revision, **changes):

    from dataclasses import replace

    module, arguments, _, private_key = case

    authorization = replace(
        arguments["authorization"],
        revision=revision,
        **changes,
    )

    signature = private_key.sign(
        module.canonical_authority_configuration_authorization(
            authorization
        )
    )

    return {
        "authorization": authorization,
        "signature": signature,
    }


def test_b45c26_external_registered_valid(
    registered_external_case,
):

    import hashlib
    import json

    case = registered_external_case

    _, arguments, calls, _ = case

    acquired, provenance, assessment, configured, result = (
        run_registered_external_case(case)
    )

    assert len(calls) == 1

    assert result["protocol"] == (
        "PHX_REGISTERED_HISTORICAL_AUTHORITY_ACQUISITION_V1"
    )

    assert result["status"] == (
        "PRELIMINARY_REGISTERED_ACQUISITION_RECONCILED"
    )

    assert result["revision"] == 1

    assert result["acquisition_id"] == (
        acquired.acquisition_id
    )

    assert result["original_content_sha256"] == (
        acquired.original_content_sha256
    )

    assert result["configured_acquisition_sha256"] == (
        configured["assessment_sha256"]
    )

    assert result["provenance_assessment_sha256"] == (
        assessment["assessment_sha256"]
    )

    assert result["revision_checkpoint"] == (
        arguments["revision_store"].checkpoint()
    )

    assert result["revision_checkpoint"]["event_count"] == 1

    for field in (
        "configuration_signature_verified",
        "declared_anchor_reconciled",
        "local_revision_history_checked",
        "revision_rechecked_after_acquisition",
    ):
        assert result[field] is True

    for field in (
        "trusted_signer_key_verified",
        "independent_anchor_authenticity_verified",
        "independent_signer_identity_verified",
        "independent_signer_key_ownership_verified",
        "independent_checkpoint_custody_verified",
        "configuration_rollback_protection_verified",
        "independent_configuration_authenticity_verified",
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_key_pin_verified",
        "external_provider_authenticated",
        "external_channel_authenticated",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    ):
        assert result[field] is False

    unsigned = dict(result)

    supplied = unsigned.pop("assessment_sha256")

    encoded = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    assert supplied == hashlib.sha256(encoded).hexdigest()


def test_b45c26_external_registered_replay(
    registered_external_case,
):

    case = registered_external_case

    _, arguments, calls, _ = case

    first = run_registered_external_case(case)[-1]

    second = run_registered_external_case(case)[-1]

    assert len(calls) == 2

    assert first["revision_event_sha256"] == (
        second["revision_event_sha256"]
    )

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 1


def test_b45c26_external_registered_new_revision(
    registered_external_case,
):

    case = registered_external_case

    _, arguments, calls, _ = case

    run_registered_external_case(case)

    result = run_registered_external_case(
        case,
        **external_signed_revision(case, 2),
    )[-1]

    assert result["revision"] == 2

    assert len(calls) == 2

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 2


def test_b45c26_external_registered_rollback_before_transport(
    registered_external_case,
):

    case = registered_external_case

    module, arguments, calls, _ = case

    run_registered_external_case(
        case,
        **external_signed_revision(case, 2),
    )

    checkpoint = arguments["revision_store"].checkpoint()

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        run_registered_external_case(case)

    assert len(calls) == 1

    assert arguments["revision_store"].checkpoint() == (
        checkpoint
    )


def test_b45c26_external_registered_conflict_before_transport(
    registered_external_case,
):

    case = registered_external_case

    module, arguments, calls, _ = case

    run_registered_external_case(case)

    checkpoint = arguments["revision_store"].checkpoint()

    altered = external_signed_revision(
        case,
        1,
        authorization_id="CONFLICTING_EXTERNAL_AUTH",
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_CONFLICT",
    ):
        run_registered_external_case(
            case,
            **altered,
        )

    assert len(calls) == 1

    assert arguments["revision_store"].checkpoint() == (
        checkpoint
    )


@pytest.mark.parametrize("signature", [
    None,
    b"",
    b"x" * 63,
    b"x" * 64,
    b"x" * 65,
])
def test_b45c26_external_registered_bad_signature(
    registered_external_case,
    signature,
):

    case = registered_external_case

    module, arguments, calls, _ = case

    with pytest.raises(module.HistoricalAcquisitionError):

        run_registered_external_case(
            case,
            signature=signature,
        )

    assert not calls

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 0


def test_b45c26_external_registered_bad_anchor_pin(
    registered_external_case,
):

    case = registered_external_case

    module, arguments, calls, _ = case

    with pytest.raises(module.HistoricalAcquisitionError):

        run_registered_external_case(
            case,
            expected_anchor_sha256="0" * 64,
        )

    assert not calls

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 0


@pytest.mark.parametrize("field", [
    "binding_id",
    "authority_id",
    "authority_key_id",
])
def test_b45c26_external_registered_invalid_route(
    registered_external_case,
    field,
):

    case = registered_external_case

    module, arguments, calls, _ = case

    with pytest.raises(module.HistoricalAcquisitionError):

        run_registered_external_case(
            case,
            **{field: "UNKNOWN_TEST_ID"},
        )

    assert not calls

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 0


def test_b45c26_external_registered_expired_authorization(
    registered_external_case,
):

    from datetime import timedelta

    case = registered_external_case

    module, arguments, calls, _ = case

    authorization = arguments["authorization"]

    altered = external_signed_revision(
        case,
        1,
        valid_until_utc=(
            authorization.valid_from_utc
            + timedelta(seconds=1)
        ),
    )

    with pytest.raises(module.HistoricalAcquisitionError):

        run_registered_external_case(
            case,
            **altered,
        )

    assert not calls

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 0


def test_b45c26_external_registered_revision_changes_during_acquisition(
    registered_external_case,
    monkeypatch,
):

    from datetime import datetime, timezone

    case = registered_external_case

    module, arguments, calls, _ = case

    acquisition = (
        module.acquire_configured_external_authority_provenance
    )

    def acquire_and_advance(*args, **kwargs):

        result = acquisition(*args, **kwargs)

        newer = external_signed_revision(case, 2)

        module.register_anchored_authority_configuration(
            newer["authorization"],
            configuration=arguments["configuration"],
            anchor=arguments["anchor"],
            expected_anchor_sha256=(
                arguments["expected_anchor_sha256"]
            ),
            signature=newer["signature"],
            assessed_at_utc=datetime.now(timezone.utc),
            revision_store=arguments["revision_store"],
        )

        return result

    monkeypatch.setattr(
        module,
        "acquire_configured_external_authority_provenance",
        acquire_and_advance,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="CONFIGURATION_REVISION_ROLLBACK",
    ):
        run_registered_external_case(case)

    assert len(calls) == 1

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 2


def test_b45c26_external_registered_failed_acquisition_retains_revision(
    registered_external_case,
    monkeypatch,
):

    case = registered_external_case

    module, arguments, calls, _ = case

    def rejected(*args, **kwargs):

        raise module.HistoricalAcquisitionError(
            "SYNTHETIC_ACQUISITION_FAILURE"
        )

    monkeypatch.setattr(
        module,
        "acquire_configured_external_authority_provenance",
        rejected,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="SYNTHETIC_ACQUISITION_FAILURE",
    ):
        run_registered_external_case(case)

    assert not calls

    assert arguments["revision_store"].checkpoint()[
        "event_count"
    ] == 1


@pytest.mark.parametrize("field", [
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
])
@pytest.mark.parametrize("mutation", ["true", "missing"])
def test_b45c26_external_registered_unauthorized_configured_result(
    registered_external_case,
    monkeypatch,
    field,
    mutation,
):

    import hashlib
    import json

    case = registered_external_case

    module, _, _, _ = case

    acquisition = (
        module.acquire_configured_external_authority_provenance
    )

    def altered(*args, **kwargs):

        acquired, provenance, assessment, configured = (
            acquisition(*args, **kwargs)
        )

        configured = dict(configured)

        configured.pop("assessment_sha256")

        if mutation == "true":

            configured[field] = True

        else:

            configured.pop(field)

        encoded = json.dumps(
            configured,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

        configured["assessment_sha256"] = (
            hashlib.sha256(encoded).hexdigest()
        )

        return acquired, provenance, assessment, configured

    monkeypatch.setattr(
        module,
        "acquire_configured_external_authority_provenance",
        altered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="REGISTERED_ACQUISITION_UNAUTHORIZED_STATE",
    ):
        run_registered_external_case(case)


@pytest.mark.parametrize("index", [2, 3])
def test_b45c26_external_registered_invalid_assessment_digest(
    registered_external_case,
    monkeypatch,
    index,
):

    case = registered_external_case

    module, _, _, _ = case

    acquisition = (
        module.acquire_configured_external_authority_provenance
    )

    def altered(*args, **kwargs):

        result = list(acquisition(*args, **kwargs))

        result[index] = dict(result[index])

        result[index]["assessment_sha256"] = "0" * 64

        return tuple(result)

    monkeypatch.setattr(
        module,
        "acquire_configured_external_authority_provenance",
        altered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="REGISTERED_ACQUISITION_ASSESSMENT_DIGEST_MISMATCH",
    ):
        run_registered_external_case(case)


def test_b45c26_external_registered_invalid_chronology(
    registered_external_case,
    monkeypatch,
):

    from dataclasses import replace
    from datetime import datetime, timedelta, timezone

    case = registered_external_case

    module, _, _, _ = case

    acquisition = (
        module.acquire_configured_external_authority_provenance
    )

    def altered(*args, **kwargs):

        acquired, provenance, assessment, configured = (
            acquisition(*args, **kwargs)
        )

        acquired = replace(
            acquired,
            acquired_at_utc=(
                datetime.now(timezone.utc)
                - timedelta(days=1)
            ),
        )

        return acquired, provenance, assessment, configured

    monkeypatch.setattr(
        module,
        "acquire_configured_external_authority_provenance",
        altered,
    )

    with pytest.raises(
        module.HistoricalAcquisitionError,
        match="REGISTERED_ACQUISITION_CHRONOLOGY_INVALID",
    ):
        run_registered_external_case(case)
