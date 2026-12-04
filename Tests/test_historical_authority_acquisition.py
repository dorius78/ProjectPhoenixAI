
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
