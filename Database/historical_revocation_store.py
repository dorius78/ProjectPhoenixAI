"""PROJECT PHOENIX AI - Historical revocation persistence.

Offline persistence for cryptographically checked declarations.
Local persistence does not establish independent external trust.
No operational authorization.
"""

import hashlib
import json
import re
import sqlite3

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4


class HistoricalRevocationStoreError(ValueError):
    """Invalid or unavailable persistent revocation state."""


_SCHEMA = """
CREATE TABLE revocation_events (
    sequence INTEGER PRIMARY KEY,
    authority_id TEXT NOT NULL,
    authority_key_id TEXT NOT NULL,
    authority_key_fingerprint TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    observed_at_utc TEXT NOT NULL,
    issued_at_utc TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK(status IN ('GOOD', 'REVOKED', 'UNKNOWN')),
    previous_sha256 TEXT NOT NULL,
    event_sha256 TEXT NOT NULL UNIQUE,
    UNIQUE(authority_id, authority_key_fingerprint, evidence_id, evidence_sha256)
)
"""

_COLUMNS = (
    "sequence",
    "authority_id",
    "authority_key_id",
    "authority_key_fingerprint",
    "evidence_id",
    "evidence_sha256",
    "observed_at_utc",
    "issued_at_utc",
    "status",
    "previous_sha256",
)

_GENESIS = "0" * 64
_CHECKPOINT_PROTOCOL = "PHX_HISTORICAL_REVOCATION_CHECKPOINT_V1"
_ARCHIVE_SCHEMA = """CREATE TABLE revocation_archive (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    archive_id TEXT NOT NULL UNIQUE
)"""


def _checkpoint_fields(archive_id, count, digest):
    return {
        "protocol": _CHECKPOINT_PROTOCOL,
        "archive_id": archive_id,
        "event_count": count,
        "chain_head_sha256": digest,
    }


def _read_checkpoint(value):
    if type(value) is not dict or set(value) != {
        "protocol", "archive_id", "event_count", "chain_head_sha256"
    } or value["protocol"] != _CHECKPOINT_PROTOCOL:
        raise HistoricalRevocationStoreError("REVOCATION_CHECKPOINT_INVALID")
    archive_id = value["archive_id"]
    count = value["event_count"]
    if (type(archive_id) is not str or not re.fullmatch(r"[0-9a-f]{32}", archive_id)
            or type(count) is not int or count < 0):
        raise HistoricalRevocationStoreError("REVOCATION_CHECKPOINT_INVALID")
    return archive_id, count, _digest(value["chain_head_sha256"])


def _token(value):
    if type(value) is not str or not re.fullmatch(
        r"[A-Za-z0-9_.:@-]{1,256}", value
    ):
        raise HistoricalRevocationStoreError(
            "REVOCATION_IDENTITY_INVALID"
        )
    return value


def _digest(value):
    if type(value) is not str or not re.fullmatch(
        r"[0-9a-f]{64}", value
    ):
        raise HistoricalRevocationStoreError(
            "REVOCATION_DIGEST_INVALID"
        )
    return value


def _time(value):
    if (
        type(value) is not datetime
        or value.tzinfo is not timezone.utc
    ):
        raise HistoricalRevocationStoreError(
            "REVOCATION_TIME_INVALID"
        )
    return value.isoformat(timespec="microseconds")


def _event_hash(event):
    payload = {
        "protocol": "PHX_HISTORICAL_REVOCATION_EVENT_V1",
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



def _validate_transition(event, history):
    """Apply identical conservative rules on append and replay."""

    if not history:
        return

    status = event["status"]

    if status == "REVOKED":
        return

    if any(row["status"] == "REVOKED" for row in history):
        raise HistoricalRevocationStoreError(
            "REVOCATION_PERMANENT_BLOCK"
        )

    if status == "UNKNOWN":
        return

    if any(
        row["evidence_id"] == event["evidence_id"]
        for row in history
    ):
        raise HistoricalRevocationStoreError(
            "REVOCATION_EVIDENCE_CONFLICT"
        )

    latest_observed = max(
        row["observed_at_utc"] for row in history
    )

    latest_issued = max(
        row["issued_at_utc"] for row in history
    )

    if (
        event["observed_at_utc"] < latest_observed
        or event["issued_at_utc"] < latest_issued
    ):
        raise HistoricalRevocationStoreError(
            "REVOCATION_ROLLBACK_DETECTED"
        )

    if event["observed_at_utc"] == latest_observed:
        raise HistoricalRevocationStoreError(
            "REVOCATION_TIMESTAMP_CONFLICT"
        )


class HistoricalRevocationStore:
    """Explicitly provisioned transactional offline store.

    Local persistence is not independent external trust.
    """

    def __init__(self, path, *, expected_checkpoint=None):
        self.path = Path(path).resolve()

        if not self.path.is_file():
            raise HistoricalRevocationStoreError(
                "REVOCATION_STORE_MISSING"
            )

        self._lock = Lock()
        self._anchor = None
        self.checkpoint(expected_checkpoint)

    @classmethod
    def initialize(cls, path):
        """Explicit first provisioning without overwrite."""

        path = Path(path).resolve()

        with path.open("xb"):
            pass

        connection = cls._connect(path)

        try:
            connection.execute("PRAGMA synchronous=FULL")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(_SCHEMA)
            anchor = cls._assign_archive_id(connection, 0, _GENESIS)
            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            connection.close()

        return cls(path, expected_checkpoint=anchor)

    @staticmethod
    def _connect(path):
        try:
            connection = sqlite3.connect(
                path.as_uri() + "?mode=rw",
                uri=True,
                timeout=10,
                isolation_level=None,
            )

        except sqlite3.Error as error:
            raise HistoricalRevocationStoreError(
                "REVOCATION_STORE_UNAVAILABLE"
            ) from error

        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA synchronous=FULL")

            return connection

        except Exception:
            connection.close()
            raise

    @staticmethod
    def _assign_archive_id(connection, count, digest):
        archive_id = uuid4().hex
        connection.execute(_ARCHIVE_SCHEMA)
        connection.execute("INSERT INTO revocation_archive VALUES (1, ?)", (archive_id,))
        connection.execute("PRAGMA user_version=2")
        return _checkpoint_fields(archive_id, count, digest)

    @staticmethod
    def _check_schema(connection, version):
        actual = connection.execute("PRAGMA user_version").fetchone()[0]
        if actual == 1 and version == 2:
            raise HistoricalRevocationStoreError("REVOCATION_STORE_MIGRATION_REQUIRED")
        expected = {_SCHEMA.strip()}
        if version == 2:
            expected.add(_ARCHIVE_SCHEMA)
        schema = {row[0] for row in connection.execute(
            "SELECT sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
        )}
        if actual != version or schema != expected:
            raise HistoricalRevocationStoreError("REVOCATION_STORE_SCHEMA_INVALID")

    @classmethod
    def migrate_v1(cls, path, *, approved_event_count, approved_chain_head_sha256):
        """Caller supplies an explicitly approved exact V1 head; no implicit adoption."""
        if type(approved_event_count) is not int or approved_event_count < 0:
            raise HistoricalRevocationStoreError("REVOCATION_BASELINE_INVALID")
        approved_digest = _digest(approved_chain_head_sha256)
        path = Path(path).resolve()
        connection = cls._connect(path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            cls._check_schema(connection, 1)
            cls._quick_check(connection)
            count, digest = cls._verify_chain(connection)
            if (count, digest) != (approved_event_count, approved_digest):
                raise HistoricalRevocationStoreError("REVOCATION_BASELINE_MISMATCH")
            anchor = cls._assign_archive_id(connection, count, digest)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return cls(path, expected_checkpoint=anchor)

    @staticmethod
    def _verify_chain(connection):
        previous = _GENESIS
        sequence = 0
        histories = {}
        evidence_ids = set()

        rows = connection.execute(
            "SELECT * FROM revocation_events ORDER BY sequence"
        )

        for row in rows:
            sequence += 1

            event = {
                name: row[name] for name in _COLUMNS
            }

            if (
                event["sequence"] != sequence
                or event["previous_sha256"] != previous
                or _event_hash(event) != row["event_sha256"]
            ):
                raise HistoricalRevocationStoreError(
                    "REVOCATION_STORE_CHAIN_INVALID"
                )

            for name in (
                "authority_id",
                "authority_key_id",
                "evidence_id",
            ):
                _token(event[name])

            _digest(event["authority_key_fingerprint"])
            _digest(event["evidence_sha256"])

            for name in (
                "observed_at_utc",
                "issued_at_utc",
            ):
                value = datetime.fromisoformat(event[name])

                if _time(value) != event[name]:
                    raise HistoricalRevocationStoreError(
                        "REVOCATION_STORED_TIME_INVALID"
                    )

            if event["observed_at_utc"] > event["issued_at_utc"]:
                raise HistoricalRevocationStoreError(
                    "REVOCATION_STORED_CHRONOLOGY_INVALID"
                )

            if event["status"] not in (
                "GOOD", "REVOKED", "UNKNOWN"
            ):
                raise HistoricalRevocationStoreError(
                    "REVOCATION_STORED_STATUS_INVALID"
                )

            key = (
                event["authority_id"],
                event["authority_key_fingerprint"],
            )

            identity = (
                *key,
                event["evidence_id"],
                event["evidence_sha256"],
            )

            if identity in evidence_ids:
                raise HistoricalRevocationStoreError(
                    "REVOCATION_STORED_DUPLICATE"
                )

            evidence_ids.add(identity)

            history = histories.setdefault(key, [])

            _validate_transition(event, history)

            history.append(event)

            previous = row["event_sha256"]

        return sequence, previous

    @staticmethod
    def _quick_check(connection):
        result = connection.execute("PRAGMA quick_check").fetchall()
        if len(result) != 1 or result[0][0] != "ok":
            raise HistoricalRevocationStoreError("REVOCATION_STORE_INTEGRITY_INVALID")

    def _verified_head(self, connection, expected=None):
        """Called inside the same transaction that consumes the verified prefix."""
        self._check_schema(connection, 2)
        rows = connection.execute("SELECT singleton, archive_id FROM revocation_archive").fetchall()
        if len(rows) != 1 or rows[0][0] != 1:
            raise HistoricalRevocationStoreError("REVOCATION_ARCHIVE_ID_INVALID")
        archive_id = rows[0][1]
        if type(archive_id) is not str or not re.fullmatch(r"[0-9a-f]{32}", archive_id):
            raise HistoricalRevocationStoreError("REVOCATION_ARCHIVE_ID_INVALID")
        count, digest = self._verify_chain(connection)
        for anchor in (self._anchor, expected):
            if anchor is None:
                continue
            identity, sequence, prefix_digest = anchor
            if archive_id != identity:
                raise HistoricalRevocationStoreError("REVOCATION_ARCHIVE_ID_MISMATCH")
            if count < sequence:
                raise HistoricalRevocationStoreError("REVOCATION_CHECKPOINT_ROLLBACK")
            actual = _GENESIS
            if sequence:
                actual = connection.execute(
                    "SELECT event_sha256 FROM revocation_events WHERE sequence=?", (sequence,)
                ).fetchone()[0]
            if actual != prefix_digest:
                raise HistoricalRevocationStoreError("REVOCATION_CHECKPOINT_PREFIX_MISMATCH")
        return archive_id, count, digest

    @contextmanager
    def _transaction(self, *, write=False):
        # Serialize this handle's in-memory checkpoint with its SQLite commit.
        # Closing rolls back an unfinished transaction on any exception.
        with self._lock, closing(self._connect(self.path)) as connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection

    def checkpoint(self, expected=None):
        """Verify a retained prefix and return the current local head for retention."""
        anchor = None if expected is None else _read_checkpoint(expected)
        with self._transaction() as connection:
            self._quick_check(connection)
            head = self._verified_head(connection, anchor)
            connection.commit()
            self._anchor = head
            return _checkpoint_fields(*head)

    def verify_integrity(self):
        checkpoint = self.checkpoint()
        return {
            "event_count": checkpoint["event_count"],
            "chain_head_sha256": checkpoint["chain_head_sha256"],
            "source_authenticated": False,
            "release_authorized": False,
        }

    def record_verified_declaration(
        self,
        *,
        authority_id,
        authority_key_id,
        authority_key_fingerprint,
        evidence_id,
        evidence_sha256,
        observed_at_utc,
        issued_at_utc,
        status,
    ):
        """Record a declaration after upstream signature verification."""

        event = {
            "authority_id": _token(authority_id),
            "authority_key_id": _token(authority_key_id),
            "authority_key_fingerprint": _digest(
                authority_key_fingerprint
            ),
            "evidence_id": _token(evidence_id),
            "evidence_sha256": _digest(evidence_sha256),
            "observed_at_utc": _time(observed_at_utc),
            "issued_at_utc": _time(issued_at_utc),
            "status": status,
        }

        if type(status) is not str or status not in (
            "GOOD", "REVOKED", "UNKNOWN"
        ):
            raise HistoricalRevocationStoreError(
                "REVOCATION_STATUS_INVALID"
            )

        if event["observed_at_utc"] > event["issued_at_utc"]:
            raise HistoricalRevocationStoreError(
                "REVOCATION_CHRONOLOGY_INVALID"
            )

        with self._transaction(write=True) as connection:
            head = self._verified_head(connection)
            archive_id, sequence, previous = head

            history = connection.execute(
                """
                SELECT * FROM revocation_events
                WHERE authority_id = ?
                  AND authority_key_fingerprint = ?
                ORDER BY sequence
                """,
                (authority_id, authority_key_fingerprint),
            ).fetchall()

            latest = history[-1] if history else None

            if status != "REVOKED" and any(
                row["status"] == "REVOKED"
                for row in history
            ):
                raise HistoricalRevocationStoreError(
                    "REVOCATION_PERMANENT_BLOCK"
                )

            existing = next(
                (
                    row for row in history
                    if row["evidence_id"] == evidence_id
                    and row["evidence_sha256"] == evidence_sha256
                ),
                None,
            )

            if existing is not None:
                if any(
                    existing[k] != v
                    for k, v in event.items()
                ):
                    raise HistoricalRevocationStoreError(
                        "REVOCATION_EVIDENCE_CONFLICT"
                    )

                if existing["sequence"] != latest["sequence"]:
                    raise HistoricalRevocationStoreError(
                        "REVOCATION_ROLLBACK_DETECTED"
                    )

                connection.commit()
                self._anchor = head
                return self._receipt(existing, replay=True)

            _validate_transition(event, history)

            event["sequence"] = sequence + 1
            event["previous_sha256"] = previous

            digest = _event_hash(event)

            connection.execute(
                """
                INSERT INTO revocation_events (
                    sequence,
                    authority_id,
                    authority_key_id,
                    authority_key_fingerprint,
                    evidence_id,
                    evidence_sha256,
                    observed_at_utc,
                    issued_at_utc,
                    status,
                    previous_sha256,
                    event_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(
                    event[name] for name in _COLUMNS
                ) + (digest,),
            )

            connection.commit()
            self._anchor = (archive_id, event["sequence"], digest)
            return self._receipt(
                {**event, "event_sha256": digest},
                replay=False,
            )

    @staticmethod
    def _receipt(event, *, replay):
        return {
            "protocol": "PHX_HISTORICAL_REVOCATION_STORE_V1",
            "sequence": event["sequence"],
            "event_sha256": event["event_sha256"],
            "evidence_sha256": event["evidence_sha256"],
            "declared_status": event["status"],
            "idempotent_replay": replay,
            "declared_good": event["status"] == "GOOD",
            "independent_revocation_status_verified": False,
            "source_authenticated": False,
            "model_eligible": False,
            "execution_authorized": False,
            "promotion_authorized": False,
            "release_authorized": False,
        }
