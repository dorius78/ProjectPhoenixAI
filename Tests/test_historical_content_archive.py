"""Offline tests for persistent historical content storage."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
import hashlib
import os

import pytest

from Database.historical_content_archive import (
    HistoricalContentArchive,
    HistoricalContentArchiveError,
    HistoricalContentReceipt,
)


CONTENT = bytes(range(256))

DIGEST = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture
def archive(tmp_path):
    return HistoricalContentArchive.initialize(
        tmp_path / "archive"
    )


def test_missing_archive_not_recreated(tmp_path):
    path = tmp_path / "missing"

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_DIRECTORY_UNAVAILABLE",
    ):
        HistoricalContentArchive(path)

    assert not path.exists()


def test_explicit_initialization(tmp_path):
    path = tmp_path / "archive"

    result = HistoricalContentArchive.initialize(path)

    assert type(result) is HistoricalContentArchive
    assert path.is_dir()
    assert not list(path.iterdir())


def test_existing_archive_not_reinitialized(tmp_path):
    path = tmp_path / "archive"

    first = HistoricalContentArchive.initialize(path)
    first.store(CONTENT)

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_ALREADY_EXISTS",
    ):
        HistoricalContentArchive.initialize(path)

    assert first.retrieve(DIGEST) == CONTENT


def test_store_and_retrieve_original_bytes(archive):
    receipt = archive.store(
        CONTENT,
        expected_content_sha256=DIGEST,
    )

    assert type(receipt) is HistoricalContentReceipt
    assert receipt.content_sha256 == DIGEST
    assert receipt.content_size == len(CONTENT)
    assert archive.retrieve(DIGEST) == CONTENT


def test_store_without_expected_digest(archive):
    receipt = archive.store(CONTENT)

    assert receipt.content_sha256 == DIGEST
    assert archive.retrieve(DIGEST) == CONTENT


def test_persistent_reopen(tmp_path):
    path = tmp_path / "archive"

    first = HistoricalContentArchive.initialize(path)
    receipt = first.store(CONTENT)

    second = HistoricalContentArchive(path)

    assert second.retrieve(
        receipt.content_sha256
    ) == CONTENT


def test_duplicate_content_not_overwritten(
    archive, tmp_path
):
    first = archive.store(CONTENT)

    path = tmp_path / "archive" / (DIGEST + ".bin")

    before = path.stat()

    second = archive.store(CONTENT)

    after = path.stat()

    assert first == second
    assert before.st_mtime_ns == after.st_mtime_ns
    assert before.st_ino == after.st_ino
    assert len(list(path.parent.iterdir())) == 1


def test_distinct_content_stored_separately(archive):
    first = archive.store(CONTENT)
    second = archive.store(b"other document")

    assert first.content_sha256 != second.content_sha256

    assert archive.retrieve(
        first.content_sha256
    ) == CONTENT

    assert archive.retrieve(
        second.content_sha256
    ) == b"other document"


def test_expected_digest_mismatch(archive, tmp_path):
    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_EXPECTED_DIGEST_MISMATCH",
    ):
        archive.store(
            CONTENT,
            expected_content_sha256="0" * 64,
        )

    assert not list(
        (tmp_path / "archive").iterdir()
    )


@pytest.mark.parametrize(
    "value",
    [None, "text", bytearray(CONTENT), memoryview(CONTENT)],
)
def test_invalid_content_type(archive, value):
    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_TYPE_INVALID",
    ):
        archive.store(value)


def test_empty_content_rejected(archive):
    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_EMPTY",
    ):
        archive.store(b"")


def test_exact_size_limit(archive):
    content = b"x" * (16 * 1024 * 1024)

    receipt = archive.store(content)

    assert receipt.content_size == len(content)

    assert archive.retrieve(
        receipt.content_sha256
    ) == content


def test_excess_content_rejected(archive):
    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_SIZE_EXCEEDED",
    ):
        archive.store(
            b"x" * (16 * 1024 * 1024 + 1)
        )


@pytest.mark.parametrize(
    "value",
    ["", "../outside", "A" * 64, "g" * 64, True, None],
)
def test_invalid_retrieval_digest(archive, value):
    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_DIGEST_INVALID",
    ):
        archive.retrieve(value)


def test_missing_object_rejected(archive):
    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_OBJECT_MISSING",
    ):
        archive.retrieve(DIGEST)


def test_tampered_object_rejected(archive, tmp_path):
    archive.store(CONTENT)

    path = tmp_path / "archive" / (DIGEST + ".bin")

    path.write_bytes(b"tampered")

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_INTEGRITY_FAILURE",
    ):
        archive.retrieve(DIGEST)


def test_tampered_object_not_overwritten(
    archive, tmp_path
):
    archive.store(CONTENT)

    path = tmp_path / "archive" / (DIGEST + ".bin")

    path.write_bytes(b"tampered")

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_INTEGRITY_FAILURE",
    ):
        archive.store(CONTENT)

    assert path.read_bytes() == b"tampered"


def test_deleted_object_rejected(archive, tmp_path):
    archive.store(CONTENT)

    path = tmp_path / "archive" / (DIGEST + ".bin")
    path.unlink()

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_OBJECT_MISSING",
    ):
        archive.retrieve(DIGEST)


def test_directory_as_object_rejected(
    archive, tmp_path
):
    path = tmp_path / "archive" / (DIGEST + ".bin")
    path.mkdir()

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_FILE_INVALID",
    ):
        archive.retrieve(DIGEST)


def test_empty_stored_object_rejected(
    archive, tmp_path
):
    path = tmp_path / "archive" / (DIGEST + ".bin")
    path.write_bytes(b"")

    with pytest.raises(
        HistoricalContentArchiveError,
        match="CONTENT_ARCHIVE_SIZE_INVALID",
    ):
        archive.retrieve(DIGEST)


def test_concurrent_identical_publication(
    archive, tmp_path
):
    with ThreadPoolExecutor(max_workers=4) as executor:
        receipts = list(
            executor.map(
                archive.store,
                [CONTENT] * 8,
            )
        )

    assert all(
        receipt == receipts[0]
        for receipt in receipts
    )

    assert archive.retrieve(DIGEST) == CONTENT

    files = list(
        (tmp_path / "archive").iterdir()
    )

    assert len(files) == 1
    assert files[0].name == DIGEST + ".bin"


def test_publication_failure_no_unsafe_fallback(
    archive, tmp_path, monkeypatch
):
    def fail_link(*args, **kwargs):
        raise OSError("synthetic link failure")

    monkeypatch.setattr(os, "link", fail_link)

    with pytest.raises(
        OSError,
        match="synthetic link failure",
    ):
        archive.store(CONTENT)

    assert not list(
        (tmp_path / "archive").iterdir()
    )


def test_receipt_is_immutable(archive):
    receipt = archive.store(CONTENT)

    with pytest.raises(FrozenInstanceError):
        receipt.content_size = 0


def test_receipt_never_authorizes_trading(archive):
    receipt = archive.store(CONTENT)

    assert receipt.independent_custody_verified is False
    assert receipt.source_authenticated is False
    assert receipt.model_eligible is False
    assert receipt.execution_authorized is False
    assert receipt.promotion_authorized is False
    assert receipt.release_authorized is False
