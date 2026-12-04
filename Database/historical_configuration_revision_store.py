"""PROJECT PHOENIX AI - Configuration revision persistence.

Local monotonic revision history.
No independent external trust or operational authorization.
"""

import hashlib
import hmac
import json
import re
import sqlite3

from contextlib import closing, contextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4


class HistoricalConfigurationRevisionStoreError(ValueError):
    """Invalid or unavailable configuration revision state."""


_GENESIS = "0" * 64

_PROTOCOL = (
    "PHX_HISTORICAL_CONFIGURATION_REVISION_CHECKPOINT_V1"
)

_ARCHIVE_SCHEMA = """CREATE TABLE configuration_archive (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    archive_id TEXT NOT NULL UNIQUE
)"""

_EVENT_SCHEMA = """CREATE TABLE configuration_revision_events (
    sequence INTEGER PRIMARY KEY,
    configuration_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision > 0),
    configuration_sha256 TEXT NOT NULL,
    authorization_sha256 TEXT NOT NULL,
    previous_sha256 TEXT NOT NULL,
    event_sha256 TEXT NOT NULL UNIQUE,
    UNIQUE(configuration_id, revision)
)"""

_COLUMNS = (
    "sequence",
    "configuration_id",
    "revision",
    "configuration_sha256",
    "authorization_sha256",
    "previous_sha256",
)


def _identity(value):
    if type(value) is not str or re.fullmatch(
        r"[A-Za-z0-9_.:@-]{1,256}", value
    ) is None:
        raise HistoricalConfigurationRevisionStoreError(
            "CONFIGURATION_REVISION_IDENTITY_INVALID"
        )

    return value


def _digest(value):
    if type(value) is not str or re.fullmatch(
        r"[0-9a-f]{64}", value
    ) is None:
        raise HistoricalConfigurationRevisionStoreError(
            "CONFIGURATION_REVISION_DIGEST_INVALID"
        )

    return value


def _revision(value):
    if (
        type(value) is not int
        or not 1 <= value <= 9223372036854775807
    ):
        raise HistoricalConfigurationRevisionStoreError(
            "CONFIGURATION_REVISION_INVALID"
        )

    return value


def _event_hash(event):
    payload = {
        "protocol":
            "PHX_HISTORICAL_CONFIGURATION_REVISION_EVENT_V1",
        **event,
    }

    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    return hashlib.sha256(encoded).hexdigest()


def _checkpoint_fields(archive_id, count, digest):
    return {
        "protocol": _PROTOCOL,
        "archive_id": archive_id,
        "event_count": count,
        "chain_head_sha256": digest,
    }


def _read_checkpoint(value):
    if (
        type(value) is not dict
        or set(value) != {
            "protocol",
            "archive_id",
            "event_count",
            "chain_head_sha256",
        }
        or value["protocol"] != _PROTOCOL
    ):
        raise HistoricalConfigurationRevisionStoreError(
            "CONFIGURATION_CHECKPOINT_INVALID"
        )

    archive_id = value["archive_id"]
    count = value["event_count"]

    if (
        type(archive_id) is not str
        or re.fullmatch(r"[0-9a-f]{32}", archive_id) is None
        or type(count) is not int
        or not 0 <= count <= 9223372036854775807
    ):
        raise HistoricalConfigurationRevisionStoreError(
            "CONFIGURATION_CHECKPOINT_INVALID"
        )

    digest = _digest(value["chain_head_sha256"])

    if count == 0 and digest != _GENESIS:
        raise HistoricalConfigurationRevisionStoreError(
            "CONFIGURATION_CHECKPOINT_INVALID"
        )

    return archive_id, count, digest


class HistoricalConfigurationRevisionStore:
    """Explicitly provisioned local revision history."""

    def __init__(self, path, *, expected_checkpoint):
        self.path = Path(path).resolve()
        self._lock = Lock()
        self._anchor = _read_checkpoint(
            expected_checkpoint
        )

        if not self.path.is_file():
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_REVISION_STORE_MISSING"
            )

        self.checkpoint()

    @classmethod
    def initialize(cls, path):
        """Explicit first provisioning. Never overwrite."""

        path = Path(path).resolve()

        with path.open("xb"):
            pass

        archive_id = uuid4().hex

        with closing(cls._connect(path)) as connection:
            connection.execute("BEGIN IMMEDIATE")

            connection.execute(_ARCHIVE_SCHEMA)
            connection.execute(_EVENT_SCHEMA)

            connection.execute(
                "INSERT INTO configuration_archive "
                "VALUES (1, ?)",
                (archive_id,),
            )

            connection.execute("PRAGMA user_version=1")
            connection.commit()

        return cls(
            path,
            expected_checkpoint=_checkpoint_fields(
                archive_id, 0, _GENESIS
            ),
        )

    @staticmethod
    def _connect(path):
        connection = None

        try:
            connection = sqlite3.connect(
                path.as_uri() + "?mode=rw",
                uri=True,
                timeout=10,
                isolation_level=None,
            )

            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA synchronous=FULL")

            return connection

        except sqlite3.Error as error:
            if connection is not None:
                connection.close()

            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_REVISION_STORE_UNAVAILABLE"
            ) from error

    @contextmanager
    def _transaction(self, *, write=False):
        with self._lock:
            try:
                with closing(
                    self._connect(self.path)
                ) as connection:

                    connection.execute(
                        "BEGIN IMMEDIATE" if write else "BEGIN"
                    )

                    yield connection

            except sqlite3.Error as error:
                raise HistoricalConfigurationRevisionStoreError(
                    "CONFIGURATION_REVISION_TRANSACTION_FAILED"
                ) from error

    @staticmethod
    def _check_schema(connection):
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        schema = {
            row[0]
            for row in connection.execute(
                "SELECT sql FROM sqlite_schema "
                "WHERE name NOT GLOB 'sqlite_*'"
            )
        }

        if version != 1 or schema != {
            _ARCHIVE_SCHEMA,
            _EVENT_SCHEMA,
        }:
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_REVISION_SCHEMA_INVALID"
            )

        check = connection.execute(
            "PRAGMA quick_check"
        ).fetchall()

        if len(check) != 1 or check[0][0] != "ok":
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_REVISION_INTEGRITY_INVALID"
            )

    @staticmethod
    def _verify_chain(connection):
        previous = _GENESIS
        sequence = 0
        revisions = {}

        for row in connection.execute(
            "SELECT * FROM configuration_revision_events "
            "ORDER BY sequence"
        ):
            sequence += 1

            event = {
                name: row[name]
                for name in _COLUMNS
            }

            configuration_id = _identity(
                event["configuration_id"]
            )

            revision = _revision(event["revision"])

            _digest(event["configuration_sha256"])
            _digest(event["authorization_sha256"])
            _digest(event["previous_sha256"])

            digest = _digest(row["event_sha256"])

            if (
                event["sequence"] != sequence
                or event["previous_sha256"] != previous
                or not hmac.compare_digest(
                    _event_hash(event), digest
                )
            ):
                raise HistoricalConfigurationRevisionStoreError(
                    "CONFIGURATION_REVISION_CHAIN_INVALID"
                )

            if revision <= revisions.get(
                configuration_id, 0
            ):
                raise HistoricalConfigurationRevisionStoreError(
                    "CONFIGURATION_STORED_REVISION_INVALID"
                )

            revisions[configuration_id] = revision
            previous = digest

        return sequence, previous

    def _verified_head(self, connection):
        self._check_schema(connection)

        rows = connection.execute(
            "SELECT singleton, archive_id "
            "FROM configuration_archive"
        ).fetchall()

        if len(rows) != 1 or rows[0][0] != 1:
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_ARCHIVE_INVALID"
            )

        archive_id = rows[0][1]

        if (
            type(archive_id) is not str
            or re.fullmatch(
                r"[0-9a-f]{32}", archive_id
            ) is None
        ):
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_ARCHIVE_INVALID"
            )

        count, digest = self._verify_chain(connection)

        expected_id, expected_count, expected_digest = (
            self._anchor
        )

        if archive_id != expected_id:
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_ARCHIVE_MISMATCH"
            )

        if count < expected_count:
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_CHECKPOINT_ROLLBACK"
            )

        actual = _GENESIS

        if expected_count:
            row = connection.execute(
                "SELECT event_sha256 "
                "FROM configuration_revision_events "
                "WHERE sequence = ?",
                (expected_count,),
            ).fetchone()

            if row is None:
                raise HistoricalConfigurationRevisionStoreError(
                    "CONFIGURATION_CHECKPOINT_PREFIX_MISSING"
                )

            actual = row[0]

        if not hmac.compare_digest(
            actual, expected_digest
        ):
            raise HistoricalConfigurationRevisionStoreError(
                "CONFIGURATION_CHECKPOINT_PREFIX_MISMATCH"
            )

        return archive_id, count, digest

    def checkpoint(self):
        with self._transaction() as connection:
            head = self._verified_head(connection)

            connection.commit()
            self._anchor = head

            return _checkpoint_fields(*head)

    def record_verified_authorization(
        self,
        *,
        configuration_id,
        revision,
        configuration_sha256,
        authorization_sha256,
    ):
        """Record an upstream verified authorization.

        This persistence method does not verify signatures.
        The caller must complete cryptographic validation first.
        """

        event = {
            "configuration_id": _identity(configuration_id),
            "revision": _revision(revision),
            "configuration_sha256": _digest(
                configuration_sha256
            ),
            "authorization_sha256": _digest(
                authorization_sha256
            ),
        }

        with self._transaction(write=True) as connection:
            head = self._verified_head(connection)

            archive_id, sequence, previous = head

            latest = connection.execute(
                "SELECT * FROM configuration_revision_events "
                "WHERE configuration_id = ? "
                "ORDER BY revision DESC LIMIT 1",
                (configuration_id,),
            ).fetchone()

            if latest is not None:
                if revision < latest["revision"]:
                    raise HistoricalConfigurationRevisionStoreError(
                        "CONFIGURATION_REVISION_ROLLBACK"
                    )

                if revision == latest["revision"]:
                    if any(
                        latest[key] != value
                        for key, value in event.items()
                    ):
                        raise HistoricalConfigurationRevisionStoreError(
                            "CONFIGURATION_REVISION_CONFLICT"
                        )

                    connection.commit()
                    self._anchor = head

                    return self._receipt(
                        latest,
                        head,
                        replay=True,
                    )

            event["sequence"] = sequence + 1
            event["previous_sha256"] = previous

            digest = _event_hash(event)

            connection.execute(
                """
                INSERT INTO configuration_revision_events (
                    sequence,
                    configuration_id,
                    revision,
                    configuration_sha256,
                    authorization_sha256,
                    previous_sha256,
                    event_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(
                    event[name] for name in _COLUMNS
                ) + (digest,),
            )

            connection.commit()

            self._anchor = (
                archive_id,
                event["sequence"],
                digest,
            )

            return self._receipt(
                {**event, "event_sha256": digest},
                self._anchor,
                replay=False,
            )

    @staticmethod
    def _receipt(event, head, *, replay):
        return {
            "protocol":
                "PHX_HISTORICAL_CONFIGURATION_REVISION_STORE_V1",
            "configuration_id": event["configuration_id"],
            "revision": event["revision"],
            "configuration_sha256":
                event["configuration_sha256"],
            "authorization_sha256":
                event["authorization_sha256"],
            "sequence": event["sequence"],
            "event_sha256": event["event_sha256"],
            "checkpoint": _checkpoint_fields(*head),
            "idempotent_replay": replay,
            "local_revision_history_checked": True,
            "configuration_rollback_protection_verified": False,
            "independent_configuration_authenticity_verified": False,
            "source_authenticated": False,
            "model_eligible": False,
            "execution_authorized": False,
            "promotion_authorized": False,
            "release_authorized": False,
        }
