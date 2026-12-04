"""Local content-addressed archive for historical evidence.

Local content integrity does not establish independent custody,
source authenticity, or external timestamp validity.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import hashlib
import hmac
import os
import re
import stat
import tempfile


class HistoricalContentArchiveError(ValueError):
    """Rejected or unavailable historical content."""


_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_BYTES = 16 * 1024 * 1024


def _digest(value):
    if (
        type(value) is not str
        or not _SHA256.fullmatch(value)
    ):
        raise HistoricalContentArchiveError(
            "CONTENT_ARCHIVE_DIGEST_INVALID"
        )

    return value


def _content(value):
    if type(value) is not bytes:
        raise HistoricalContentArchiveError(
            "CONTENT_ARCHIVE_TYPE_INVALID"
        )

    if not value:
        raise HistoricalContentArchiveError(
            "CONTENT_ARCHIVE_EMPTY"
        )

    if len(value) > _MAX_BYTES:
        raise HistoricalContentArchiveError(
            "CONTENT_ARCHIVE_SIZE_EXCEEDED"
        )

    return value


@dataclass(frozen=True, slots=True)
class HistoricalContentReceipt:
    content_sha256: str
    content_size: int

    @property
    def independent_custody_verified(self):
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


class HistoricalContentArchive:
    """Explicit local archive with digest-based retrieval."""

    def __init__(self, directory):
        path = Path(directory)

        if (
            path.is_symlink()
            or not path.is_dir()
            or self._is_reparse_point(path)
        ):
            raise HistoricalContentArchiveError(
                "CONTENT_ARCHIVE_DIRECTORY_UNAVAILABLE"
            )

        self._directory = path.resolve(strict=True)

    @staticmethod
    def _is_reparse_point(path):
        info = path.lstat()

        return bool(
            getattr(info, "st_file_attributes", 0)
            & getattr(
                stat,
                "FILE_ATTRIBUTE_REPARSE_POINT",
                1024,
            )
        )

    @classmethod
    def initialize(cls, directory):
        path = Path(directory)

        try:
            path.mkdir(
                parents=False,
                exist_ok=False,
            )
        except FileExistsError as error:
            raise HistoricalContentArchiveError(
                "CONTENT_ARCHIVE_ALREADY_EXISTS"
            ) from error

        return cls(path)

    def _path(self, digest):
        digest = _digest(digest)

        if (
            self._directory.is_symlink()
            or not self._directory.is_dir()
            or self._is_reparse_point(self._directory)
        ):
            raise HistoricalContentArchiveError(
                "CONTENT_ARCHIVE_DIRECTORY_UNAVAILABLE"
            )

        return self._directory / (digest + ".bin")

    def retrieve(self, content_sha256):
        digest = _digest(content_sha256)
        path = self._path(digest)

        try:
            info = path.lstat()

            if (
                not stat.S_ISREG(info.st_mode)
                or path.is_symlink()
                or self._is_reparse_point(path)
            ):
                raise HistoricalContentArchiveError(
                    "CONTENT_ARCHIVE_FILE_INVALID"
                )

            if not 1 <= info.st_size <= _MAX_BYTES:
                raise HistoricalContentArchiveError(
                    "CONTENT_ARCHIVE_SIZE_INVALID"
                )

            with path.open("rb") as handle:
                content = handle.read(_MAX_BYTES + 1)

        except FileNotFoundError as error:
            raise HistoricalContentArchiveError(
                "CONTENT_ARCHIVE_OBJECT_MISSING"
            ) from error

        _content(content)

        actual = hashlib.sha256(content).hexdigest()

        if not hmac.compare_digest(actual, digest):
            raise HistoricalContentArchiveError(
                "CONTENT_ARCHIVE_INTEGRITY_FAILURE"
            )

        return content

    def store(
        self,
        original_content,
        *,
        expected_content_sha256=None,
    ):
        content = _content(original_content)

        digest = hashlib.sha256(content).hexdigest()

        if expected_content_sha256 is not None:
            expected = _digest(
                expected_content_sha256
            )

            if not hmac.compare_digest(
                digest, expected
            ):
                raise HistoricalContentArchiveError(
                    "CONTENT_ARCHIVE_EXPECTED_DIGEST_MISMATCH"
                )

        destination = self._path(digest)

        if os.path.lexists(destination):
            existing = self.retrieve(digest)

            if existing != content:
                raise HistoricalContentArchiveError(
                    "CONTENT_ARCHIVE_CONTENT_CONFLICT"
                )

            return HistoricalContentReceipt(
                digest, len(content)
            )

        temporary = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=".incoming-",
                suffix=".tmp",
                dir=self._directory,
                delete=False,
            ) as handle:
                temporary = Path(handle.name)

                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())

            try:
                os.link(temporary, destination)
            except FileExistsError:
                pass

            recovered = self.retrieve(digest)

            if recovered != content:
                raise HistoricalContentArchiveError(
                    "CONTENT_ARCHIVE_CONTENT_CONFLICT"
                )

        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

        return HistoricalContentReceipt(
            digest, len(content)
        )
