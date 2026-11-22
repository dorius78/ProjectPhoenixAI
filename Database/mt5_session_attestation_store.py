"""A temporary SQLite history for one synthetic MT5 session.

Hashes and the stored head check internal consistency, including accidental
tail loss. They do not prove external completeness or protect against an
administrator who can rewrite the entire archive.
"""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import gettempdir
from uuid import uuid4

from Core.mt5_account_scope_binding import MT5AccountScopeBinding, SyntheticBrokerSession
from Core.mt5_position_identity import _validate_scope
from Core.mt5_session_attestation import (
    AttestationStatus, SyntheticAttestation, _utc, evaluate_attestations,
)


_SCHEMA = {
    "history_head": """CREATE TABLE history_head (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        binding TEXT NOT NULL, event_count INTEGER NOT NULL CHECK (event_count >= 0),
        digest TEXT NOT NULL, archive_id TEXT NOT NULL
    )""",
    "session_events": """CREATE TABLE session_events (
        sequence INTEGER PRIMARY KEY CHECK (sequence > 0),
        event_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, digest TEXT NOT NULL
    )""",
    "events_no_update": """CREATE TRIGGER events_no_update BEFORE UPDATE ON session_events
        BEGIN SELECT RAISE(ABORT, 'append-only history'); END""",
    "events_no_delete": """CREATE TRIGGER events_no_delete BEFORE DELETE ON session_events
        BEGIN SELECT RAISE(ABORT, 'append-only history'); END""",
    "events_no_replace": """CREATE TRIGGER events_no_replace BEFORE INSERT ON session_events
        WHEN EXISTS (SELECT 1 FROM session_events
                     WHERE sequence = NEW.sequence OR event_id = NEW.event_id)
        BEGIN SELECT RAISE(ABORT, 'duplicate history event'); END""",
}


class AttestationHistoryError(ValueError):
    """The archive or a proposed event violates the synthetic history contract."""

class ArchiveReplacementError(AttestationHistoryError):
    """The verified file disagrees with the independently retained checkpoint."""


class ArchiveContinuity(str, Enum):
    SAME_ARCHIVE_VERIFIED = "SAME_ARCHIVE_VERIFIED"
    REPLACEMENT_DETECTED = "REPLACEMENT_DETECTED"
    CONTINUITY_UNVERIFIABLE = "CONTINUITY_UNVERIFIABLE"


@dataclass(frozen=True, slots=True)
class ArchiveCheckpoint:
    archive_id: str
    event_count: int
    digest: str

    def __post_init__(self):
        if _validate_scope(self.archive_id) is None:
            raise ValueError("archive_id required")
        if type(self.event_count) is not int or self.event_count < 0:
            raise ValueError("invalid event count")
        if (not isinstance(self.digest, str) or len(self.digest) != 64
                or any(char not in "0123456789abcdef" for char in self.digest)):
            raise ValueError("invalid checkpoint digest")


_READ_ERRORS = (sqlite3.Error, OSError, ValueError, TypeError, KeyError, OverflowError)



class EventRegistrationStatus(str, Enum):
    VERIFIED_REGISTERED = "VERIFIED_REGISTERED"
    NOT_REGISTERED = "NOT_REGISTERED"
    PAYLOAD_CONFLICT = "PAYLOAD_CONFLICT"
    HISTORY_UNVERIFIABLE = "HISTORY_UNVERIFIABLE"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(*values):
    return sha256(_canonical(values).encode("ascii")).hexdigest()


def _validate_successor(record, successor):
    if successor is not None and (
        record.disposition != "REPLACED"
        or _validate_scope(successor) != successor
        or successor == record.session.session_id
    ):
        raise AttestationHistoryError("invalid successor session")


def _decode(payload):
    fields = json.loads(payload)
    record = SyntheticAttestation(
        attestation_id=fields["attestation_id"],
        session=SyntheticBrokerSession(
            account_scope_id=fields["account_scope_id"], server_id=fields["server_id"],
            session_id=fields["session_id"], position_mode=fields["position_mode"],
        ),
        origin=fields["origin"], disposition=fields["disposition"],
        acquired_at=datetime.fromisoformat(fields["acquired_at"]),
        valid_from=datetime.fromisoformat(fields["valid_from"]),
        valid_until=datetime.fromisoformat(fields["valid_until"]),
    )
    successor = fields["successor_session_id"]
    _validate_successor(record, successor)
    if payload != _canonical({**record.to_dict(), "successor_session_id": successor}):
        raise AttestationHistoryError("noncanonical event payload")
    return record


class MT5SessionAttestationStore:
    """Persist a complete local history for an explicitly supplied binding."""

    def __init__(self, path, binding: MT5AccountScopeBinding, *, create=False):
        if type(binding) is not MT5AccountScopeBinding:
            raise TypeError("an explicit MT5AccountScopeBinding is required")
        self._binding = binding
        self._binding_data = _canonical(binding.to_dict())
        self._path = Path(path).resolve()
        project = Path(__file__).resolve().parents[1]
        if (
            not self._path.name.endswith(".synthetic-attestations.sqlite")
            or not self._path.is_relative_to(Path(gettempdir()).resolve())
            or self._path.is_relative_to(project)
        ):
            raise AttestationHistoryError("use a dedicated synthetic archive under the OS temp root")
        if create:
            # Exclusive reservation prevents initializing any pre-existing file.
            with self._path.open("xb"):
                pass
            with self._transaction(write=True) as db:
                for statement in _SCHEMA.values():
                    db.execute(statement)
                archive_id = str(uuid4())
                db.execute("INSERT INTO history_head VALUES (1, ?, 0, ?, ?)",
                           (self._binding_data, _digest(self._binding_data, archive_id), archive_id))

    @contextmanager
    def _transaction(self, *, write=False):
        mode = "rw" if write else "ro"
        with closing(sqlite3.connect(f"{self._path.as_uri()}?mode={mode}", uri=True)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db

    def _read(self, db, *, expected: ArchiveCheckpoint | None = None):
        schema = dict(db.execute(
            "SELECT name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'"
        ))
        if schema != _SCHEMA:
            raise AttestationHistoryError("invalid archive schema")
        heads = db.execute("SELECT * FROM history_head").fetchall()
        if len(heads) != 1 or heads[0][:2] != (1, self._binding_data):
            raise AttestationHistoryError("archive binding missing or mismatched")
        _, _, count, head_digest, archive_id = heads[0]
        current = ArchiveCheckpoint(archive_id, count, head_digest)
        if expected is not None and type(expected) is not ArchiveCheckpoint:
            raise AttestationHistoryError("invalid expected checkpoint")
        previous = _digest(self._binding_data, archive_id)
        prefix_digest = previous if expected is not None and expected.event_count == 0 else None
        records = []
        seen = set()
        rows = db.execute("SELECT * FROM session_events ORDER BY sequence")
        for index, (sequence, event_id, payload, digest) in enumerate(rows, 1):
            if sequence != index or event_id in seen:
                raise AttestationHistoryError("invalid sequence or duplicate event")
            if digest != _digest(previous, sequence, event_id, payload):
                raise AttestationHistoryError("invalid event digest")
            record = _decode(payload)
            if event_id != record.attestation_id or self._binding.check(record.session).issues:
                raise AttestationHistoryError("event identity mismatch")
            records.append(record)
            seen.add(event_id)
            previous = digest
            if expected is not None and sequence == expected.event_count:
                prefix_digest = digest
        if len(records) != count or previous != head_digest:
            raise AttestationHistoryError("incomplete or corrupt history")
        if expected is not None and (
            current.archive_id != expected.archive_id or prefix_digest != expected.digest
        ):
            raise ArchiveReplacementError("archive identity or historical prefix changed")
        return tuple(records), previous

    @staticmethod
    def _head(db):
        return ArchiveCheckpoint(*db.execute(
            "SELECT archive_id, event_count, digest FROM history_head"
        ).fetchone())

    def checkpoint(self, *, expected: ArchiveCheckpoint | None = None) -> ArchiveCheckpoint:
        """Capture a verified local head for retention outside this file."""
        with self._transaction() as db:
            self._read(db, expected=expected)
            return self._head(db)

    def verify_continuity(self, expected: ArchiveCheckpoint | None) -> ArchiveContinuity:
        if expected is None:
            return ArchiveContinuity.CONTINUITY_UNVERIFIABLE
        try:
            self.checkpoint(expected=expected)
        except ArchiveReplacementError:
            return ArchiveContinuity.REPLACEMENT_DETECTED
        except _READ_ERRORS:
            return ArchiveContinuity.CONTINUITY_UNVERIFIABLE
        return ArchiveContinuity.SAME_ARCHIVE_VERIFIED

    def _event_payload(self, record, successor_session_id):
        if type(record) is not SyntheticAttestation or self._binding.check(record.session).issues:
            raise AttestationHistoryError("event identity mismatch")
        _validate_successor(record, successor_session_id)
        return _canonical({**record.to_dict(), "successor_session_id": successor_session_id})

    def append(self, record: SyntheticAttestation, *, successor_session_id=None,
               expected: ArchiveCheckpoint | None = None) -> ArchiveCheckpoint:
        """Append using the caller's stable attestation UUID as the event ID."""
        payload = self._event_payload(record, successor_session_id)
        with self._transaction(write=True) as db:
            records, previous = self._read(db, expected=expected)
            if any(item.attestation_id == record.attestation_id for item in records):
                raise AttestationHistoryError("duplicate event id")
            sequence = len(records) + 1
            digest = _digest(previous, sequence, record.attestation_id, payload)
            db.execute("INSERT INTO session_events VALUES (?, ?, ?, ?)",
                       (sequence, record.attestation_id, payload, digest))
            db.execute("UPDATE history_head SET event_count = ?, digest = ? WHERE singleton = 1",
                       (sequence, digest))
            return self._head(db)

    def reconcile_event(self, record: SyntheticAttestation, *,
                        successor_session_id=None) -> EventRegistrationStatus:
        """Resolve an unknown append outcome using the original ID and payload.

        A lost response leaves the outcome unknown until this check. Absence
        applies only to the verified snapshot and is no reservation against a
        concurrent writer. This method never appends or retries.
        """
        status, _ = self.reconcile_observation(record, successor_session_id=successor_session_id)
        return status

    def reconcile_observation(self, record: SyntheticAttestation, *, successor_session_id=None,
                              expected: ArchiveCheckpoint | None = None
                              ) -> tuple[EventRegistrationStatus, ArchiveCheckpoint | None]:
        """Return the registration result and checkpoint from the same read snapshot."""
        payload = self._event_payload(record, successor_session_id)
        try:
            with self._transaction() as db:
                self._read(db, expected=expected)
                row = db.execute(
                    "SELECT payload FROM session_events WHERE event_id = ?",
                    (record.attestation_id,),
                ).fetchone()
                head = self._head(db)
        except _READ_ERRORS:
            return EventRegistrationStatus.HISTORY_UNVERIFIABLE, None
        if row is None:
            return EventRegistrationStatus.NOT_REGISTERED, head
        if row[0] != payload:
            return EventRegistrationStatus.PAYLOAD_CONFLICT, head
        return EventRegistrationStatus.VERIFIED_REGISTERED, head

    def replay(self, *, evaluated_at: datetime,
               expected: ArchiveCheckpoint | None = None) -> AttestationStatus:
        """Read one SQLite snapshot and apply the unchanged Step 11 rules."""
        try:
            instant = _utc(evaluated_at)
            with self._transaction() as db:
                records, _ = self._read(db, expected=expected)
            return evaluate_attestations(self._binding, records, evaluated_at=instant)
        except _READ_ERRORS:
            return AttestationStatus.INCONSISTENT
