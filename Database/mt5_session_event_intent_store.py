"""Durable intents for the offline synthetic attestation archive.

The intent commit and the event commit are separate. Recovery observes the
event archive without submitting anything. Local hashes detect corruption.
"""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from tempfile import gettempdir

from Core.mt5_session_attestation import SyntheticAttestation
from Database.mt5_session_attestation_store import (
    ArchiveCheckpoint,
    ArchiveContinuity,
    EventRegistrationStatus,
    MT5SessionAttestationStore,
    _canonical,
    _decode,
    _digest,
    _READ_ERRORS,
)


_PENDING = "PREPARED"
_UNKNOWN = "SUBMISSION_UNKNOWN"
_STATES = {_PENDING, _UNKNOWN, *(status.value for status in EventRegistrationStatus)}
_SCHEMA = {
    "intent_archive": """CREATE TABLE intent_archive (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        target TEXT NOT NULL, digest TEXT NOT NULL,
        archive_id TEXT NOT NULL, event_count INTEGER NOT NULL, head_digest TEXT NOT NULL
    )""",
    "event_intents": """CREATE TABLE event_intents (
        event_id TEXT PRIMARY KEY NOT NULL, payload TEXT NOT NULL,
        state TEXT NOT NULL, digest TEXT NOT NULL
    )""",
    "intents_no_payload_update": """CREATE TRIGGER intents_no_payload_update
        BEFORE UPDATE OF event_id, payload ON event_intents
        BEGIN SELECT RAISE(ABORT, 'immutable intent'); END""",
    "intents_no_delete": """CREATE TRIGGER intents_no_delete BEFORE DELETE ON event_intents
        BEGIN SELECT RAISE(ABORT, 'immutable intent'); END""",
    "intents_no_replace": """CREATE TRIGGER intents_no_replace BEFORE INSERT ON event_intents
        WHEN EXISTS (SELECT 1 FROM event_intents WHERE event_id = NEW.event_id)
        BEGIN SELECT RAISE(ABORT, 'duplicate intent'); END""",
}


class EventIntentError(ValueError):
    """An intent is absent, conflicts with an existing intent or cannot be verified."""


@dataclass(frozen=True, slots=True)
class EventIntent:
    record: SyntheticAttestation
    successor_session_id: str | None
    canonical_payload: str
    state: str

    @property
    def event_id(self) -> str:
        return self.record.attestation_id


class MT5SessionEventIntentStore:
    """A temporary intent database pinned to a synthetic archive path and binding."""

    def __init__(self, path, archive: MT5SessionAttestationStore, *, create=False):
        if type(archive) is not MT5SessionAttestationStore:
            raise TypeError("an explicit synthetic attestation store is required")
        self._archive = archive
        self._path = Path(path).resolve()
        if (
            not self._path.name.endswith(".synthetic-intents.sqlite")
            or not self._path.is_relative_to(Path(gettempdir()).resolve())
            or self._path.is_relative_to(Path(__file__).resolve().parents[1])
        ):
            raise EventIntentError("use a dedicated synthetic intent archive under the OS temp root")
        self._target = _digest(archive._path.as_uri(), archive._binding_data)
        if create:
            head = archive.checkpoint()
            with self._path.open("xb"):
                pass
            with self._transaction(write=True, initialize=True) as db:
                for statement in _SCHEMA.values():
                    db.execute(statement)
                db.execute("INSERT INTO intent_archive VALUES (1, ?, ?, ?, ?, ?)",
                           (self._target, self._checkpoint_digest(head),
                            head.archive_id, head.event_count, head.digest))

    @contextmanager
    def _transaction(self, *, write=False, initialize=False):
        mode = "rw" if write else "ro"
        with closing(sqlite3.connect(f"{self._path.as_uri()}?mode={mode}", uri=True)) as db, db:
            if write:
                db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if not initialize:
                schema = dict(db.execute(
                    "SELECT name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'"
                ))
                if schema != _SCHEMA:
                    raise EventIntentError("invalid intent archive schema")
                self._expected_head(db)
            yield db

    def _checkpoint_digest(self, head):
        return _digest(self._target, head.archive_id, head.event_count, head.digest)

    def _expected_head(self, db):
        metadata = db.execute("SELECT * FROM intent_archive").fetchall()
        if len(metadata) != 1 or metadata[0][:2] != (1, self._target):
            raise EventIntentError("intent archive target missing or mismatched")
        _, _, digest, archive_id, count, head_digest = metadata[0]
        try:
            head = ArchiveCheckpoint(archive_id, count, head_digest)
        except ValueError as error:
            raise EventIntentError("invalid retained archive checkpoint") from error
        if digest != self._checkpoint_digest(head):
            raise EventIntentError("invalid retained archive checkpoint digest")
        return head

    def _retain_head(self, db, head):
        db.execute(
            "UPDATE intent_archive SET digest=?, archive_id=?, event_count=?, head_digest=? "
            "WHERE singleton=1",
            (self._checkpoint_digest(head), head.archive_id, head.event_count, head.digest),
        )

    def verify_continuity(self) -> ArchiveContinuity:
        """Use the locally retained intent checkpoint as the independent reference."""
        try:
            with self._transaction() as db:
                return self._archive.verify_continuity(self._expected_head(db))
        except _READ_ERRORS:
            return ArchiveContinuity.CONTINUITY_UNVERIFIABLE

    def _row_digest(self, event_id, payload, state):
        return _digest(self._target, event_id, payload, state)

    def _find(self, db, event_id):
        row = db.execute(
            "SELECT payload, state, digest FROM event_intents WHERE event_id = ?", (event_id,)
        ).fetchone()
        if row is None:
            return None
        payload, state, digest = row
        if state not in _STATES or digest != self._row_digest(event_id, payload, state):
            raise EventIntentError("invalid intent state or digest")
        try:
            record = _decode(payload)
            successor = json.loads(payload)["successor_session_id"]
            canonical = self._archive._event_payload(record, successor)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            raise EventIntentError("invalid intent payload") from error
        if event_id != record.attestation_id or payload != canonical:
            raise EventIntentError("intent identity or payload mismatch")
        return EventIntent(record, successor, payload, state)

    def _require(self, db, event_id):
        intent = self._find(db, event_id)
        if intent is None:
            raise EventIntentError("intent not found")
        return intent

    def _set_state(self, db, intent, state):
        digest = self._row_digest(intent.event_id, intent.canonical_payload, state)
        db.execute("UPDATE event_intents SET state = ?, digest = ? WHERE event_id = ?",
                   (state, digest, intent.event_id))

    def prepare(self, record: SyntheticAttestation, *, successor_session_id=None) -> EventIntent:
        """Confirm the original event on disk. An identical preparation is idempotent."""
        payload = self._archive._event_payload(record, successor_session_id)
        event_id = record.attestation_id
        with self._transaction(write=True) as db:
            existing = self._find(db, event_id)
            if existing is not None:
                if existing.canonical_payload != payload:
                    raise EventIntentError("same intent ID with different payload")
                return existing
            db.execute("INSERT INTO event_intents VALUES (?, ?, ?, ?)",
                       (event_id, payload, _PENDING, self._row_digest(event_id, payload, _PENDING)))
        return EventIntent(record, successor_session_id, payload, _PENDING)

    def load(self, event_id: str) -> EventIntent:
        with self._transaction() as db:
            return self._require(db, event_id)

    def submit_prepared(self, event_id: str) -> None:
        """Explicit first attempt. A confirmed intent precedes the event write."""
        with self._transaction(write=True) as db:
            intent = self._require(db, event_id)
            if intent.state != _PENDING:
                raise EventIntentError("intent requires reconciliation")
            self._set_state(db, intent, _UNKNOWN)
        # Keep the intent lock while submitting and retaining the returned head.
        # The already committed unknown marker survives either commit failing.
        with self._transaction(write=True) as db:
            head = self._archive.append(
                intent.record, successor_session_id=intent.successor_session_id,
                expected=self._expected_head(db),
            )
            self._retain_head(db, head)

    def reconcile(self, event_id: str) -> EventRegistrationStatus:
        """Verify the intent and record the current observation.

        Absence and unreadable history can change on a later snapshot. A
        verified registration or payload conflict is conclusive in an
        append-only archive. A different observation then blocks recovery
        and preserves the previous result as historical evidence.
        """
        with self._transaction(write=True) as db:
            intent = self._require(db, event_id)
            expected = self._expected_head(db)
            status, head = self._archive.reconcile_observation(
                intent.record, successor_session_id=intent.successor_session_id, expected=expected,
            )
            if intent.state != status.value and intent.state in (
                EventRegistrationStatus.VERIFIED_REGISTERED.value,
                EventRegistrationStatus.PAYLOAD_CONFLICT.value,
            ):
                raise EventIntentError(
                    f"reconciliation changed from {intent.state} to {status.value}"
                )
            if intent.state != status.value:
                self._set_state(db, intent, status.value)
            if head is not None and head != expected:
                self._retain_head(db, head)
        return status
