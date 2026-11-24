"""Durable local reservations for MT5 opening attempts.

An accepted or uncertain attempt remains blocking until a future, authoritative
reconciliation procedure exists. The local intent UUID is not a broker ID.
"""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_position_identity import _validate_positive_id, _validate_scope, _validate_token


_APPLICATION_ID = 0x50584F50
_SCHEMA_VERSION = 1
_BLOCKING_STATES = ("PREPARED", "ACCEPTED", "SUBMISSION_UNKNOWN")
_OUTCOMES = ("ACCEPTED", "SUBMISSION_UNKNOWN", "NOT_SENT", "DEFINITIVELY_REJECTED")
_SCHEMA = {
    "opening_archive": """CREATE TABLE opening_archive (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        archive_id TEXT NOT NULL,
        account_scope_id TEXT NOT NULL,
        server_id TEXT NOT NULL
    )""",
    "opening_intents": """CREATE TABLE opening_intents (
        intent_id TEXT PRIMARY KEY NOT NULL,
        phoenix_symbol TEXT NOT NULL,
        broker_symbol TEXT NOT NULL,
        magic TEXT NOT NULL,
        prepared_at TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN (
            'PREPARED', 'ACCEPTED', 'SUBMISSION_UNKNOWN', 'NOT_SENT', 'DEFINITIVELY_REJECTED'
        )),
        observed_at TEXT,
        order_ticket TEXT,
        deal_ticket TEXT,
        position_ticket TEXT,
        position_identifier TEXT,
        CHECK ((state = 'PREPARED') = (observed_at IS NULL)),
        CHECK (state IN ('ACCEPTED', 'SUBMISSION_UNKNOWN') OR (
            order_ticket IS NULL AND deal_ticket IS NULL
            AND position_ticket IS NULL AND position_identifier IS NULL
        ))
    )""",
    "one_active_opening": """CREATE UNIQUE INDEX one_active_opening ON opening_intents ((1))
        WHERE state IN ('PREPARED', 'ACCEPTED', 'SUBMISSION_UNKNOWN')""",
}


class OpeningIntentError(RuntimeError):
    """The archive or attempt could not be verified."""


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class MT5OpeningIntentStore:
    """One archive for one account/server and one position at a time."""

    def __init__(self, path, *, archive_id, account_scope_id, server_id):
        self._path = Path(path).resolve()
        if not self._path.name.endswith(".mt5-openings.sqlite"):
            raise OpeningIntentError("use a dedicated .mt5-openings.sqlite file")
        self._binding = (
            _validate_scope(archive_id),
            _validate_scope(account_scope_id),
            _validate_token(server_id, "server_id"),
        )
        if None in self._binding:
            raise OpeningIntentError("an explicit archive, account and server binding is required")

    @classmethod
    def provision(cls, path, *, archive_id, account_scope_id, server_id):
        """Explicitly create a fresh archive. Never adopt or replace an existing file."""
        store = cls(path, archive_id=archive_id, account_scope_id=account_scope_id, server_id=server_id)
        with store._path.open("xb"):
            pass
        with store._transaction(write=True, verify=False) as db:
            db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            for statement in _SCHEMA.values():
                db.execute(statement)
            db.execute("INSERT INTO opening_archive VALUES (1, ?, ?, ?)", store._binding)
        return store

    @contextmanager
    def _transaction(self, *, write=False, verify=True):
        # mode=rw is deliberate: a missing archive after a restart is an error.
        uri = f"{self._path.as_uri()}?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous = FULL")
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                raise OpeningIntentError("unexpected opening archive journal mode")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                if verify:
                    self._verify(db)
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _verify(self, db):
        if (
            db.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION
            or dict(db.execute(
                "SELECT name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            ).fetchall()) != _SCHEMA
        ):
            raise OpeningIntentError("unknown opening archive schema")
        if [row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"]:
            raise OpeningIntentError("opening archive integrity check failed")
        bindings = [tuple(row) for row in db.execute(
            "SELECT archive_id, account_scope_id, server_id FROM opening_archive"
        )]
        if bindings != [self._binding]:
            raise OpeningIntentError("opening archive identity or account binding changed")

    def _require_context(self, context):
        if (
            not isinstance(context, MT5AccountContext)
            or (context.account_scope_id, context.server_id) != self._binding[1:]
        ):
            raise OpeningIntentError("opening context does not match the archive binding")

    @staticmethod
    def _active(db):
        row = db.execute(
            """SELECT * FROM opening_intents WHERE state IN (?, ?, ?)""", _BLOCKING_STATES
        ).fetchone()
        return dict(row) if row is not None else None

    def recover(self):
        """Return the blocking attempt or None after verifying the bound archive."""
        with self._transaction() as db:
            return self._active(db)

    def matches_prepared(self, intent_id, context):
        """Check the archive binding and the active reservation in one snapshot."""
        self._require_context(context)
        active = self.recover()
        return active is not None and (
            active["intent_id"], active["state"], active["phoenix_symbol"],
            active["broker_symbol"], active["magic"]
        ) == (
            intent_id, "PREPARED", context.phoenix_symbol,
            context.broker_symbol, str(context.magic)
        )

    def prepare(self, context, *, intent_id=None):
        """Reserve the only slot. Return the UUID only after commit succeeds."""
        self._require_context(context)
        intent_id = str(uuid4()) if intent_id is None else _validate_scope(intent_id)
        with self._transaction(write=True) as db:
            if db.execute("SELECT 1 FROM opening_intents WHERE intent_id = ?", (intent_id,)).fetchone():
                raise OpeningIntentError("duplicate intent cannot authorize an opening")
            if self._active(db) is not None:
                raise OpeningIntentError("another opening requires reconciliation")
            db.execute(
                """INSERT INTO opening_intents
                   (intent_id, phoenix_symbol, broker_symbol, magic, prepared_at, state)
                   VALUES (?, ?, ?, ?, ?, 'PREPARED')""",
                (intent_id, context.phoenix_symbol, context.broker_symbol, str(context.magic), _utc_now()),
            )
        return intent_id

    def record_outcome(
        self, intent_id, state, *, order_ticket=None, deal_ticket=None,
        position_ticket=None, position_identifier=None,
    ):
        """Record a correlated observation once. Repeating an identical observation is safe."""
        intent_id = _validate_scope(intent_id)
        if intent_id is None or state not in _OUTCOMES:
            raise OpeningIntentError("invalid opening outcome")
        values = (
            order_ticket, deal_ticket, position_ticket, position_identifier,
        )
        tickets = tuple(
            str(_validate_positive_id(value, "MT5 identifier")) if value is not None else None
            for value in values
        )
        if state in ("NOT_SENT", "DEFINITIVELY_REJECTED") and any(tickets):
            raise OpeningIntentError("non-execution cannot carry execution identifiers")
        with self._transaction(write=True) as db:
            row = db.execute(
                """SELECT state, order_ticket, deal_ticket, position_ticket, position_identifier
                   FROM opening_intents WHERE intent_id = ?""",
                (intent_id,),
            ).fetchone()
            if row is None:
                raise OpeningIntentError("unknown opening intent")
            if tuple(row) == (state, *tickets):
                return
            if row["state"] != "PREPARED":
                raise OpeningIntentError("conflicting outcome for opening intent")
            db.execute(
                """UPDATE opening_intents SET state = ?, observed_at = ?,
                       order_ticket = ?, deal_ticket = ?, position_ticket = ?, position_identifier = ?
                   WHERE intent_id = ?""",
                (state, _utc_now(), *tickets, intent_id),
            )
