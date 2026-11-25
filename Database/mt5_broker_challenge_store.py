"""PROJECT PHOENIX AI - Persistent Challenge Store V10.4.8.

Local offline persistence of issued and consumed challenges.
No broker authentication or operational authorization.
"""

import json
import sqlite3

from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from Core.mt5_broker_challenge_binding import (
    BrokerChallenge,
    _valid_challenge,
    _valid_digest,
    _valid_token,
    _valid_utc,
)


_APPLICATION_ID = 0x50584348
_SCHEMA_VERSION = 2

_SCHEMA = {
    "challenge_archive": """CREATE TABLE challenge_archive (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        archive_id TEXT NOT NULL
    )""",

    "issued_challenges": """CREATE TABLE issued_challenges (
        nonce TEXT PRIMARY KEY NOT NULL,
        payload TEXT NOT NULL
    )""",

    "consumed_challenges": """CREATE TABLE consumed_challenges (
        nonce TEXT PRIMARY KEY NOT NULL
            REFERENCES issued_challenges(nonce),
        source_id TEXT NOT NULL,
        unique_reference TEXT NOT NULL,
        payload_digest TEXT NOT NULL,
        consumed_at TEXT NOT NULL,
        UNIQUE (source_id, unique_reference)
    )""",
}

for _table in (
    "issued_challenges",
    "consumed_challenges",
    "challenge_archive",
):
    for _operation in ("UPDATE", "DELETE"):
        _name = f"{_table}_no_{_operation.lower()}"

        _SCHEMA[_name] = (
            f"CREATE TRIGGER {_name} "
            f"BEFORE {_operation} ON {_table} "
            "BEGIN SELECT RAISE(ABORT, "
            "'append-only challenge archive'); END"
        )



# Reject replacement independently of recursive_triggers.
_INSERT_GUARDS = {
    "challenge_archive":
        "singleton = NEW.singleton",
    "issued_challenges":
        "nonce = NEW.nonce",
    "consumed_challenges":
        "nonce = NEW.nonce OR "
        "(source_id = NEW.source_id AND "
        "unique_reference = NEW.unique_reference)",
}

for _table, _condition in _INSERT_GUARDS.items():
    _name = f"{_table}_no_replace"
    _SCHEMA[_name] = (
        f"CREATE TRIGGER {_name} "
        f"BEFORE INSERT ON {_table} "
        f"WHEN EXISTS (SELECT 1 FROM {_table} "
        f"WHERE {_condition}) "
        "BEGIN SELECT RAISE(ABORT, "
        "'append-only replacement forbidden'); END"
    )


class ChallengeStoreError(RuntimeError):
    """Challenge persistence cannot be verified."""


def _encode(challenge):
    if not _valid_challenge(challenge):
        raise ChallengeStoreError("CHALLENGE_INVALID")

    return json.dumps(
        {
            "source_id": challenge.source_id,
            "account_scope_id": challenge.account_scope_id,
            "server_id": challenge.server_id,
            "session_id": challenge.session_id,
            "nonce": challenge.nonce,
            "issued_at": challenge.issued_at.isoformat(),
            "expires_at": challenge.expires_at.isoformat(),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _decode(payload):
    data = json.loads(payload)

    for name in ("issued_at", "expires_at"):
        data[name] = datetime.fromisoformat(data[name])

    challenge = BrokerChallenge(**data)

    if _encode(challenge) != payload:
        raise ChallengeStoreError(
            "NONCANONICAL_CHALLENGE"
        )

    return challenge


class MT5BrokerChallengeStore:
    """Explicitly provisioned append-only local challenge archive."""

    def __init__(self, path, *, archive_id):
        self._path = Path(path).resolve()

        if not self._path.name.endswith(
            ".mt5-challenges.sqlite"
        ):
            raise ChallengeStoreError(
                "ARCHIVE_PATH_INVALID"
            )

        if not _valid_token(archive_id):
            raise ChallengeStoreError(
                "ARCHIVE_ID_INVALID"
            )

        self._archive_id = archive_id

    @classmethod
    def provision(cls, path, *, archive_id):
        store = cls(
            path,
            archive_id=archive_id,
        )

        try:
            with store._path.open("xb"):
                pass

            with store._transaction(
                write=True,
                verify=False,
            ) as db:
                db.execute(
                    f"PRAGMA application_id = {_APPLICATION_ID}"
                )

                db.execute(
                    f"PRAGMA user_version = {_SCHEMA_VERSION}"
                )

                for statement in _SCHEMA.values():
                    db.execute(statement)

                db.execute(
                    "INSERT INTO challenge_archive VALUES (1, ?)",
                    (archive_id,),
                )

        except OSError as exc:
            raise ChallengeStoreError(
                "ARCHIVE_PROVISION_FAILED"
            ) from exc

        return store

    @contextmanager
    def _transaction(self, *, write=False, verify=True):
        uri = f"{self._path.as_uri()}?mode=rw"

        try:
            with closing(
                sqlite3.connect(
                    uri,
                    uri=True,
                    isolation_level=None,
                    timeout=5,
                )
            ) as db:
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("PRAGMA synchronous = FULL")
                db.execute("PRAGMA recursive_triggers = ON")

                if db.execute(
                    "PRAGMA journal_mode"
                ).fetchone()[0] != "delete":
                    raise ChallengeStoreError(
                        "ARCHIVE_JOURNAL_MODE_INVALID"
                    )

                db.execute(
                    "BEGIN IMMEDIATE" if write else "BEGIN"
                )

                try:
                    if verify:
                        self._verify(db)

                    yield db

                    db.commit()

                except BaseException:
                    db.rollback()
                    raise

        except (
            sqlite3.Error,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
        ) as exc:
            raise ChallengeStoreError(
                "ARCHIVE_OPERATION_FAILED"
            ) from exc

    def _verify(self, db):
        if db.execute(
            "PRAGMA application_id"
        ).fetchone()[0] != _APPLICATION_ID:
            raise ChallengeStoreError(
                "ARCHIVE_APPLICATION_INVALID"
            )

        if db.execute(
            "PRAGMA user_version"
        ).fetchone()[0] != _SCHEMA_VERSION:
            raise ChallengeStoreError(
                "ARCHIVE_VERSION_INVALID"
            )

        schema = dict(db.execute(
            "SELECT name, sql FROM sqlite_schema "
            "WHERE name NOT GLOB 'sqlite_*'"
        ))

        if schema != _SCHEMA:
            raise ChallengeStoreError(
                "ARCHIVE_SCHEMA_INVALID"
            )

        if db.execute(
            "PRAGMA integrity_check"
        ).fetchall() != [("ok",)]:
            raise ChallengeStoreError(
                "ARCHIVE_INTEGRITY_FAILED"
            )

        if db.execute(
            "PRAGMA foreign_key_check"
        ).fetchall():
            raise ChallengeStoreError(
                "ARCHIVE_FOREIGN_KEY_FAILED"
            )

        if db.execute(
            "SELECT singleton, archive_id "
            "FROM challenge_archive"
        ).fetchall() != [(1, self._archive_id)]:
            raise ChallengeStoreError(
                "ARCHIVE_IDENTITY_MISMATCH"
            )

        for nonce, payload in db.execute(
            "SELECT nonce, payload FROM issued_challenges"
        ):
            challenge = _decode(payload)

            if nonce != challenge.nonce:
                raise ChallengeStoreError(
                    "STORED_NONCE_MISMATCH"
                )

        rows = db.execute(
            """SELECT c.source_id, c.unique_reference,
                      c.payload_digest, c.consumed_at,
                      i.payload
               FROM consumed_challenges c
               JOIN issued_challenges i
               ON c.nonce = i.nonce"""
        )

        for source, reference, digest, instant, payload in rows:
            challenge = _decode(payload)
            consumed_at = datetime.fromisoformat(instant)

            if (
                source != challenge.source_id
                or not _valid_token(reference)
                or not _valid_digest(digest)
                or not _valid_utc(consumed_at)
                or not (
                    challenge.issued_at
                    <= consumed_at
                    < challenge.expires_at
                )
            ):
                raise ChallengeStoreError(
                    "CONSUMPTION_RECORD_INVALID"
                )

    def verify(self):
        with self._transaction():
            pass

    def register(self, challenge, *, now):
        payload = _encode(challenge)

        if (
            not _valid_utc(now)
            or not (
                challenge.issued_at
                <= now
                < challenge.expires_at
            )
        ):
            raise ChallengeStoreError(
                "CHALLENGE_TIME_INVALID"
            )

        with self._transaction(write=True) as db:
            if db.execute(
                "SELECT 1 FROM issued_challenges WHERE nonce = ?",
                (challenge.nonce,),
            ).fetchone():
                raise ChallengeStoreError(
                    "CHALLENGE_ALREADY_REGISTERED"
                )

            db.execute(
                "INSERT INTO issued_challenges VALUES (?, ?)",
                (challenge.nonce, payload),
            )

    def get_pending(self, nonce, *, now):
        if not _valid_digest(nonce) or not _valid_utc(now):
            raise ChallengeStoreError(
                "CHALLENGE_LOOKUP_INVALID"
            )

        with self._transaction() as db:
            row = db.execute(
                """SELECT i.payload
                   FROM issued_challenges i
                   WHERE i.nonce = ?
                   AND NOT EXISTS (
                       SELECT 1 FROM consumed_challenges c
                       WHERE c.nonce = i.nonce
                   )""",
                (nonce,),
            ).fetchone()

            if row is None:
                raise ChallengeStoreError(
                    "CHALLENGE_NOT_PENDING"
                )

            challenge = _decode(row[0])

            if not (
                challenge.issued_at
                <= now
                < challenge.expires_at
            ):
                raise ChallengeStoreError(
                    "CHALLENGE_TIME_INVALID"
                )

            return challenge

    def consume(
        self,
        challenge,
        *,
        unique_reference,
        payload_digest,
        now,
    ):
        """Record local consumption once.

        This storage operation does not verify signatures.
        The future integration must verify evidence first.
        """

        payload = _encode(challenge)

        if (
            not _valid_token(unique_reference)
            or not _valid_digest(payload_digest)
            or not _valid_utc(now)
        ):
            raise ChallengeStoreError(
                "CONSUMPTION_INPUT_INVALID"
            )

        if not (
            challenge.issued_at
            <= now
            < challenge.expires_at
        ):
            raise ChallengeStoreError(
                "CHALLENGE_TIME_INVALID"
            )

        with self._transaction(write=True) as db:
            row = db.execute(
                "SELECT payload FROM issued_challenges WHERE nonce = ?",
                (challenge.nonce,),
            ).fetchone()

            if row is None or row[0] != payload:
                raise ChallengeStoreError(
                    "CHALLENGE_NOT_REGISTERED_OR_MISMATCH"
                )

            if db.execute(
                "SELECT 1 FROM consumed_challenges WHERE nonce = ?",
                (challenge.nonce,),
            ).fetchone():
                raise ChallengeStoreError(
                    "NONCE_ALREADY_CONSUMED"
                )

            if db.execute(
                """SELECT 1 FROM consumed_challenges
                   WHERE source_id = ?
                   AND unique_reference = ?""",
                (
                    challenge.source_id,
                    unique_reference,
                ),
            ).fetchone():
                raise ChallengeStoreError(
                    "REFERENCE_ALREADY_CONSUMED"
                )

            db.execute(
                "INSERT INTO consumed_challenges VALUES (?, ?, ?, ?, ?)",
                (
                    challenge.nonce,
                    challenge.source_id,
                    unique_reference,
                    payload_digest,
                    now.isoformat(),
                ),
            )

        # No success is returned before the commit.
        # No trading authorization is produced.
