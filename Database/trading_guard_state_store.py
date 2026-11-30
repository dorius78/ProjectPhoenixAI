"""PROJECT PHOENIX AI - Trading Guard State Store V1.

Offline append-only persistence.
No broker verification or operational authorization.
"""

import json
import sqlite3

from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from Core.trading_guard_state import TradingGuardState


_APPLICATION_ID = 0x50584753
_SCHEMA_VERSION = 3

_SCHEMA = {
    "guard_archive": """
        CREATE TABLE guard_archive (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            archive_id TEXT NOT NULL
        )
    """,
    "guard_states": """
        CREATE TABLE guard_states (
            account_scope_id TEXT NOT NULL,
            server_id TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision >= 1),
            payload TEXT NOT NULL,
            PRIMARY KEY (
                account_scope_id,
                server_id,
                revision
            )
        )
    """,
}

for _table in ("guard_archive", "guard_states"):
    for _operation in ("UPDATE", "DELETE"):
        _name = f"{_table}_no_{_operation.lower()}"

        _SCHEMA[_name] = (
            f"CREATE TRIGGER {_name} "
            f"BEFORE {_operation} ON {_table} "
            "BEGIN SELECT RAISE(ABORT, "
            "'append-only guard archive'); END"
        )

_SCHEMA["guard_archive_no_replace"] = """
    CREATE TRIGGER guard_archive_no_replace
    BEFORE INSERT ON guard_archive
    WHEN EXISTS (SELECT 1 FROM guard_archive)
    BEGIN
        SELECT RAISE(ABORT, 'archive replacement forbidden');
    END
"""

_SCHEMA["guard_states_no_replace"] = """
    CREATE TRIGGER guard_states_no_replace
    BEFORE INSERT ON guard_states
    WHEN EXISTS (
        SELECT 1 FROM guard_states
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND revision = NEW.revision
    )
    BEGIN
        SELECT RAISE(ABORT, 'state replacement forbidden');
    END
"""


_SCHEMA["guard_close_events"] = """
    CREATE TABLE guard_close_events (
        account_scope_id TEXT NOT NULL,
        server_id TEXT NOT NULL,
        trade_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (
            account_scope_id,
            server_id,
            trade_id
        ),
        UNIQUE (
            account_scope_id,
            server_id,
            revision
        ),
        FOREIGN KEY (
            account_scope_id,
            server_id,
            revision
        ) REFERENCES guard_states (
            account_scope_id,
            server_id,
            revision
        )
    )
"""

for _operation in ("UPDATE", "DELETE"):
    _name = f"guard_close_events_no_{_operation.lower()}"

    _SCHEMA[_name] = (
        f"CREATE TRIGGER {_name} "
        f"BEFORE {_operation} ON guard_close_events "
        "BEGIN SELECT RAISE(ABORT, "
        "'append-only close events'); END"
    )

_SCHEMA["guard_close_events_no_replace"] = """
    CREATE TRIGGER guard_close_events_no_replace
    BEFORE INSERT ON guard_close_events
    WHEN EXISTS (
        SELECT 1 FROM guard_close_events
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND (
              trade_id = NEW.trade_id
              OR revision = NEW.revision
          )
    )
    BEGIN
        SELECT RAISE(ABORT, 'close event replacement forbidden');
    END
"""


_SCHEMA["guard_rollover_events"] = """
    CREATE TABLE guard_rollover_events (
        account_scope_id TEXT NOT NULL,
        server_id TEXT NOT NULL,
        balance_day TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 2),
        payload TEXT NOT NULL,
        PRIMARY KEY (
            account_scope_id,
            server_id,
            balance_day
        ),
        UNIQUE (
            account_scope_id,
            server_id,
            revision
        ),
        FOREIGN KEY (
            account_scope_id,
            server_id,
            revision
        ) REFERENCES guard_states (
            account_scope_id,
            server_id,
            revision
        )
    )
"""

for _operation in ("UPDATE", "DELETE"):
    _name = f"guard_rollover_events_no_{_operation.lower()}"

    _SCHEMA[_name] = (
        f"CREATE TRIGGER {_name} "
        f"BEFORE {_operation} ON guard_rollover_events "
        "BEGIN SELECT RAISE(ABORT, "
        "'append-only rollover events'); END"
    )

_SCHEMA["guard_rollover_events_no_replace"] = """
    CREATE TRIGGER guard_rollover_events_no_replace
    BEFORE INSERT ON guard_rollover_events
    WHEN EXISTS (
        SELECT 1 FROM guard_rollover_events
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND (
              balance_day = NEW.balance_day
              OR revision = NEW.revision
          )
    )
    BEGIN
        SELECT RAISE(ABORT, 'rollover replacement forbidden');
    END
"""

_SCHEMA["guard_rollover_events_no_close_overlap"] = """
    CREATE TRIGGER guard_rollover_events_no_close_overlap
    BEFORE INSERT ON guard_rollover_events
    WHEN EXISTS (
        SELECT 1 FROM guard_close_events
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND revision = NEW.revision
    )
    BEGIN
        SELECT RAISE(ABORT, 'revision already has close event');
    END
"""

_SCHEMA["guard_close_events_no_rollover_overlap"] = """
    CREATE TRIGGER guard_close_events_no_rollover_overlap
    BEFORE INSERT ON guard_close_events
    WHEN EXISTS (
        SELECT 1 FROM guard_rollover_events
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND revision = NEW.revision
    )
    BEGIN
        SELECT RAISE(ABORT, 'revision already has rollover event');
    END
"""


def _schema_for_version(version):
    if version == 3:
        return dict(_SCHEMA)

    if version in (4, 5):
        from Database.paper_lifecycle_schema import (
            PAPER_SCHEMA_STATEMENTS,
            PAPER_SCHEMA_V5_STATEMENTS,
        )

        statements = (
            PAPER_SCHEMA_STATEMENTS
            if version == 4
            else PAPER_SCHEMA_V5_STATEMENTS
        )

        schema = dict(_SCHEMA)

        for statement in statements:
            name = statement.split()[2]

            if name in schema:
                raise ValueError("SCHEMA_NAME_COLLISION")

            schema[name] = statement

        return schema

    raise ValueError("UNSUPPORTED_SCHEMA_VERSION")


class TradingGuardStoreError(RuntimeError):
    """Persistent risk state is unavailable or inconsistent."""


def _encode(state):
    if not isinstance(state, TradingGuardState):
        raise TradingGuardStoreError("STATE_INVALID")

    return json.dumps(
        {
            "account_scope_id": state.account_scope_id,
            "server_id": state.server_id,
            "account_currency": state.account_currency,
            "balance_day": state.balance_day.isoformat(),
            "day_start_balance": str(state.day_start_balance),
            "daily_pnl": str(state.daily_pnl),
            "consecutive_losses": state.consecutive_losses,
            "observed_at": state.observed_at.astimezone(
                timezone.utc
            ).isoformat(),
            "revision": state.revision,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _decode(payload):
    data = json.loads(payload)

    data["balance_day"] = date.fromisoformat(
        data["balance_day"]
    )

    data["observed_at"] = datetime.fromisoformat(
        data["observed_at"]
    )

    for field in ("day_start_balance", "daily_pnl"):
        data[field] = Decimal(data[field])

    state = TradingGuardState(**data)

    if _encode(state) != payload:
        raise TradingGuardStoreError(
            "NONCANONICAL_STATE"
        )

    return state


def _normalize_sql(sql):
    return " ".join(sql.split()).rstrip(";")


class TradingGuardStateStore:

    def __init__(self, path, *, archive_id):
        self._path = Path(path).resolve()

        if not self._path.name.endswith(
            ".trading-guard.sqlite"
        ):
            raise TradingGuardStoreError(
                "ARCHIVE_PATH_INVALID"
            )

        try:
            if (
                not isinstance(archive_id, str)
                or str(UUID(archive_id)) != archive_id
                or UUID(archive_id).int == 0
            ):
                raise ValueError("Invalid archive ID")

        except (ValueError, TypeError, AttributeError) as exc:
            raise TradingGuardStoreError(
                "ARCHIVE_ID_INVALID"
            ) from exc

        self._archive_id = archive_id

    @classmethod
    def provision(cls, path, *, archive_id, schema_version=3):
        if type(schema_version) is not int or schema_version not in (3, 4, 5):
            raise TradingGuardStoreError("ARCHIVE_FORMAT_INVALID")
        schema = _schema_for_version(schema_version)
        store = cls(path, archive_id=archive_id)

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
                    f"PRAGMA user_version = {schema_version}"
                )

                for statement in schema.values():
                    db.execute(statement)

                db.execute(
                    "INSERT INTO guard_archive VALUES (1, ?)",
                    (archive_id,),
                )

        except OSError as exc:
            raise TradingGuardStoreError(
                "ARCHIVE_PROVISION_FAILED"
            ) from exc

        return store

    @contextmanager
    def _transaction(self, *, write=False, verify=True):
        try:
            mode = "rw" if write else "ro"
            uri = self._path.as_uri() + f"?mode={mode}"

            with closing(
                sqlite3.connect(
                    uri,
                    uri=True,
                    timeout=5,
                    isolation_level=None,
                )
            ) as db:
                db.execute("PRAGMA foreign_keys = ON")

                if write:
                    db.execute("PRAGMA synchronous = FULL")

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

        except TradingGuardStoreError:
            raise

        except Exception as exc:
            raise TradingGuardStoreError(
                "ARCHIVE_OPERATION_FAILED"
            ) from exc

    def _verify(self, db):
        application_id = db.execute(
            "PRAGMA application_id"
        ).fetchone()[0]

        version = db.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if (
            application_id != _APPLICATION_ID
            or version not in (3, 4, 5)
        ):
            raise TradingGuardStoreError(
                "ARCHIVE_FORMAT_INVALID"
            )

        if db.execute(
            "PRAGMA quick_check"
        ).fetchall() != [("ok",)]:
            raise TradingGuardStoreError(
                "ARCHIVE_INTEGRITY_INVALID"
            )

        actual = dict(
            db.execute(
                """SELECT name, sql
                   FROM sqlite_master
                   WHERE name NOT LIKE 'sqlite_%'"""
            ).fetchall()
        )

        schema = _schema_for_version(version)

        if set(actual) != set(schema):
            raise TradingGuardStoreError(
                "ARCHIVE_SCHEMA_INVALID"
            )

        for name, statement in schema.items():
            if (
                _normalize_sql(actual[name])
                != _normalize_sql(statement)
            ):
                raise TradingGuardStoreError(
                    "ARCHIVE_SCHEMA_INVALID"
                )

        rows = db.execute(
            "SELECT singleton, archive_id FROM guard_archive"
        ).fetchall()

        if rows != [(1, self._archive_id)]:
            raise TradingGuardStoreError(
                "ARCHIVE_ID_MISMATCH"
            )

    def register_paper_opening(
        self, *, identity, opening_revision,
        opened_at, payload,
    ):
        from hashlib import sha256
        from zoneinfo import ZoneInfo
        from Core.paper_position_identity import PaperPositionIdentity

        if not isinstance(identity, PaperPositionIdentity):
            raise TradingGuardStoreError("PAPER_IDENTITY_INVALID")

        if type(opening_revision) is not int or opening_revision < 1:
            raise TradingGuardStoreError("PAPER_REVISION_INVALID")

        if not isinstance(opened_at, datetime) or opened_at.utcoffset() is None:
            raise TradingGuardStoreError("PAPER_TIME_INVALID")

        if not isinstance(payload, dict) or not payload:
            raise TradingGuardStoreError("PAPER_PAYLOAD_INVALID")

        opened_at = opened_at.astimezone(timezone.utc)
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
        digest = sha256(encoded.encode("utf-8")).hexdigest()

        scope = (identity.account_scope_id, identity.server_id)

        record = (
            *scope, identity.position_id,
            identity.account_currency, identity.trade_id,
            opening_revision, opened_at.isoformat(),
            encoded, digest,
        )

        with self._transaction(write=True) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (4, 5):
                raise TradingGuardStoreError("PAPER_SCHEMA_REQUIRED")

            state = self._history(db, *scope)

            if state is None or state.account_currency != identity.account_currency:
                raise TradingGuardStoreError("PAPER_ACCOUNT_MISMATCH")

            existing = db.execute(
                "SELECT * FROM paper_openings "
                "WHERE account_scope_id=? AND server_id=? "
                "AND position_id=?",
                (*scope, identity.position_id),
            ).fetchone()

            if existing is not None:
                if existing != record:
                    raise TradingGuardStoreError("PAPER_OPENING_CONFLICT")
                return digest

            if state.revision != opening_revision:
                raise TradingGuardStoreError("PAPER_REVISION_CONFLICT")

            if opened_at < state.observed_at:
                raise TradingGuardStoreError("PAPER_TIME_REGRESSION")

            if opened_at.astimezone(ZoneInfo("Europe/Prague")).date() != state.balance_day:
                raise TradingGuardStoreError("PAPER_DAY_MISMATCH")

            db.execute(
                "INSERT INTO paper_openings VALUES (?,?,?,?,?,?,?,?,?)",
                record,
            )

            return digest

    @staticmethod
    def _validate_paper_protection(previous, candidate, side, entry, target):
        stop = candidate["stop_loss"]
        be = candidate["break_even"]

        if not isinstance(stop, Decimal) or not stop.is_finite() or stop <= 0:
            raise TradingGuardStoreError("PROTECTION_STOP_INVALID")

        if type(be) is not bool:
            raise TradingGuardStoreError("PROTECTION_BE_INVALID")

        if previous["break_even"] and not be:
            raise TradingGuardStoreError("PROTECTION_BE_REGRESSION")

        old_stop = previous["stop_loss"]

        if side == "BUY":
            valid = old_stop <= stop < target
            if be:
                valid = valid and stop >= entry
            else:
                valid = valid and stop < entry

        elif side == "SELL":
            valid = target < stop <= old_stop
            if be:
                valid = valid and stop <= entry
            else:
                valid = valid and stop > entry

        else:
            valid = False

        if not valid:
            raise TradingGuardStoreError("PROTECTION_DIRECTION_INVALID")

    def _paper_protection_history(self, db, identity):
        from hashlib import sha256
        from Core.paper_position_identity import PaperPositionIdentity

        if not isinstance(identity, PaperPositionIdentity):
            raise TradingGuardStoreError("PROTECTION_IDENTITY_INVALID")

        if db.execute("PRAGMA user_version").fetchone()[0] != 5:
            raise TradingGuardStoreError("PROTECTION_SCHEMA_REQUIRED")

        scope = (
            identity.account_scope_id,
            identity.server_id,
            identity.position_id,
        )

        state = self._history(db, *scope[:2])

        if state is None or state.account_currency != identity.account_currency:
            raise TradingGuardStoreError("PROTECTION_ACCOUNT_INVALID")

        opening = db.execute(
            "SELECT * FROM paper_openings "
            "WHERE account_scope_id=? AND server_id=? AND position_id=?",
            scope,
        ).fetchone()

        if opening is None:
            raise TradingGuardStoreError("PROTECTION_OPENING_MISSING")

        if opening[3] != identity.account_currency or opening[4] != identity.trade_id:
            raise TradingGuardStoreError("PROTECTION_IDENTITY_CONFLICT")

        opening_digest = opening[8]

        if sha256(opening[7].encode("utf-8")).hexdigest() != opening_digest:
            raise TradingGuardStoreError("PROTECTION_OPENING_DIGEST_INVALID")

        payload = json.loads(opening[7])

        side = payload["side"]
        entry = Decimal(payload["entry"])
        target = Decimal(payload["take_profit"])
        stop = Decimal(payload["stop_loss"])

        if not all(x.is_finite() and x > 0 for x in (entry, target, stop)):
            raise TradingGuardStoreError("PROTECTION_OPENING_INVALID")

        if not (
            (side == "BUY" and stop < entry < target)
            or (side == "SELL" and target < entry < stop)
        ):
            raise TradingGuardStoreError("PROTECTION_OPENING_INVALID")

        opened_at = datetime.fromisoformat(opening[6])

        if opened_at.utcoffset() is None:
            raise TradingGuardStoreError("PROTECTION_TIME_INVALID")

        previous = {
            "sequence": 0,
            "evaluated_at": opened_at,
            "stop_loss": stop,
            "break_even": False,
            "payload_digest": opening_digest,
        }

        rows = db.execute(
            "SELECT sequence, evaluated_at, opening_digest, "
            "previous_digest, payload, payload_digest "
            "FROM paper_position_protections "
            "WHERE account_scope_id=? AND server_id=? AND position_id=? "
            "ORDER BY sequence",
            scope,
        ).fetchall()

        for seq, stamp, origin, parent, encoded, digest in rows:
            if seq != previous["sequence"] + 1:
                raise TradingGuardStoreError("PROTECTION_SEQUENCE_INVALID")

            if origin != opening_digest or parent != previous["payload_digest"]:
                raise TradingGuardStoreError("PROTECTION_CHAIN_INVALID")

            observed = datetime.fromisoformat(stamp)

            if observed.utcoffset() is None or observed <= previous["evaluated_at"]:
                raise TradingGuardStoreError("PROTECTION_TIME_REGRESSION")

            data = json.loads(encoded)

            candidate = {
                "sequence": seq,
                "evaluated_at": observed,
                "stop_loss": Decimal(data["stop_loss"]),
                "break_even": data["break_even"],
                "payload_digest": digest,
            }

            expected = {
                "sequence": seq,
                "evaluated_at": observed.astimezone(timezone.utc).isoformat(),
                "opening_digest": origin,
                "previous_digest": parent,
                "stop_loss": str(candidate["stop_loss"]),
                "break_even": candidate["break_even"],
            }

            canonical = json.dumps(
                expected, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            )

            if stamp != expected["evaluated_at"] or canonical != encoded:
                raise TradingGuardStoreError("PROTECTION_PAYLOAD_INVALID")

            if sha256(encoded.encode("utf-8")).hexdigest() != digest:
                raise TradingGuardStoreError("PROTECTION_DIGEST_INVALID")

            self._validate_paper_protection(
                previous, candidate, side, entry, target,
            )

            previous = candidate

        closure = db.execute(
            "SELECT closed_at FROM paper_closures "
            "WHERE account_scope_id=? AND server_id=? AND position_id=?",
            scope,
        ).fetchone()

        if closure is not None:
            closed_at = datetime.fromisoformat(closure[0])

            if closed_at.utcoffset() is None or closed_at <= previous["evaluated_at"]:
                raise TradingGuardStoreError("PROTECTION_CLOSE_TIME_INVALID")

        return previous, opening_digest, side, entry, target, closure

    def load_paper_protection(self, *, identity):
        with self._transaction() as db:
            previous, _, _, _, _, _ = self._paper_protection_history(
                db, identity,
            )
            return previous

    def register_paper_protection(
        self, *, identity, expected_sequence, expected_digest,
        evaluated_at, stop_loss, break_even,
    ):
        from hashlib import sha256

        if type(expected_sequence) is not int or expected_sequence < 0:
            raise TradingGuardStoreError("PROTECTION_SEQUENCE_INVALID")

        if not isinstance(evaluated_at, datetime) or evaluated_at.utcoffset() is None:
            raise TradingGuardStoreError("PROTECTION_TIME_INVALID")

        evaluated_at = evaluated_at.astimezone(timezone.utc)

        with self._transaction(write=True) as db:
            previous, origin, side, entry, target, closure = (
                self._paper_protection_history(db, identity)
            )

            if closure is not None:
                raise TradingGuardStoreError("PROTECTION_POSITION_CLOSED")

            if (
                expected_sequence != previous["sequence"]
                or expected_digest != previous["payload_digest"]
            ):
                raise TradingGuardStoreError("PROTECTION_REVISION_CONFLICT")

            if evaluated_at <= previous["evaluated_at"]:
                raise TradingGuardStoreError("PROTECTION_TIME_REGRESSION")

            state = self._history(
                db, identity.account_scope_id, identity.server_id,
            )

            if evaluated_at < state.observed_at:
                raise TradingGuardStoreError("PROTECTION_STATE_TIME_CONFLICT")

            candidate = {
                "stop_loss": stop_loss,
                "break_even": break_even,
            }

            self._validate_paper_protection(
                previous, candidate, side, entry, target,
            )

            if (
                stop_loss == previous["stop_loss"]
                and break_even == previous["break_even"]
            ):
                raise TradingGuardStoreError("PROTECTION_UNCHANGED")

            seq = expected_sequence + 1
            stamp = evaluated_at.isoformat()

            payload = {
                "sequence": seq,
                "evaluated_at": stamp,
                "opening_digest": origin,
                "previous_digest": expected_digest,
                "stop_loss": str(stop_loss),
                "break_even": break_even,
            }

            encoded = json.dumps(
                payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            )

            digest = sha256(encoded.encode("utf-8")).hexdigest()

            db.execute(
                "INSERT INTO paper_position_protections "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    identity.account_scope_id,
                    identity.server_id,
                    identity.position_id,
                    seq, stamp, origin,
                    expected_digest, encoded, digest,
                ),
            )

            return {
                "sequence": seq,
                "evaluated_at": evaluated_at,
                "stop_loss": stop_loss,
                "break_even": break_even,
                "payload_digest": digest,
            }

    def load_active_paper_position(
        self, *, account_scope_id, server_id,
    ):
        from hashlib import sha256
        from Core.paper_position_identity import PaperPositionIdentity

        scope = (account_scope_id, server_id)

        with self._transaction() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (4, 5):
                raise TradingGuardStoreError("PAPER_SCHEMA_REQUIRED")

            state = self._history(db, *scope)

            if state is None:
                raise TradingGuardStoreError("RISK_STATE_UNAVAILABLE")

            rows = db.execute(
                "SELECT o.* FROM paper_openings AS o "
                "WHERE o.account_scope_id=? AND o.server_id=? "
                "AND NOT EXISTS ("
                "SELECT 1 FROM paper_closures AS c "
                "WHERE c.account_scope_id=o.account_scope_id "
                "AND c.server_id=o.server_id "
                "AND c.position_id=o.position_id)",
                scope,
            ).fetchall()

            if not rows:
                return None

            if len(rows) != 1:
                raise TradingGuardStoreError("MULTIPLE_PAPER_POSITIONS")

            row = rows[0]

            identity = PaperPositionIdentity(
                account_scope_id=row[0],
                server_id=row[1],
                position_id=row[2],
                account_currency=row[3],
            )

            if identity.trade_id != row[4]:
                raise TradingGuardStoreError("PAPER_IDENTITY_CONFLICT")

            if identity.account_currency != state.account_currency:
                raise TradingGuardStoreError("PAPER_CURRENCY_CONFLICT")

            if not 1 <= row[5] <= state.revision:
                raise TradingGuardStoreError("PAPER_REVISION_CONFLICT")

            if sha256(row[7].encode("utf-8")).hexdigest() != row[8]:
                raise TradingGuardStoreError("PAPER_DIGEST_INVALID")

            payload = json.loads(row[7])

            if not isinstance(payload, dict) or not payload:
                raise TradingGuardStoreError("PAPER_PAYLOAD_INVALID")

            canonical = json.dumps(
                payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            )

            if canonical != row[7]:
                raise TradingGuardStoreError("PAPER_PAYLOAD_NONCANONICAL")

            opened_at = datetime.fromisoformat(row[6])

            if opened_at.utcoffset() is None:
                raise TradingGuardStoreError("PAPER_TIME_INVALID")

            result = {
                "identity": identity,
                "opening_revision": row[5],
                "opened_at": opened_at,
                "payload": payload,
                "payload_digest": row[8],
            }

            if db.execute("PRAGMA user_version").fetchone()[0] == 5:
                saved, _, _, _, _, _ = self._paper_protection_history(
                    db, identity,
                )
                result["dynamic_protection"] = saved

            return result


    @staticmethod
    def _history(db, account_scope_id, server_id):

        scope = (account_scope_id, server_id)

        rows = db.execute(
            """SELECT revision, payload
               FROM guard_states
               WHERE account_scope_id = ?
                 AND server_id = ?
               ORDER BY revision""",
            scope,
        ).fetchall()

        previous = None

        for expected, (revision, payload) in enumerate(
            rows, start=1
        ):
            state = _decode(payload)

            if (
                revision != expected
                or state.revision != revision
                or state.account_scope_id != account_scope_id
                or state.server_id != server_id
            ):
                raise TradingGuardStoreError(
                    "STATE_HISTORY_INVALID"
                )

            close_row = db.execute(
                """SELECT trade_id, payload
                   FROM guard_close_events
                   WHERE account_scope_id = ?
                     AND server_id = ?
                     AND revision = ?""",
                (*scope, revision),
            ).fetchone()

            rollover_row = db.execute(
                """SELECT balance_day, payload
                   FROM guard_rollover_events
                   WHERE account_scope_id = ?
                     AND server_id = ?
                     AND revision = ?""",
                (*scope, revision),
            ).fetchone()

            if previous is None:

                if (
                    close_row is not None
                    or rollover_row is not None
                ):
                    raise TradingGuardStoreError(
                        "INITIAL_STATE_EVENT_FORBIDDEN"
                    )

            else:

                TradingGuardStateStore._check_transition(
                    previous,
                    state,
                )

                if (
                    close_row is not None
                    and rollover_row is not None
                ):
                    raise TradingGuardStoreError(
                        "MULTIPLE_STATE_EVENTS"
                    )

                if (
                    close_row is None
                    and rollover_row is None
                ):
                    raise TradingGuardStoreError(
                        "STATE_EVENT_MISSING"
                    )

                if close_row is not None:

                    TradingGuardStateStore._verify_close_event(
                        previous,
                        state,
                        close_row,
                    )

                else:

                    TradingGuardStateStore._verify_rollover_event(
                        previous,
                        state,
                        rollover_row,
                    )

            previous = state

        for table, reason in (
            (
                "guard_close_events",
                "ORPHAN_CLOSE_EVENT",
            ),
            (
                "guard_rollover_events",
                "ORPHAN_ROLLOVER_EVENT",
            ),
        ):

            orphan = db.execute(
                f"""SELECT 1
                    FROM {table} AS e
                    LEFT JOIN guard_states AS s
                      ON s.account_scope_id = e.account_scope_id
                     AND s.server_id = e.server_id
                     AND s.revision = e.revision
                    WHERE e.account_scope_id = ?
                      AND e.server_id = ?
                      AND s.revision IS NULL
                    LIMIT 1""",
                scope,
            ).fetchone()

            if orphan is not None:
                raise TradingGuardStoreError(reason)

        return previous

    @staticmethod
    def _encode_rollover_event(event):

        from Core.trading_guard_rollover import (
            DailyRolloverEvent,
        )

        if not isinstance(event, DailyRolloverEvent):
            raise TradingGuardStoreError(
                "ROLLOVER_EVENT_INVALID"
            )

        return json.dumps(
            {
                "account_scope_id": event.account_scope_id,
                "server_id": event.server_id,
                "account_currency": event.account_currency,
                "previous_revision": event.previous_revision,
                "balance_day": event.balance_day.isoformat(),
                "midnight_balance": str(event.midnight_balance),
                "boundary_at": event.boundary_at.astimezone(
                    timezone.utc
                ).isoformat(),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )

    @staticmethod
    def _verify_rollover_event(
        previous,
        state,
        event_row,
    ):

        from Core.trading_guard_rollover import (
            DailyRolloverEvent,
            apply_daily_rollover,
        )

        balance_day, payload = event_row

        try:

            data = json.loads(payload)

            data["balance_day"] = date.fromisoformat(
                data["balance_day"]
            )

            data["midnight_balance"] = Decimal(
                data["midnight_balance"]
            )

            data["boundary_at"] = datetime.fromisoformat(
                data["boundary_at"]
            )

            event = DailyRolloverEvent(**data)

            if (
                event.balance_day.isoformat() != balance_day
                or event.balance_day != state.balance_day
                or event.account_scope_id != state.account_scope_id
                or event.server_id != state.server_id
                or event.account_currency != state.account_currency
            ):
                raise TradingGuardStoreError(
                    "ROLLOVER_EVENT_IDENTITY_CONFLICT"
                )

            canonical = (
                TradingGuardStateStore._encode_rollover_event(
                    event
                )
            )

            if canonical != payload:
                raise TradingGuardStoreError(
                    "NONCANONICAL_ROLLOVER_EVENT"
                )

            calculated = apply_daily_rollover(
                previous,
                event,
            )

            if _encode(calculated) != _encode(state):
                raise TradingGuardStoreError(
                    "ROLLOVER_EVENT_STATE_CONFLICT"
                )

        except TradingGuardStoreError:
            raise

        except Exception as exc:
            raise TradingGuardStoreError(
                "ROLLOVER_EVENT_HISTORY_INVALID"
            ) from exc


    @staticmethod
    def _verify_close_event(previous, state, event_row):
        from Core.trading_guard_accounting import (
            ClosedTradeRiskEvent,
            apply_closed_trade,
        )

        trade_id, payload = event_row

        try:
            data = json.loads(payload)

            data["net_pnl"] = Decimal(
                data["net_pnl"]
            )

            data["closed_at"] = datetime.fromisoformat(
                data["closed_at"]
            )

            event = ClosedTradeRiskEvent(**data)

            if (
                event.trade_id != trade_id
                or event.account_scope_id
                != state.account_scope_id
                or event.server_id != state.server_id
                or event.account_currency
                != state.account_currency
            ):
                raise TradingGuardStoreError(
                    "CLOSE_EVENT_IDENTITY_CONFLICT"
                )

            canonical = json.dumps(
                {
                    "account_scope_id": event.account_scope_id,
                    "server_id": event.server_id,
                    "account_currency": event.account_currency,
                    "trade_id": event.trade_id,
                    "net_pnl": str(event.net_pnl),
                    "closed_at": event.closed_at.astimezone(
                        timezone.utc
                    ).isoformat(),
                },
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            )

            if canonical != payload:
                raise TradingGuardStoreError(
                    "NONCANONICAL_CLOSE_EVENT"
                )

            calculated = apply_closed_trade(
                previous,
                event,
            )

            if _encode(calculated) != _encode(state):
                raise TradingGuardStoreError(
                    "CLOSE_EVENT_STATE_CONFLICT"
                )

        except TradingGuardStoreError:
            raise

        except Exception as exc:
            raise TradingGuardStoreError(
                "CLOSE_EVENT_HISTORY_INVALID"
            ) from exc

    @staticmethod
    def _check_transition(previous, state):
        if state.revision != previous.revision + 1:
            raise TradingGuardStoreError(
                "STATE_REVISION_INVALID"
            )

        if state.account_currency != previous.account_currency:
            raise TradingGuardStoreError(
                "ACCOUNT_CURRENCY_MISMATCH"
            )

        if (
            state.observed_at.astimezone(timezone.utc)
            <= previous.observed_at.astimezone(timezone.utc)
        ):
            raise TradingGuardStoreError(
                "STATE_TIME_NOT_INCREASING"
            )

        if state.balance_day < previous.balance_day:
            raise TradingGuardStoreError(
                "STATE_DAY_REGRESSION"
            )

        if (
            state.balance_day == previous.balance_day
            and state.day_start_balance
            != previous.day_start_balance
        ):
            raise TradingGuardStoreError(
                "DAY_START_BALANCE_CHANGED"
            )

    def append(self, state):
        payload = _encode(state)

        with self._transaction(write=True) as db:
            previous = self._history(
                db,
                state.account_scope_id,
                state.server_id,
            )

            if previous is None:
                if state.revision != 1:
                    raise TradingGuardStoreError(
                        "INITIAL_REVISION_INVALID"
                    )

            else:
                self._check_transition(previous, state)

                raise TradingGuardStoreError(
                    "DIRECT_STATE_UPDATE_FORBIDDEN"
                )

            db.execute(
                """INSERT INTO guard_states
                   VALUES (?, ?, ?, ?)""",
                (
                    state.account_scope_id,
                    state.server_id,
                    state.revision,
                    payload,
                ),
            )

    def load_latest(self, *, account_scope_id, server_id):
        with self._transaction() as db:
            state = self._history(
                db,
                account_scope_id,
                server_id,
            )

            if state is None:
                raise TradingGuardStoreError(
                    "RISK_STATE_UNAVAILABLE"
                )

            return state


    def verify_paper_history(self, *, account_scope_id, server_id):
        from hashlib import sha256
        from zoneinfo import ZoneInfo
        from Core.paper_position_identity import PaperPositionIdentity

        scope = (account_scope_id, server_id)

        def canonical(data):
            return json.dumps(
                data, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            )

        def digest(value):
            return sha256(value.encode("utf-8")).hexdigest()

        with self._transaction() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (4, 5):
                raise TradingGuardStoreError("PAPER_SCHEMA_REQUIRED")

            state = self._history(db, *scope)

            if state is None:
                raise TradingGuardStoreError("RISK_STATE_UNAVAILABLE")

            openings = db.execute(
                "SELECT * FROM paper_openings "
                "WHERE account_scope_id=? AND server_id=?",
                scope,
            ).fetchall()

            closures = db.execute(
                "SELECT * FROM paper_closures "
                "WHERE account_scope_id=? AND server_id=?",
                scope,
            ).fetchall()

            events = db.execute(
                "SELECT trade_id, revision, payload "
                "FROM guard_close_events "
                "WHERE account_scope_id=? AND server_id=?",
                scope,
            ).fetchall()

            opening_map = {row[2]: row for row in openings}
            closure_map = {row[2]: row for row in closures}
            event_map = {row[0]: row for row in events}

            matched_events = set()
            active = []
            intervals = []

            for opening in openings:
                identity = PaperPositionIdentity(
                    account_scope_id=opening[0],
                    server_id=opening[1],
                    position_id=opening[2],
                    account_currency=opening[3],
                )

                if (
                    identity.trade_id != opening[4]
                    or identity.account_currency != state.account_currency
                ):
                    raise TradingGuardStoreError("PAPER_IDENTITY_CONFLICT")

                payload = json.loads(opening[7])

                if (
                    not isinstance(payload, dict)
                    or not payload
                    or canonical(payload) != opening[7]
                    or digest(opening[7]) != opening[8]
                ):
                    raise TradingGuardStoreError("PAPER_OPENING_INVALID")

                opened_at = datetime.fromisoformat(opening[6])

                if (
                    opened_at.utcoffset() is None
                    or opened_at.astimezone(timezone.utc).isoformat() != opening[6]
                ):
                    raise TradingGuardStoreError("PAPER_OPENING_TIME_INVALID")

                revision = db.execute(
                    "SELECT payload FROM guard_states "
                    "WHERE account_scope_id=? AND server_id=? "
                    "AND revision=?",
                    (*scope, opening[5]),
                ).fetchone()

                if revision is None:
                    raise TradingGuardStoreError("PAPER_OPENING_STATE_MISSING")

                opening_state = _decode(revision[0])

                if (
                    opened_at < opening_state.observed_at
                    or opened_at.astimezone(
                        ZoneInfo("Europe/Prague")
                    ).date() != opening_state.balance_day
                ):
                    raise TradingGuardStoreError("PAPER_OPENING_STATE_CONFLICT")

                closure = closure_map.get(identity.position_id)

                if closure is None:
                    active.append(identity)
                    intervals.append((opened_at, None))
                    continue

                event = event_map.get(identity.trade_id)

                if event is None or event[1] != closure[3]:
                    raise TradingGuardStoreError("PAPER_CLOSE_EVENT_MISSING")

                closed_at = datetime.fromisoformat(closure[4])

                if (
                    closed_at.utcoffset() is None
                    or closed_at.astimezone(timezone.utc).isoformat() != closure[4]
                    or closed_at <= opened_at
                    or closure[3] <= opening[5]
                ):
                    raise TradingGuardStoreError("PAPER_CLOSE_TIME_CONFLICT")

                pnl = Decimal(closure[5])

                if not pnl.is_finite():
                    raise TradingGuardStoreError("PAPER_PNL_INVALID")

                expected = {
                    "trade_id": identity.trade_id,
                    "opening_digest": opening[8],
                    "account_currency": identity.account_currency,
                    "net_pnl": closure[5],
                    "closed_at": closure[4],
                    "accounting_revision": closure[3],
                }

                if (
                    canonical(expected) != closure[6]
                    or digest(closure[6]) != closure[7]
                ):
                    raise TradingGuardStoreError("PAPER_CLOSE_PAYLOAD_CONFLICT")

                event_payload = json.loads(event[2])

                if (
                    event_payload["net_pnl"] != closure[5]
                    or event_payload["closed_at"] != closure[4]
                    or event_payload["account_currency"] != identity.account_currency
                ):
                    raise TradingGuardStoreError("PAPER_ACCOUNTING_CONFLICT")

                matched_events.add(identity.trade_id)
                intervals.append((opened_at, closed_at))

            if set(closure_map) - set(opening_map):
                raise TradingGuardStoreError("ORPHAN_PAPER_CLOSURE")

            if matched_events != set(event_map):
                raise TradingGuardStoreError("ORPHAN_PAPER_ACCOUNTING")

            if len(active) > 1:
                raise TradingGuardStoreError("MULTIPLE_PAPER_POSITIONS")

            intervals.sort(key=lambda item: item[0])

            for previous, current in zip(intervals, intervals[1:]):
                if previous[1] is None or current[0] < previous[1]:
                    raise TradingGuardStoreError("PAPER_POSITION_OVERLAP")

            if db.execute("PRAGMA user_version").fetchone()[0] == 5:
                from Core.paper_position_identity import PaperPositionIdentity

                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise TradingGuardStoreError(
                        "PAPER_PROTECTION_ORPHAN"
                    )

                protection_rows = db.execute(
                    "SELECT position_id, account_currency "
                    "FROM paper_openings "
                    "WHERE account_scope_id=? AND server_id=? "
                    "ORDER BY position_id",
                    (account_scope_id, server_id),
                ).fetchall()

                protection_snapshot = []

                for position_id, currency in protection_rows:
                    identity = PaperPositionIdentity(
                        account_scope_id=account_scope_id,
                        server_id=server_id,
                        position_id=position_id,
                        account_currency=currency,
                    )

                    saved, _, _, _, _, _ = (
                        self._paper_protection_history(db, identity)
                    )

                    protection_snapshot.append((
                        position_id,
                        saved["sequence"],
                        saved["payload_digest"],
                    ))

                protection_snapshot = tuple(protection_snapshot)
            else:
                protection_snapshot = ()

            return {
                "accounting_state": state,
                "opening_count": len(openings),
                "closure_count": len(closures),
                "active_identity": active[0] if active else None,
                "protection_snapshot": protection_snapshot,
                "status": "PAPER_HISTORY_VERIFIED",
            }

    def register_paper_close(
        self, *, identity, event,
        expected_protection_digest=None,
    ):
        from hashlib import sha256
        from Core.paper_position_identity import PaperPositionIdentity
        from Core.trading_guard_accounting import ClosedTradeRiskEvent

        if not isinstance(identity, PaperPositionIdentity):
            raise TradingGuardStoreError("PAPER_IDENTITY_INVALID")

        if not isinstance(event, ClosedTradeRiskEvent):
            raise TradingGuardStoreError("PAPER_CLOSE_INVALID")

        scope = (identity.account_scope_id, identity.server_id)

        if (
            (event.account_scope_id, event.server_id) != scope
            or event.account_currency != identity.account_currency
            or event.trade_id != identity.trade_id
        ):
            raise TradingGuardStoreError("PAPER_CLOSE_IDENTITY_CONFLICT")

        closed_at = event.closed_at.astimezone(timezone.utc)

        with self._transaction(write=True) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (4, 5):
                raise TradingGuardStoreError("PAPER_SCHEMA_REQUIRED")

            opening = db.execute(
                "SELECT * FROM paper_openings "
                "WHERE account_scope_id=? AND server_id=? "
                "AND position_id=?",
                (*scope, identity.position_id),
            ).fetchone()

            if opening is None:
                raise TradingGuardStoreError("PAPER_OPENING_MISSING")

            if opening[3] != identity.account_currency or opening[4] != identity.trade_id:
                raise TradingGuardStoreError("PAPER_OPENING_IDENTITY_CONFLICT")

            if sha256(opening[7].encode("utf-8")).hexdigest() != opening[8]:
                raise TradingGuardStoreError("PAPER_OPENING_DIGEST_INVALID")

            opened_at = datetime.fromisoformat(opening[6])

            if opened_at.utcoffset() is None or closed_at <= opened_at:
                raise TradingGuardStoreError("PAPER_CLOSE_TIME_INVALID")

            existing = db.execute(
                "SELECT * FROM paper_closures "
                "WHERE account_scope_id=? AND server_id=? "
                "AND position_id=?",
                (*scope, identity.position_id),
            ).fetchone()

            prior_event = db.execute(
                "SELECT revision FROM guard_close_events "
                "WHERE account_scope_id=? AND server_id=? AND trade_id=?",
                (*scope, identity.trade_id),
            ).fetchone()

            if (existing is None) != (prior_event is None):
                raise TradingGuardStoreError("PAPER_ACCOUNTING_CONFLICT")

            if db.execute("PRAGMA user_version").fetchone()[0] == 5:
                protection, _, _, _, _, _ = (
                    self._paper_protection_history(db, identity)
                )

                if expected_protection_digest != protection["payload_digest"]:
                    raise TradingGuardStoreError(
                        "PAPER_CLOSE_PROTECTION_CONFLICT"
                    )

                if closed_at <= protection["evaluated_at"]:
                    raise TradingGuardStoreError(
                        "PAPER_CLOSE_PROTECTION_TIME_CONFLICT"
                    )

            updated = self._register_closed_trade_in_transaction(db, event)

            if updated.revision <= opening[5]:
                raise TradingGuardStoreError("PAPER_CLOSE_REVISION_INVALID")

            payload = json.dumps(
                {
                    "trade_id": identity.trade_id,
                    "opening_digest": opening[8],
                    "account_currency": identity.account_currency,
                    "net_pnl": str(event.net_pnl),
                    "closed_at": closed_at.isoformat(),
                    "accounting_revision": updated.revision,
                },
                sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, allow_nan=False,
            )

            digest = sha256(payload.encode("utf-8")).hexdigest()

            record = (
                *scope, identity.position_id,
                updated.revision, closed_at.isoformat(),
                str(event.net_pnl), payload, digest,
            )

            if existing is not None:
                if existing != record:
                    raise TradingGuardStoreError("PAPER_CLOSE_CONFLICT")
                return updated

            db.execute(
                "INSERT INTO paper_closures VALUES (?,?,?,?,?,?,?,?)",
                record,
            )

            return updated


    def register_closed_trade(self, event):
        with self._transaction(write=True) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] in (4, 5):
                raise TradingGuardStoreError(
                    "V4_PAPER_CLOSE_REQUIRED"
                )
            return self._register_closed_trade_in_transaction(
                db, event
            )


    def _register_closed_trade_in_transaction(self, db, event):
        """Atomically record a close event and its risk state.

        Exact replay returns the original resulting state.
        Conflicting replay fails closed.
        No operational authorization is granted.
        """

        from Core.trading_guard_accounting import (
            ClosedTradeRiskEvent,
            apply_closed_trade,
        )

        if not isinstance(event, ClosedTradeRiskEvent):
            raise TradingGuardStoreError(
                "TRADE_EVENT_INVALID"
            )

        payload = json.dumps(
            {
                "account_scope_id": event.account_scope_id,
                "server_id": event.server_id,
                "account_currency": event.account_currency,
                "trade_id": event.trade_id,
                "net_pnl": str(event.net_pnl),
                "closed_at": event.closed_at.astimezone(
                    timezone.utc
                ).isoformat(),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )

        scope = (
            event.account_scope_id,
            event.server_id,
        )


        previous = self._history(db, *scope)

        if previous is None:
            raise TradingGuardStoreError(
                "RISK_STATE_UNAVAILABLE"
            )

        existing = db.execute(
            """SELECT revision, payload
               FROM guard_close_events
               WHERE account_scope_id = ?
                 AND server_id = ?
                 AND trade_id = ?""",
            (*scope, event.trade_id),
        ).fetchone()

        if existing is not None:
            revision, saved_payload = existing

            if saved_payload != payload:
                raise TradingGuardStoreError(
                    "TRADE_EVENT_CONFLICT"
                )

            row = db.execute(
                """SELECT payload
                   FROM guard_states
                   WHERE account_scope_id = ?
                     AND server_id = ?
                     AND revision = ?""",
                (*scope, revision),
            ).fetchone()

            if row is None:
                raise TradingGuardStoreError(
                    "TRADE_EVENT_STATE_MISSING"
                )

            before = db.execute(
                """SELECT payload
                   FROM guard_states
                   WHERE account_scope_id = ?
                     AND server_id = ?
                     AND revision = ?""",
                (*scope, revision - 1),
            ).fetchone()

            if before is None:
                raise TradingGuardStoreError(
                    "TRADE_EVENT_PREVIOUS_STATE_MISSING"
                )

            calculated = apply_closed_trade(
                _decode(before[0]),
                event,
            )

            if _encode(calculated) != row[0]:
                raise TradingGuardStoreError(
                    "TRADE_EVENT_STATE_CONFLICT"
                )

            return _decode(row[0])

        updated = apply_closed_trade(
            previous,
            event,
        )

        self._check_transition(previous, updated)

        db.execute(
            """INSERT INTO guard_states
               VALUES (?, ?, ?, ?)""",
            (
                *scope,
                updated.revision,
                _encode(updated),
            ),
        )

        db.execute(
            """INSERT INTO guard_close_events
               VALUES (?, ?, ?, ?, ?)""",
            (
                *scope,
                event.trade_id,
                updated.revision,
                payload,
            ),
        )

        return updated


    def register_daily_rollover(self, event):
        """Atomically record a reconciled daily rollover.

        Exact replay returns the original resulting state.
        Conflicting replay fails closed.
        No operational authorization is granted.
        """

        from Core.trading_guard_rollover import (
            DailyRolloverEvent,
            apply_daily_rollover,
        )

        if not isinstance(event, DailyRolloverEvent):
            raise TradingGuardStoreError(
                "ROLLOVER_EVENT_INVALID"
            )

        payload = self._encode_rollover_event(event)

        scope = (
            event.account_scope_id,
            event.server_id,
        )

        balance_day = event.balance_day.isoformat()

        with self._transaction(write=True) as db:

            previous = self._history(
                db,
                *scope,
            )

            if previous is None:
                raise TradingGuardStoreError(
                    "RISK_STATE_UNAVAILABLE"
                )

            existing = db.execute(
                """SELECT revision, payload
                   FROM guard_rollover_events
                   WHERE account_scope_id = ?
                     AND server_id = ?
                     AND balance_day = ?""",
                (*scope, balance_day),
            ).fetchone()

            if existing is not None:

                revision, saved_payload = existing

                if saved_payload != payload:
                    raise TradingGuardStoreError(
                        "ROLLOVER_EVENT_CONFLICT"
                    )

                row = db.execute(
                    """SELECT payload
                       FROM guard_states
                       WHERE account_scope_id = ?
                         AND server_id = ?
                         AND revision = ?""",
                    (*scope, revision),
                ).fetchone()

                if row is None:
                    raise TradingGuardStoreError(
                        "ROLLOVER_EVENT_STATE_MISSING"
                    )

                before = db.execute(
                    """SELECT payload
                       FROM guard_states
                       WHERE account_scope_id = ?
                         AND server_id = ?
                         AND revision = ?""",
                    (*scope, revision - 1),
                ).fetchone()

                if before is None:
                    raise TradingGuardStoreError(
                        "ROLLOVER_PREVIOUS_STATE_MISSING"
                    )

                original = _decode(row[0])

                self._verify_rollover_event(
                    _decode(before[0]),
                    original,
                    (balance_day, saved_payload),
                )

                return original

            updated = apply_daily_rollover(
                previous,
                event,
            )

            self._check_transition(
                previous,
                updated,
            )

            db.execute(
                """INSERT INTO guard_states
                   VALUES (?, ?, ?, ?)""",
                (
                    *scope,
                    updated.revision,
                    _encode(updated),
                ),
            )

            db.execute(
                """INSERT INTO guard_rollover_events
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    *scope,
                    balance_day,
                    updated.revision,
                    payload,
                ),
            )

            verified = self._history(
                db,
                *scope,
            )

            if (
                verified is None
                or _encode(verified) != _encode(updated)
            ):
                raise TradingGuardStoreError(
                    "ROLLOVER_POST_WRITE_VERIFICATION_FAILED"
                )

            return updated
