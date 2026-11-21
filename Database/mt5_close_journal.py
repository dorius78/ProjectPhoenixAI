"""Isolated, offline SQLite repository for the future MT5 close journal.

This module deliberately has no dependency on the live trading path. Database
files are accepted only under the OS temporary directory and outside this
repository; a caller-supplied connection is checked using the same rule.
Nothing in this module connects to MT5 or treats synthetic amounts as realized
broker PnL.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any
from uuid import UUID
from uuid import uuid4


SCHEMA_VERSION = 10
RECORD_SCHEMA_VERSION = 9
LEGACY_SCHEMA_VERSION = 9
_TABLES = {
    "mt5_close_workflows",
    "mt5_close_events",
    "mt5_close_deals",
    "accounting_events",
}
_LEGACY_TABLES = {
    "trades",
    "runtime_positions",
    "runtime_position_state",
    "strategy_learning_events",
    "strategy_discovery_events",
}
_EVENT_TYPES = {
    "INTENT_DURABLE",
    "DISPATCHING",
    "SUBMISSION_UNKNOWN",
    "BROKER_ACKNOWLEDGED",
    "RECONCILIATION_REQUIRED",
    "PARTIALLY_CLOSED",
    "BROKER_CLOSED_VERIFIED",
    "ACCOUNTING_READY",
    "MANUAL_REVIEW_REQUIRED",
}
_TRANSITIONS = {
    "OPEN": {"INTENT_DURABLE", "RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"},
    "INTENT_DURABLE": {"DISPATCHING", "RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"},
    "DISPATCHING": {"SUBMISSION_UNKNOWN", "BROKER_ACKNOWLEDGED", "RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"},
    "SUBMISSION_UNKNOWN": {"RECONCILIATION_REQUIRED", "PARTIALLY_CLOSED", "BROKER_CLOSED_VERIFIED", "MANUAL_REVIEW_REQUIRED"},
    "BROKER_ACKNOWLEDGED": {"RECONCILIATION_REQUIRED", "PARTIALLY_CLOSED", "BROKER_CLOSED_VERIFIED", "MANUAL_REVIEW_REQUIRED"},
    "RECONCILIATION_REQUIRED": {"PARTIALLY_CLOSED", "BROKER_CLOSED_VERIFIED", "MANUAL_REVIEW_REQUIRED"},
    "PARTIALLY_CLOSED": {"INTENT_DURABLE", "RECONCILIATION_REQUIRED", "BROKER_CLOSED_VERIFIED", "MANUAL_REVIEW_REQUIRED"},
    "BROKER_CLOSED_VERIFIED": {"ACCOUNTING_READY", "MANUAL_REVIEW_REQUIRED"},
    "ACCOUNTING_READY": {"MANUAL_REVIEW_REQUIRED"},
    "MANUAL_REVIEW_REQUIRED": {"RECONCILIATION_REQUIRED"},
}
_V10_WORKFLOW_TRANSITIONS = {
    "OPEN": {"INTENT_DURABLE", "MANUAL_REVIEW_REQUIRED"},
    "INTENT_DURABLE": {"DISPATCHING", "MANUAL_REVIEW_REQUIRED"},
    "DISPATCHING": {"SUBMISSION_UNKNOWN", "BROKER_ACKNOWLEDGED", "MANUAL_REVIEW_REQUIRED"},
    "SUBMISSION_UNKNOWN": {"RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"},
    "BROKER_ACKNOWLEDGED": {"RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"},
    "RECONCILIATION_REQUIRED": {"MANUAL_REVIEW_REQUIRED"},
    "PARTIALLY_CLOSED": {"MANUAL_REVIEW_REQUIRED"},
    "BROKER_CLOSED_VERIFIED": {"MANUAL_REVIEW_REQUIRED"},
    "MANUAL_REVIEW_REQUIRED": set(),
}
_V10_ACCOUNTING_STATES = {"NOT_READY", "READY", "COMMITTED"}
_V10_ECONOMIC_STATES = {"NOT_VALIDATED", "VALIDATED"}
_PAYLOAD_KEYS = {
    "reason_code",
    "broker_retcode",
    "evidence_type",
    "reconciliation_status",
    "source_ref",
    "source_hash",
    "operator_ref",
}
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_DECIMAL_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]*[1-9])?$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_TIMEZONE_RE = re.compile(r"^[A-Za-z_+-]+(?:/[A-Za-z0-9_+-]+)*$")


class JournalError(ValueError):
    """Base error for invalid or unsafe journal operations."""


class UnsafeJournalDatabaseError(JournalError):
    """Raised when the supplied SQLite target is not demonstrably isolated."""


class JournalConflictError(JournalError):
    """Raised when an idempotency identity is reused with different content."""


class JournalStateError(JournalError):
    """Raised for illegal journal state transitions or inconsistent identities."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_token(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _SAFE_TOKEN.fullmatch(value):
        raise JournalError(f"{name} must be a non-empty, non-sensitive token")
    return value


def _scope(value: Any) -> str:
    if not isinstance(value, str):
        raise JournalError("account_scope_id must be an opaque UUID")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError, TypeError) as error:
        raise JournalError("account_scope_id must be an opaque UUID") from error
    if str(parsed) != value or parsed.int == 0:
        raise JournalError("account_scope_id must be a canonical non-zero UUID")
    return str(parsed)


def _positive_mt5_id(value: Any, name: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if isinstance(value, bool):
        raise JournalError(f"{name} must be a positive integer identifier")
    text = str(value)
    if not re.fullmatch(r"[1-9][0-9]*", text):
        raise JournalError(f"{name} must be a positive integer identifier")
    return text


def _decimal(value: Any, name: str, *, optional: bool = False, positive: bool = False) -> str | None:
    if value is None and optional:
        return None
    if isinstance(value, float) or isinstance(value, bool):
        raise JournalError(f"{name} must be supplied as a canonical decimal string or Decimal")
    try:
        number = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise JournalError(f"{name} is not a valid decimal") from error
    if not number.is_finite() or (positive and number <= 0):
        raise JournalError(f"{name} must be finite" + (" and positive" if positive else ""))
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in {"-0", ""}:
        text = "0"
    if not _DECIMAL_RE.fullmatch(text):
        raise JournalError(f"{name} is not a canonical decimal")
    if isinstance(value, str) and value != text:
        raise JournalError(f"{name} must use canonical decimal notation")
    return text


def _utc_timestamp(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise JournalError(f"{name} must be an ISO-8601 UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError as error:
        raise JournalError(f"{name} must be an ISO-8601 UTC timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise JournalError(f"{name} must include an explicit UTC offset")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _payload(value: Any) -> str:
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - _PAYLOAD_KEYS:
        raise JournalError("payload contains unsupported fields")
    safe = {}
    for key, item in value.items():
        if isinstance(item, bool) or item is None:
            safe[key] = item
        elif isinstance(item, int):
            safe[key] = item
        elif isinstance(item, str) and _SAFE_TOKEN.fullmatch(item):
            safe[key] = item
        else:
            raise JournalError("payload values must be short allowlisted scalar tokens")
    return _canonical_json(safe)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class MT5CloseJournal:
    """SQLite close journal; mutating APIs are isolated from Live integration."""

    def __init__(self, database_path: str | os.PathLike | None = None, *, connection: sqlite3.Connection | None = None):
        if (database_path is None) == (connection is None):
            raise JournalError("provide exactly one explicit temporary database path or SQLite connection")
        self._owns_connection = connection is None
        if connection is None:
            raw_path = os.fspath(database_path)
            if raw_path == ":memory:":
                connection = sqlite3.connect(":memory:", isolation_level=None)
            else:
                path = Path(raw_path).expanduser().resolve()
                temp_root = Path(tempfile.gettempdir()).resolve()
                if not _is_under(path, temp_root) or _is_under(path, _project_root()):
                    raise UnsafeJournalDatabaseError("journal file must be under the OS temporary directory and outside the project")
                if path.name.casefold() in {"phoenix_live.db", "phoenix_backtest_h4.db"}:
                    raise UnsafeJournalDatabaseError("operational Phoenix database filenames are forbidden")
                path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(str(path), isolation_level=None)
        self.connection = connection
        if not isinstance(self.connection, sqlite3.Connection):
            raise JournalError("connection must be sqlite3.Connection")
        self._original_row_factory = self.connection.row_factory
        self._original_foreign_keys = self.connection.execute("PRAGMA foreign_keys").fetchone()[0]
        self.connection.row_factory = sqlite3.Row
        try:
            self._verify_connection_isolated()
            if not self.connection.in_transaction:
                self.connection.execute("PRAGMA foreign_keys = ON")
            if self.connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise UnsafeJournalDatabaseError("SQLite foreign key enforcement could not be enabled")
            self._initialize_schema()
        except Exception:
            self.close()
            raise

    def _verify_connection_isolated(self) -> None:
        databases = self.connection.execute("PRAGMA database_list").fetchall()
        named = [row[2] for row in databases if row[1] != "temp"]
        if len(named) != 1:
            raise UnsafeJournalDatabaseError("attached SQLite databases are not accepted")
        filename = named[0]
        if not filename:  # explicit :memory: connection
            return
        path = Path(filename).resolve()
        if not _is_under(path, Path(tempfile.gettempdir()).resolve()) or _is_under(path, _project_root()):
            raise UnsafeJournalDatabaseError("SQLite connection must target a temporary file or memory database")
        if path.name.casefold() in {"phoenix_live.db", "phoenix_backtest_h4.db"}:
            raise UnsafeJournalDatabaseError("operational Phoenix database filenames are forbidden")

    @contextmanager
    def _transaction(self):
        savepoint = "phoenix_v9_" + uuid4().hex
        nested = self.connection.in_transaction
        if nested:
            self.connection.execute(f"SAVEPOINT {savepoint}")
        else:
            self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            if nested:
                self.connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            else:
                self.connection.rollback()
            raise
        else:
            try:
                if nested:
                    self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                else:
                    self.connection.commit()
            except Exception:
                if self.connection.in_transaction:
                    if nested:
                        self.connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                        self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                    else:
                        self.connection.rollback()
                raise

    def _initialize_schema(self) -> None:
        if self.connection.in_transaction:
            raise UnsafeJournalDatabaseError("initialize the journal only on a connection without an open transaction")
        user_version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if user_version not in (0, 8, LEGACY_SCHEMA_VERSION, SCHEMA_VERSION):
            raise UnsafeJournalDatabaseError(f"unsupported SQLite user_version {user_version}")
        existing = {
            row[0]
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if existing - (_LEGACY_TABLES | _TABLES):
            raise UnsafeJournalDatabaseError("database contains tables outside the recognized Phoenix/V9/V10 schema")
        if "trades" in existing:
            legacy_columns = {row[1] for row in self.connection.execute("PRAGMA table_info(trades)")}
            if "trade_id" not in legacy_columns:
                raise UnsafeJournalDatabaseError("legacy trades table is not at the supported V8 shape")
        present_v9 = existing & _TABLES
        if present_v9 and present_v9 != _TABLES:
            raise UnsafeJournalDatabaseError("partial V9/V10 schema detected; refusing to continue migration")
        if user_version == SCHEMA_VERSION:
            if present_v9 != _TABLES:
                raise UnsafeJournalDatabaseError("SQLite user_version and V10 table set disagree")
            self._verify_schema_v10()
            return
        if user_version == LEGACY_SCHEMA_VERSION:
            if present_v9 != _TABLES:
                raise UnsafeJournalDatabaseError("SQLite user_version and V9 table set disagree")
            self._verify_schema_v9()
            self._migrate_v9_to_v10()
            self._verify_schema_v10()
            return
        if present_v9:
            raise UnsafeJournalDatabaseError("journal tables exist without a supported V9/V10 schema version")

        if user_version not in (0, 8):
            raise UnsafeJournalDatabaseError("unsupported pre-journal schema version")
        if user_version == 8 and "trades" not in existing:
            raise UnsafeJournalDatabaseError("V8 user_version is set but the legacy trades table is absent")
        if not present_v9:
            reserved_names = {
                "idx_mt5_close_workflows_state", "idx_mt5_close_events_close_seq",
                "idx_mt5_close_deals_close_time", "idx_accounting_events_close_time",
                *(f"{table}_{suffix}" for table in ("mt5_close_events", "mt5_close_deals", "accounting_events")
                  for suffix in ("no_update", "no_delete", "no_replace")),
            }
            collisions = self.connection.execute(
                "SELECT name FROM sqlite_master WHERE name IN ({})".format(
                    ",".join("?" for _ in reserved_names)
                ), tuple(reserved_names),
            ).fetchall()
            if collisions:
                raise UnsafeJournalDatabaseError("reserved V9/V10 SQLite object name already exists")

        script = "BEGIN IMMEDIATE;\n" + """
                CREATE TABLE IF NOT EXISTS mt5_close_workflows (
                    close_id TEXT PRIMARY KEY,
                    schema_version INTEGER NOT NULL CHECK (schema_version = 9),
                    account_scope_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    position_identifier TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    broker_symbol TEXT NOT NULL,
                    magic INTEGER,
                    position_ticket TEXT,
                    opening_order_ticket TEXT,
                    opening_deal_ticket TEXT,
                    initial_volume TEXT NOT NULL,
                    closed_volume TEXT NOT NULL,
                    remaining_volume TEXT NOT NULL,
                    workflow_state TEXT NOT NULL CHECK (workflow_state IN (
                        'OPEN','INTENT_DURABLE','DISPATCHING','SUBMISSION_UNKNOWN',
                        'BROKER_ACKNOWLEDGED','RECONCILIATION_REQUIRED','PARTIALLY_CLOSED',
                        'BROKER_CLOSED_VERIFIED','ACCOUNTING_READY','ACCOUNTED','MANUAL_REVIEW_REQUIRED'
                    )),
                    accounting_state TEXT NOT NULL DEFAULT 'PENDING'
                        CHECK (accounting_state IN ('PENDING','ACCOUNTED','ACCOUNTING_UNCERTAIN')),
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL,
                    UNIQUE (account_scope_id, server_id, position_identifier),
                    UNIQUE (close_id, account_scope_id, server_id),
                    UNIQUE (close_id, account_scope_id, server_id, position_identifier)
                );

                CREATE TABLE IF NOT EXISTS mt5_close_events (
                    event_id TEXT PRIMARY KEY,
                    close_id TEXT NOT NULL,
                    account_scope_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    event_seq INTEGER NOT NULL CHECK (event_seq > 0),
                    idempotency_key TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    from_state TEXT NOT NULL,
                    to_state TEXT NOT NULL,
                    occurred_at_utc TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    event_hash TEXT NOT NULL CHECK (length(event_hash) = 64),
                    evidence_status TEXT NOT NULL CHECK (evidence_status = 'SYNTHETIC_UNVERIFIED'),
                    schema_version INTEGER NOT NULL CHECK (schema_version = 9),
                    FOREIGN KEY (close_id, account_scope_id, server_id)
                        REFERENCES mt5_close_workflows(close_id, account_scope_id, server_id)
                        ON UPDATE RESTRICT ON DELETE RESTRICT,
                    UNIQUE (close_id, event_seq),
                    UNIQUE (close_id, idempotency_key)
                );

                CREATE TABLE IF NOT EXISTS mt5_close_deals (
                    deal_key TEXT PRIMARY KEY,
                    close_id TEXT NOT NULL,
                    account_scope_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    deal_ticket TEXT NOT NULL,
                    position_identifier TEXT NOT NULL,
                    order_ticket TEXT,
                    position_ticket TEXT,
                    magic INTEGER,
                    symbol TEXT NOT NULL,
                    entry_type TEXT NOT NULL,
                    volume TEXT NOT NULL,
                    price TEXT NOT NULL,
                    profit TEXT,
                    commission TEXT,
                    swap TEXT,
                    fee TEXT,
                    amount_currency TEXT,
                    deal_time_utc TEXT NOT NULL,
                    acquired_at_utc TEXT NOT NULL,
                    source_hash TEXT NOT NULL CHECK (length(source_hash) = 64),
                    payload_json TEXT NOT NULL,
                    evidence_status TEXT NOT NULL CHECK (evidence_status = 'SYNTHETIC_UNVERIFIED'),
                    schema_version INTEGER NOT NULL CHECK (schema_version = 9),
                    FOREIGN KEY (close_id, account_scope_id, server_id)
                        REFERENCES mt5_close_workflows(close_id, account_scope_id, server_id)
                        ON UPDATE RESTRICT ON DELETE RESTRICT,
                    FOREIGN KEY (close_id, account_scope_id, server_id, position_identifier)
                        REFERENCES mt5_close_workflows(close_id, account_scope_id, server_id, position_identifier)
                        ON UPDATE RESTRICT ON DELETE RESTRICT,
                    UNIQUE (account_scope_id, server_id, deal_ticket)
                );

                CREATE TABLE IF NOT EXISTS accounting_events (
                    accounting_event_id TEXT PRIMARY KEY,
                    close_id TEXT NOT NULL,
                    account_scope_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    event_type TEXT NOT NULL CHECK (event_type IN ('DEAL_CASHFLOW','TRADE_OUTCOME')),
                    source_key TEXT NOT NULL,
                    gross_pnl TEXT,
                    commission TEXT,
                    swap TEXT,
                    fee TEXT,
                    net_pnl TEXT,
                    amount_currency TEXT,
                    occurred_at_utc TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    guard_timezone TEXT,
                    guard_day TEXT,
                    source_hash TEXT NOT NULL CHECK (length(source_hash) = 64),
                    evidence_status TEXT NOT NULL CHECK (evidence_status = 'SYNTHETIC_UNVERIFIED'),
                    payload_json TEXT NOT NULL,
                    schema_version INTEGER NOT NULL CHECK (schema_version = 9),
                    FOREIGN KEY (close_id, account_scope_id, server_id)
                        REFERENCES mt5_close_workflows(close_id, account_scope_id, server_id)
                        ON UPDATE RESTRICT ON DELETE RESTRICT,
                    UNIQUE (account_scope_id, event_type, source_key)
                );

                CREATE INDEX IF NOT EXISTS idx_mt5_close_workflows_state
                    ON mt5_close_workflows(workflow_state, updated_at_utc);
                CREATE INDEX IF NOT EXISTS idx_mt5_close_events_close_seq
                    ON mt5_close_events(close_id, event_seq);
                CREATE INDEX IF NOT EXISTS idx_mt5_close_deals_close_time
                    ON mt5_close_deals(close_id, deal_time_utc);
                CREATE INDEX IF NOT EXISTS idx_accounting_events_close_time
                    ON accounting_events(close_id, occurred_at_utc);

                CREATE TRIGGER IF NOT EXISTS mt5_close_events_no_update
                    BEFORE UPDATE ON mt5_close_events BEGIN SELECT RAISE(ABORT, 'append-only table'); END;
                CREATE TRIGGER IF NOT EXISTS mt5_close_events_no_delete
                    BEFORE DELETE ON mt5_close_events BEGIN SELECT RAISE(ABORT, 'append-only table'); END;
                CREATE TRIGGER IF NOT EXISTS mt5_close_events_no_replace
                    BEFORE INSERT ON mt5_close_events
                    WHEN EXISTS (SELECT 1 FROM mt5_close_events WHERE event_id=NEW.event_id
                        OR (close_id=NEW.close_id AND idempotency_key=NEW.idempotency_key)
                        OR (close_id=NEW.close_id AND event_seq=NEW.event_seq))
                    BEGIN SELECT RAISE(ABORT, 'replace forbidden on append-only table'); END;

                CREATE TRIGGER IF NOT EXISTS mt5_close_deals_no_update
                    BEFORE UPDATE ON mt5_close_deals BEGIN SELECT RAISE(ABORT, 'append-only table'); END;
                CREATE TRIGGER IF NOT EXISTS mt5_close_deals_no_delete
                    BEFORE DELETE ON mt5_close_deals BEGIN SELECT RAISE(ABORT, 'append-only table'); END;
                CREATE TRIGGER IF NOT EXISTS mt5_close_deals_no_replace
                    BEFORE INSERT ON mt5_close_deals
                    WHEN EXISTS (SELECT 1 FROM mt5_close_deals WHERE deal_key=NEW.deal_key
                        OR (account_scope_id=NEW.account_scope_id AND server_id=NEW.server_id
                            AND deal_ticket=NEW.deal_ticket))
                    BEGIN SELECT RAISE(ABORT, 'replace forbidden on append-only table'); END;

                CREATE TRIGGER IF NOT EXISTS accounting_events_no_update
                    BEFORE UPDATE ON accounting_events BEGIN SELECT RAISE(ABORT, 'append-only table'); END;
                CREATE TRIGGER IF NOT EXISTS accounting_events_no_delete
                    BEFORE DELETE ON accounting_events BEGIN SELECT RAISE(ABORT, 'append-only table'); END;
                CREATE TRIGGER IF NOT EXISTS accounting_events_no_replace
                    BEFORE INSERT ON accounting_events
                    WHEN EXISTS (SELECT 1 FROM accounting_events WHERE accounting_event_id=NEW.accounting_event_id
                        OR (account_scope_id=NEW.account_scope_id AND event_type=NEW.event_type
                            AND source_key=NEW.source_key))
                    BEGIN SELECT RAISE(ABORT, 'replace forbidden on append-only table'); END;
                """ + f"\nPRAGMA user_version = {LEGACY_SCHEMA_VERSION};\nCOMMIT;"
        try:
            # executescript commits any prior transaction; the explicit BEGIN
            # inside the script keeps the legacy-compatible initial DDL atomic.
            self.connection.executescript(script)
        except Exception:
            if self.connection.in_transaction:
                self.connection.rollback()
            raise
        self._verify_schema_v9()
        self._migrate_v9_to_v10()
        self._verify_schema_v10()

    def _verify_schema_v9(self) -> None:
        required = {
            "mt5_close_workflows": {"close_id", "schema_version", "account_scope_id", "server_id", "position_identifier", "symbol", "broker_symbol", "magic", "position_ticket", "opening_order_ticket", "opening_deal_ticket", "initial_volume", "closed_volume", "remaining_volume", "workflow_state", "accounting_state", "created_at_utc", "updated_at_utc"},
            "mt5_close_events": {"event_id", "close_id", "account_scope_id", "server_id", "event_seq", "idempotency_key", "event_type", "from_state", "to_state", "occurred_at_utc", "recorded_at_utc", "reason_code", "payload_json", "event_hash", "evidence_status", "schema_version"},
            "mt5_close_deals": {"deal_key", "close_id", "account_scope_id", "server_id", "deal_ticket", "position_identifier", "order_ticket", "position_ticket", "magic", "symbol", "entry_type", "volume", "price", "profit", "commission", "swap", "fee", "amount_currency", "deal_time_utc", "acquired_at_utc", "source_hash", "payload_json", "evidence_status", "schema_version"},
            "accounting_events": {"accounting_event_id", "close_id", "account_scope_id", "server_id", "event_type", "source_key", "gross_pnl", "commission", "swap", "fee", "net_pnl", "amount_currency", "occurred_at_utc", "recorded_at_utc", "guard_timezone", "guard_day", "source_hash", "evidence_status", "payload_json", "schema_version"},
        }
        for table, expected in required.items():
            table_info = self.connection.execute(f"PRAGMA table_info({table})").fetchall()
            actual = {row[1] for row in table_info}
            if expected != actual:
                raise UnsafeJournalDatabaseError(f"incompatible V9 table definition: {table}")
        expected_primary_keys = {
            "mt5_close_workflows": ("close_id",),
            "mt5_close_events": ("event_id",),
            "mt5_close_deals": ("deal_key",),
            "accounting_events": ("accounting_event_id",),
        }
        for table, expected_pk in expected_primary_keys.items():
            table_info = self.connection.execute(f"PRAGMA table_info({table})").fetchall()
            actual_pk = tuple(row[1] for row in sorted((row for row in table_info if row[5]), key=lambda row: row[5]))
            if actual_pk != expected_pk:
                raise UnsafeJournalDatabaseError(f"V9 primary key is incompatible: {table}")
        expected_checks = {
            "mt5_close_workflows": ("check (schema_version = 9)", "check (workflow_state in (", "check (accounting_state in ("),
            "mt5_close_events": ("check (event_seq > 0)", "check (length(event_hash) = 64)", "check (evidence_status = 'synthetic_unverified')"),
            "mt5_close_deals": ("check (length(source_hash) = 64)", "check (evidence_status = 'synthetic_unverified')"),
            "accounting_events": ("check (event_type in ('deal_cashflow','trade_outcome'))", "check (length(source_hash) = 64)", "check (evidence_status = 'synthetic_unverified')"),
        }
        for table, fragments in expected_checks.items():
            row = self.connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            sql = " ".join((row[0] or "").casefold().split())
            if any(fragment not in sql for fragment in fragments):
                raise UnsafeJournalDatabaseError(f"V9 check constraints are incompatible: {table}")
        triggers = {
            row[0]
            for row in self.connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
        }
        expected_triggers = {
            f"{table}_{suffix}"
            for table in ("mt5_close_events", "mt5_close_deals", "accounting_events")
            for suffix in ("no_update", "no_delete", "no_replace")
        }
        if not expected_triggers <= triggers:
            raise UnsafeJournalDatabaseError("V9 append-only protections are missing")
        expected_indexes = {
            "idx_mt5_close_workflows_state": "mt5_close_workflows",
            "idx_mt5_close_events_close_seq": "mt5_close_events",
            "idx_mt5_close_deals_close_time": "mt5_close_deals",
            "idx_accounting_events_close_time": "accounting_events",
        }
        actual_indexes = {
            row[0]: row[1]
            for row in self.connection.execute(
                "SELECT name,tbl_name FROM sqlite_master WHERE type='index'"
            )
        }
        if any(actual_indexes.get(name) != table for name, table in expected_indexes.items()):
            raise UnsafeJournalDatabaseError("V9 index definitions are incomplete")
        index_columns = {
            "idx_mt5_close_workflows_state": ("workflow_state", "updated_at_utc"),
            "idx_mt5_close_events_close_seq": ("close_id", "event_seq"),
            "idx_mt5_close_deals_close_time": ("close_id", "deal_time_utc"),
            "idx_accounting_events_close_time": ("close_id", "occurred_at_utc"),
        }
        for name, expected_columns in index_columns.items():
            columns = tuple(row[2] for row in self.connection.execute(f"PRAGMA index_info({name})"))
            if columns != expected_columns:
                raise UnsafeJournalDatabaseError("V9 index columns are incompatible")

        expected_unique = {
            "mt5_close_workflows": {
                ("close_id",),
                ("account_scope_id", "server_id", "position_identifier"),
                ("close_id", "account_scope_id", "server_id"),
                ("close_id", "account_scope_id", "server_id", "position_identifier"),
            },
            "mt5_close_events": {
                ("event_id",), ("close_id", "event_seq"), ("close_id", "idempotency_key"),
            },
            "mt5_close_deals": {
                ("deal_key",), ("account_scope_id", "server_id", "deal_ticket"),
            },
            "accounting_events": {
                ("accounting_event_id",), ("account_scope_id", "event_type", "source_key"),
            },
        }
        for table, expected_sets in expected_unique.items():
            actual_sets = set()
            for index in self.connection.execute(f"PRAGMA index_list({table})"):
                if index[2]:
                    actual_sets.add(tuple(
                        row[2] for row in self.connection.execute(f"PRAGMA index_info({index[1]})")
                    ))
            if actual_sets != expected_sets:
                raise UnsafeJournalDatabaseError(f"V9 unique constraints are incompatible: {table}")

        expected_foreign_keys = {
            "mt5_close_workflows": set(),
            "mt5_close_events": {
                ("close_id", "close_id"), ("account_scope_id", "account_scope_id"),
                ("server_id", "server_id"),
            },
            "mt5_close_deals": {
                ("close_id", "close_id"), ("account_scope_id", "account_scope_id"),
                ("server_id", "server_id"), ("position_identifier", "position_identifier"),
            },
            "accounting_events": {
                ("close_id", "close_id"), ("account_scope_id", "account_scope_id"),
                ("server_id", "server_id"),
            },
        }
        for table, expected_pairs in expected_foreign_keys.items():
            actual_pairs = {
                (row[3], row[4]) for row in self.connection.execute(f"PRAGMA foreign_key_list({table})")
            }
            if actual_pairs != expected_pairs:
                raise UnsafeJournalDatabaseError(f"V9 foreign keys are incompatible: {table}")
        trigger_sql = {
            row[0]: (row[1] or "").casefold()
            for row in self.connection.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'")
        }
        for table in ("mt5_close_events", "mt5_close_deals", "accounting_events"):
            for suffix, operation, marker in (
                ("no_update", "before update", "append-only"),
                ("no_delete", "before delete", "append-only"),
                ("no_replace", "before insert", "replace forbidden"),
            ):
                sql = trigger_sql.get(f"{table}_{suffix}", "")
                if operation not in sql or "raise(abort" not in sql or marker not in sql:
                    raise UnsafeJournalDatabaseError("V9 append-only trigger definition is incompatible")

    def _migrate_v9_to_v10(self) -> None:
        """Add V10 projections without rewriting historical journal events."""
        workflow_rows = self.connection.execute(
            "SELECT close_id,workflow_state,accounting_state FROM mt5_close_workflows ORDER BY close_id"
        ).fetchall()
        known_workflow = {
            "OPEN", "INTENT_DURABLE", "DISPATCHING", "SUBMISSION_UNKNOWN",
            "BROKER_ACKNOWLEDGED", "RECONCILIATION_REQUIRED", "PARTIALLY_CLOSED",
            "BROKER_CLOSED_VERIFIED", "ACCOUNTING_READY", "ACCOUNTED", "MANUAL_REVIEW_REQUIRED",
        }
        known_accounting = {"PENDING", "ACCOUNTED", "ACCOUNTING_UNCERTAIN"}
        for row in workflow_rows:
            if row[1] not in known_workflow or row[2] not in known_accounting:
                raise UnsafeJournalDatabaseError("ambiguous V9 state value; refusing V10 migration")

        with self._transaction():
            workflow_columns = {
                row[1] for row in self.connection.execute("PRAGMA table_info(mt5_close_workflows)")
            }
            event_columns = {
                row[1] for row in self.connection.execute("PRAGMA table_info(mt5_close_events)")
            }
            if workflow_columns != self._v9_columns()["mt5_close_workflows"]:
                raise UnsafeJournalDatabaseError("V9 workflow schema changed during migration")
            if event_columns != self._v9_columns()["mt5_close_events"]:
                raise UnsafeJournalDatabaseError("V9 event schema changed during migration")

            self.connection.execute(
                "ALTER TABLE mt5_close_workflows ADD COLUMN accounting_status TEXT NOT NULL "
                "DEFAULT 'NOT_READY' CHECK (accounting_status IN ('NOT_READY','READY','COMMITTED'))"
            )
            self.connection.execute(
                "ALTER TABLE mt5_close_workflows ADD COLUMN economic_validation TEXT NOT NULL "
                "DEFAULT 'NOT_VALIDATED' CHECK (economic_validation IN ('NOT_VALIDATED','VALIDATED'))"
            )
            self.connection.execute(
                "ALTER TABLE mt5_close_workflows ADD COLUMN revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0)"
            )
            self.connection.execute("ALTER TABLE mt5_close_workflows ADD COLUMN legacy_workflow_state TEXT")
            self.connection.execute("ALTER TABLE mt5_close_workflows ADD COLUMN legacy_accounting_state TEXT")

            self.connection.execute(
                "ALTER TABLE mt5_close_events ADD COLUMN state_axis TEXT NOT NULL DEFAULT 'WORKFLOW' "
                "CHECK (state_axis IN ('WORKFLOW','ACCOUNTING','ECONOMIC'))"
            )
            self.connection.execute(
                "ALTER TABLE mt5_close_events ADD COLUMN transition_version INTEGER NOT NULL DEFAULT 9 "
                "CHECK (transition_version IN (9,10))"
            )
            self.connection.execute(
                "ALTER TABLE mt5_close_events ADD COLUMN previous_event_hash TEXT "
                "CHECK (previous_event_hash IS NULL OR length(previous_event_hash)=64)"
            )
            self.connection.execute(
                "ALTER TABLE mt5_close_events ADD COLUMN expected_revision INTEGER NOT NULL DEFAULT 0 "
                "CHECK (expected_revision >= 0)"
            )
            self.connection.execute(
                "ALTER TABLE mt5_close_events ADD COLUMN resulting_revision INTEGER NOT NULL DEFAULT 0 "
                "CHECK (resulting_revision >= 0)"
            )

            # Preserve every V9 projection value verbatim before applying the
            # conservative V10 mapping. No V9 event or hash is rewritten.
            self.connection.execute(
                """UPDATE mt5_close_workflows
                   SET legacy_workflow_state=workflow_state,
                       legacy_accounting_state=accounting_state,
                       accounting_status='NOT_READY',
                       economic_validation='NOT_VALIDATED',
                       revision=COALESCE((SELECT MAX(event_seq) FROM mt5_close_events e
                                         WHERE e.close_id=mt5_close_workflows.close_id),0),
                       workflow_state=CASE
                           WHEN workflow_state IN ('BROKER_CLOSED_VERIFIED','ACCOUNTING_READY','ACCOUNTED')
                           THEN 'MANUAL_REVIEW_REQUIRED'
                           ELSE workflow_state END,
                       updated_at_utc=updated_at_utc"""
            )
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_mt5_close_events_axis_seq "
                "ON mt5_close_events(close_id,state_axis,event_seq)"
            )
            self.connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _v9_columns() -> dict[str, set[str]]:
        return {
            "mt5_close_workflows": {
                "close_id", "schema_version", "account_scope_id", "server_id", "position_identifier",
                "symbol", "broker_symbol", "magic", "position_ticket", "opening_order_ticket",
                "opening_deal_ticket", "initial_volume", "closed_volume", "remaining_volume",
                "workflow_state", "accounting_state", "created_at_utc", "updated_at_utc",
            },
            "mt5_close_events": {
                "event_id", "close_id", "account_scope_id", "server_id", "event_seq", "idempotency_key",
                "event_type", "from_state", "to_state", "occurred_at_utc", "recorded_at_utc",
                "reason_code", "payload_json", "event_hash", "evidence_status", "schema_version",
            },
        }

    def _verify_schema_v10(self) -> None:
        if self.connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise UnsafeJournalDatabaseError("database is not marked as V10")
        base = self._v9_columns()
        expected = {
            "mt5_close_workflows": base["mt5_close_workflows"] | {
                "accounting_status", "economic_validation", "revision",
                "legacy_workflow_state", "legacy_accounting_state",
            },
            "mt5_close_events": base["mt5_close_events"] | {
                "state_axis", "transition_version", "previous_event_hash",
                "expected_revision", "resulting_revision",
            },
            "mt5_close_deals": {
                "deal_key", "close_id", "account_scope_id", "server_id", "deal_ticket", "position_identifier",
                "order_ticket", "position_ticket", "magic", "symbol", "entry_type", "volume", "price",
                "profit", "commission", "swap", "fee", "amount_currency", "deal_time_utc", "acquired_at_utc",
                "source_hash", "payload_json", "evidence_status", "schema_version",
            },
            "accounting_events": {
                "accounting_event_id", "close_id", "account_scope_id", "server_id", "event_type", "source_key",
                "gross_pnl", "commission", "swap", "fee", "net_pnl", "amount_currency", "occurred_at_utc",
                "recorded_at_utc", "guard_timezone", "guard_day", "source_hash", "evidence_status",
                "payload_json", "schema_version",
            },
        }
        for table, columns in expected.items():
            actual = {row[1] for row in self.connection.execute(f"PRAGMA table_info({table})")}
            if actual != columns:
                raise UnsafeJournalDatabaseError(f"incompatible V10 table definition: {table}")
        if self.connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise UnsafeJournalDatabaseError("V10 foreign key enforcement is disabled")
        indexes = {
            row[0]: row[1]
            for row in self.connection.execute("SELECT name,tbl_name FROM sqlite_master WHERE type='index'")
        }
        if indexes.get("idx_mt5_close_events_axis_seq") != "mt5_close_events":
            raise UnsafeJournalDatabaseError("V10 event-axis index is missing")
        if tuple(row[2] for row in self.connection.execute(
            "PRAGMA index_info(idx_mt5_close_events_axis_seq)"
        )) != ("close_id", "state_axis", "event_seq"):
            raise UnsafeJournalDatabaseError("V10 event-axis index columns are incompatible")
        triggers = {
            row[0]: (row[1] or "").casefold()
            for row in self.connection.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'")
        }
        for table in ("mt5_close_events", "mt5_close_deals", "accounting_events"):
            for suffix, marker in (("no_update", "append-only"), ("no_delete", "append-only"),
                                   ("no_replace", "replace forbidden")):
                sql = triggers.get(f"{table}_{suffix}", "")
                if "before" not in sql or "raise(abort" not in sql or marker not in sql:
                    raise UnsafeJournalDatabaseError("V10 append-only protection is missing or incompatible")
        expected_foreign_keys = {
            "mt5_close_workflows": set(),
            "mt5_close_events": {("close_id", "close_id"), ("account_scope_id", "account_scope_id"),
                                  ("server_id", "server_id")},
            "mt5_close_deals": {("close_id", "close_id"), ("account_scope_id", "account_scope_id"),
                                 ("server_id", "server_id"), ("position_identifier", "position_identifier")},
            "accounting_events": {("close_id", "close_id"), ("account_scope_id", "account_scope_id"),
                                  ("server_id", "server_id")},
        }
        for table, expected_pairs in expected_foreign_keys.items():
            actual_pairs = {(row[3], row[4]) for row in self.connection.execute(f"PRAGMA foreign_key_list({table})")}
            if actual_pairs != expected_pairs:
                raise UnsafeJournalDatabaseError(f"V10 foreign keys are incompatible: {table}")
        workflow_sql = " ".join((self.connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='mt5_close_workflows'"
        ).fetchone()[0] or "").casefold().split())
        event_sql = " ".join((self.connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='mt5_close_events'"
        ).fetchone()[0] or "").casefold().split())
        for fragment in (
            "check (accounting_status in ('not_ready','ready','committed'))",
            "check (economic_validation in ('not_validated','validated'))",
            "check (revision >= 0)",
        ):
            if fragment not in workflow_sql:
                raise UnsafeJournalDatabaseError("V10 workflow constraints are incompatible")
        for fragment in (
            "check (state_axis in ('workflow','accounting','economic'))",
            "check (transition_version in (9,10))",
            "check (expected_revision >= 0)",
            "check (resulting_revision >= 0)",
        ):
            if fragment not in event_sql:
                raise UnsafeJournalDatabaseError("V10 event constraints are incompatible")
        for table, allowed in (
            ("mt5_close_workflows", {"NOT_READY", "READY", "COMMITTED"}),
            ("mt5_close_workflows", {"NOT_VALIDATED", "VALIDATED"}),
            ("mt5_close_events", {"WORKFLOW", "ACCOUNTING", "ECONOMIC"}),
        ):
            column = {
                ("mt5_close_workflows", frozenset({"NOT_READY", "READY", "COMMITTED"})): "accounting_status",
                ("mt5_close_workflows", frozenset({"NOT_VALIDATED", "VALIDATED"})): "economic_validation",
                ("mt5_close_events", frozenset({"WORKFLOW", "ACCOUNTING", "ECONOMIC"})): "state_axis",
            }[(table, frozenset(allowed))]
            values = {row[0] for row in self.connection.execute(f"SELECT DISTINCT {column} FROM {table}")}
            if not values <= allowed:
                raise UnsafeJournalDatabaseError(f"invalid values in V10 projection {column}")

    def _ensure_v10(self) -> None:
        if self.connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise JournalStateError("mutating V10 API is unavailable for a non-V10 journal")

    @staticmethod
    def make_close_id(account_scope_id: str, server_id: str, position_identifier: Any) -> str:
        scope = _scope(account_scope_id)
        server = _safe_token(server_id, "server_id")
        position_id = _positive_mt5_id(position_identifier, "position_identifier")
        material = _canonical_json([scope, server, position_id])
        return "mt5-close-v1:" + _sha256(material)

    def create_workflow(
        self,
        *,
        account_scope_id: str,
        server_id: str,
        position_identifier: Any,
        symbol: str,
        broker_symbol: str,
        initial_volume: Any,
        remaining_volume: Any | None = None,
        magic: int | None = None,
        position_ticket: Any = None,
        opening_order_ticket: Any = None,
        opening_deal_ticket: Any = None,
        created_at_utc: str,
    ) -> str:
        scope = _scope(account_scope_id)
        server = _safe_token(server_id, "server_id")
        position_id = _positive_mt5_id(position_identifier, "position_identifier")
        symbol = _safe_token(symbol, "symbol")
        broker_symbol = _safe_token(broker_symbol, "broker_symbol")
        initial = _decimal(initial_volume, "initial_volume", positive=True)
        remaining = _decimal(remaining_volume if remaining_volume is not None else initial, "remaining_volume", positive=True)
        if Decimal(remaining) != Decimal(initial):
            raise JournalError("a newly created OPEN workflow must start with its full remaining volume")
        if magic is not None and (isinstance(magic, bool) or not isinstance(magic, int)):
            raise JournalError("magic must be an integer or None")
        position_ticket = _positive_mt5_id(position_ticket, "position_ticket", optional=True)
        opening_order_ticket = _positive_mt5_id(opening_order_ticket, "opening_order_ticket", optional=True)
        opening_deal_ticket = _positive_mt5_id(opening_deal_ticket, "opening_deal_ticket", optional=True)
        created = _utc_timestamp(created_at_utc, "created_at_utc")
        close_id = self.make_close_id(scope, server, position_id)
        self._ensure_v10()
        values = (close_id, RECORD_SCHEMA_VERSION, scope, server, position_id, symbol, broker_symbol, magic,
                  position_ticket, opening_order_ticket, opening_deal_ticket, initial, "0", remaining,
                  "OPEN", "PENDING", created, created)
        identity_hash = _sha256(_canonical_json(values))
        with self._transaction():
            existing = self.connection.execute(
                "SELECT * FROM mt5_close_workflows WHERE close_id=?", (close_id,)
            ).fetchone()
            if existing:
                comparable = tuple(existing[key] for key in (
                    "close_id", "schema_version", "account_scope_id", "server_id", "position_identifier",
                    "symbol", "broker_symbol", "magic", "position_ticket", "opening_order_ticket",
                    "opening_deal_ticket", "initial_volume", "created_at_utc"))
                expected = (close_id, RECORD_SCHEMA_VERSION, scope, server, position_id, symbol, broker_symbol,
                            magic, position_ticket, opening_order_ticket, opening_deal_ticket, initial, created)
                if comparable == expected:
                    return close_id
                raise JournalConflictError("workflow identity exists with divergent content")
            self.connection.execute(
                """INSERT INTO mt5_close_workflows(
                    close_id,schema_version,account_scope_id,server_id,position_identifier,symbol,broker_symbol,
                    magic,position_ticket,opening_order_ticket,opening_deal_ticket,initial_volume,closed_volume,
                    remaining_volume,workflow_state,accounting_state,created_at_utc,updated_at_utc,
                    accounting_status,economic_validation,revision,legacy_workflow_state,legacy_accounting_state
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'NOT_READY','NOT_VALIDATED',1,NULL,NULL)""", values
            )
            event_id = "evt-v9:" + _sha256(f"{close_id}|created")
            event_hash = _sha256(_canonical_json({"identity_hash": identity_hash, "event": "OPEN"}))
            self.connection.execute(
                """INSERT INTO mt5_close_events(
                    event_id,close_id,account_scope_id,server_id,event_seq,idempotency_key,event_type,
                    from_state,to_state,occurred_at_utc,recorded_at_utc,reason_code,payload_json,event_hash,
                    evidence_status,schema_version,state_axis,transition_version,previous_event_hash,
                    expected_revision,resulting_revision
                ) VALUES (?,?,?,?,1,'workflow-created','WORKFLOW_CREATED','NONE','OPEN',?,?,?,?,?,'SYNTHETIC_UNVERIFIED',9,
                          'WORKFLOW',10,NULL,0,1)""",
                (event_id, close_id, scope, server, created, created, "WORKFLOW_CREATED", "{}", event_hash),
            )
        return close_id

    def append_event(
        self,
        *,
        close_id: str,
        account_scope_id: str,
        server_id: str,
        event_type: str,
        idempotency_key: str,
        occurred_at_utc: str,
        reason_code: str,
        payload: dict | None = None,
        event_id: str | None = None,
    ) -> bool:
        self._ensure_v10()
        # Keep the harmless V9 call shape for callers/tests, but route it
        # through the V10 revision and transition checks. Unsafe V9 targets
        # are rejected by the V10 allowlist below.
        if event_type not in _V10_WORKFLOW_TRANSITIONS:
            raise JournalStateError("legacy event is unavailable under the V10 safety contract")
        workflow = self.connection.execute(
            "SELECT revision FROM mt5_close_workflows WHERE close_id=?", (close_id,)
        ).fetchone()
        if workflow is None:
            raise JournalStateError("workflow does not exist")
        return self.append_transition(
            close_id=close_id,
            account_scope_id=account_scope_id,
            server_id=server_id,
            state_axis="WORKFLOW",
            target_state=event_type,
            expected_revision=workflow[0],
            idempotency_key=idempotency_key,
            occurred_at_utc=occurred_at_utc,
            reason_code=reason_code,
            payload=payload,
            event_id=event_id,
        )

    def append_transition(
        self,
        *,
        close_id: str,
        account_scope_id: str,
        server_id: str,
        state_axis: str,
        target_state: str,
        expected_revision: int,
        idempotency_key: str,
        occurred_at_utc: str,
        reason_code: str,
        payload: dict | None = None,
        event_id: str | None = None,
    ) -> bool:
        """Append a conservative V10 state event and update its projection atomically.

        This phase deliberately has no API for broker-close verification or for
        promoting accounting/economic axes.
        """
        self._ensure_v10()
        if state_axis not in {"WORKFLOW", "ACCOUNTING", "ECONOMIC"}:
            raise JournalError("unsupported state axis")
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise JournalError("expected_revision must be a non-negative integer")
        if state_axis == "WORKFLOW":
            if target_state not in _V10_WORKFLOW_TRANSITIONS:
                raise JournalStateError("workflow target is unavailable without a verified close reconciler")
        elif state_axis == "ACCOUNTING":
            if target_state != "NOT_READY":
                raise JournalStateError("accounting promotion is unavailable in V10 journal step 1")
        elif target_state != "NOT_VALIDATED":
            raise JournalStateError("economic promotion is unavailable in V10 journal step 1")
        scope = _scope(account_scope_id)
        server = _safe_token(server_id, "server_id")
        idem = _safe_token(idempotency_key, "idempotency_key")
        reason = _safe_token(reason_code, "reason_code")
        occurred = _utc_timestamp(occurred_at_utc, "occurred_at_utc")
        payload_json = _payload(payload)
        event_id = _safe_token(event_id, "event_id") if event_id else "evt-v10:" + _sha256(f"{close_id}|{state_axis}|{idem}")
        recorded = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        with self._transaction():
            workflow = self.connection.execute(
                "SELECT * FROM mt5_close_workflows WHERE close_id=?", (close_id,)
            ).fetchone()
            if workflow is None:
                raise JournalStateError("workflow does not exist")
            if (workflow["account_scope_id"], workflow["server_id"]) != (scope, server):
                raise JournalStateError("account scope or broker server does not match workflow")
            prior = self.connection.execute(
                "SELECT * FROM mt5_close_events WHERE close_id=? AND state_axis=? AND idempotency_key=?",
                (close_id, state_axis, idem),
            ).fetchone()
            current = ({"WORKFLOW": workflow["workflow_state"],
                        "ACCOUNTING": workflow["accounting_status"],
                        "ECONOMIC": workflow["economic_validation"]}[state_axis])
            if prior:
                same = (prior["event_id"] == event_id and prior["to_state"] == target_state
                        and prior["occurred_at_utc"] == occurred and prior["reason_code"] == reason
                        and prior["payload_json"] == payload_json)
                if same:
                    return False
                raise JournalConflictError("event idempotency key exists with divergent content")
            if workflow["revision"] != expected_revision:
                raise JournalConflictError("stale workflow revision")
            if state_axis == "WORKFLOW" and target_state not in _V10_WORKFLOW_TRANSITIONS.get(current, set()):
                raise JournalStateError(f"invalid or unsafe transition {current} -> {target_state}")
            if target_state == current:
                raise JournalStateError("no-op state transitions are not permitted")
            latest = self.connection.execute(
                "SELECT event_hash FROM mt5_close_events WHERE close_id=? ORDER BY event_seq DESC LIMIT 1",
                (close_id,),
            ).fetchone()
            previous_hash = latest[0] if latest else None
            next_seq = self.connection.execute(
                "SELECT COALESCE(MAX(event_seq),0)+1 FROM mt5_close_events WHERE close_id=?", (close_id,)
            ).fetchone()[0]
            resulting_revision = expected_revision + 1
            event_material = {
                "event_id": event_id, "close_id": close_id, "scope": scope, "server": server,
                "seq": next_seq, "axis": state_axis, "idempotency_key": idem,
                "event_type": f"{state_axis}_TRANSITION", "from_state": current,
                "to_state": target_state, "occurred": occurred, "reason": reason,
                "payload": json.loads(payload_json), "previous_event_hash": previous_hash,
                "expected_revision": expected_revision, "resulting_revision": resulting_revision,
            }
            digest = _sha256(_canonical_json(event_material))
            collision = self.connection.execute(
                "SELECT event_hash FROM mt5_close_events WHERE event_id=?", (event_id,)
            ).fetchone()
            if collision:
                if collision[0] == digest:
                    return False
                raise JournalConflictError("event_id exists with divergent content")
            self.connection.execute(
                """INSERT INTO mt5_close_events(
                    event_id,close_id,account_scope_id,server_id,event_seq,idempotency_key,event_type,
                    from_state,to_state,occurred_at_utc,recorded_at_utc,reason_code,payload_json,event_hash,
                    evidence_status,schema_version,state_axis,transition_version,previous_event_hash,
                    expected_revision,resulting_revision
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (event_id, close_id, scope, server, next_seq, idem, f"{state_axis}_TRANSITION",
                 current, target_state, occurred, recorded, reason, payload_json, digest,
                 "SYNTHETIC_UNVERIFIED", RECORD_SCHEMA_VERSION, state_axis, SCHEMA_VERSION,
                 previous_hash, expected_revision, resulting_revision),
            )
            projection_column = {"WORKFLOW": "workflow_state", "ACCOUNTING": "accounting_status",
                                 "ECONOMIC": "economic_validation"}[state_axis]
            self.connection.execute(
                f"UPDATE mt5_close_workflows SET {projection_column}=?,revision=?,updated_at_utc=? "
                "WHERE close_id=? AND revision=?",
                (target_state, resulting_revision, recorded, close_id, expected_revision),
            )
            if self.connection.execute("SELECT changes()").fetchone()[0] != 1:
                raise JournalConflictError("workflow revision changed during transition")
        return True
    def add_deal_evidence(
        self,
        *,
        close_id: str,
        account_scope_id: str,
        server_id: str,
        deal_ticket: Any,
        position_identifier: Any,
        symbol: str,
        entry_type: str,
        volume: Any,
        price: Any,
        deal_time_utc: str,
        acquired_at_utc: str,
        source_hash: str,
        order_ticket: Any = None,
        position_ticket: Any = None,
        magic: int | None = None,
        profit: Any = None,
        commission: Any = None,
        swap: Any = None,
        fee: Any = None,
        amount_currency: str | None = None,
        payload: dict | None = None,
    ) -> bool:
        scope = _scope(account_scope_id)
        server = _safe_token(server_id, "server_id")
        deal = _positive_mt5_id(deal_ticket, "deal_ticket")
        position_id = _positive_mt5_id(position_identifier, "position_identifier")
        symbol = _safe_token(symbol, "symbol")
        entry_type = _safe_token(entry_type, "entry_type")
        volume = _decimal(volume, "volume", positive=True)
        price = _decimal(price, "price", positive=True)
        deal_time = _utc_timestamp(deal_time_utc, "deal_time_utc")
        acquired = _utc_timestamp(acquired_at_utc, "acquired_at_utc")
        if not isinstance(source_hash, str) or not _HASH_RE.fullmatch(source_hash):
            raise JournalError("source_hash must be a lowercase SHA-256 hex digest")
        if amount_currency is not None and (not isinstance(amount_currency, str) or not _CURRENCY_RE.fullmatch(amount_currency)):
            raise JournalError("amount_currency must be a three-letter uppercase code")
        if magic is not None and (isinstance(magic, bool) or not isinstance(magic, int)):
            raise JournalError("magic must be an integer or None")
        order = _positive_mt5_id(order_ticket, "order_ticket", optional=True)
        position = _positive_mt5_id(position_ticket, "position_ticket", optional=True)
        amounts = [_decimal(v, n, optional=True) for v, n in (
            (profit, "profit"), (commission, "commission"), (swap, "swap"), (fee, "fee"))]
        payload_json = _payload(payload)
        deal_key = "mt5-deal-v1:" + _sha256(_canonical_json([scope, server, deal]))
        values = (deal_key, close_id, scope, server, deal, position_id, order, position, magic, symbol,
                  entry_type, volume, price, *amounts, amount_currency, deal_time, acquired, source_hash,
                  payload_json, "SYNTHETIC_UNVERIFIED", RECORD_SCHEMA_VERSION)
        with self._transaction():
            workflow = self.connection.execute(
                "SELECT account_scope_id,server_id,position_identifier,symbol FROM mt5_close_workflows WHERE close_id=?",
                (close_id,),
            ).fetchone()
            if workflow is None:
                raise JournalStateError("workflow does not exist")
            if (workflow[0], workflow[1], workflow[2], workflow[3]) != (scope, server, position_id, symbol):
                raise JournalStateError("deal scope, server, position identifier, or symbol conflicts with workflow")
            old = self.connection.execute(
                "SELECT * FROM mt5_close_deals WHERE deal_key=? OR (account_scope_id=? AND server_id=? AND deal_ticket=?)",
                (deal_key, scope, server, deal),
            ).fetchone()
            if old:
                if tuple(old) == values:
                    return False
                raise JournalConflictError("deal identity exists with divergent content")
            self.connection.execute(
                "INSERT INTO mt5_close_deals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values
            )
        return True

    def add_accounting_event(
        self,
        *,
        accounting_event_id: str,
        close_id: str,
        account_scope_id: str,
        server_id: str,
        event_type: str,
        source_key: str,
        occurred_at_utc: str,
        source_hash: str,
        amount_currency: str | None = None,
        gross_pnl: Any = None,
        commission: Any = None,
        swap: Any = None,
        fee: Any = None,
        net_pnl: Any = None,
        guard_timezone: str | None = None,
        guard_day: str | None = None,
        payload: dict | None = None,
    ) -> bool:
        if event_type not in {"DEAL_CASHFLOW", "TRADE_OUTCOME"}:
            raise JournalError("unsupported accounting event type")
        event_id = _safe_token(accounting_event_id, "accounting_event_id")
        source_key = _safe_token(source_key, "source_key")
        scope = _scope(account_scope_id)
        server = _safe_token(server_id, "server_id")
        occurred = _utc_timestamp(occurred_at_utc, "occurred_at_utc")
        recorded = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        if not isinstance(source_hash, str) or not _HASH_RE.fullmatch(source_hash):
            raise JournalError("source_hash must be a lowercase SHA-256 hex digest")
        if amount_currency is not None and (not isinstance(amount_currency, str) or not _CURRENCY_RE.fullmatch(amount_currency)):
            raise JournalError("amount_currency must be a three-letter uppercase code")
        decimals = [_decimal(v, n, optional=True) for v, n in (
            (gross_pnl, "gross_pnl"), (commission, "commission"), (swap, "swap"),
            (fee, "fee"), (net_pnl, "net_pnl"))]
        if all(value is None for value in decimals):
            raise JournalError("accounting event must contain at least one explicit amount")
        if guard_timezone is not None:
            if not isinstance(guard_timezone, str) or not _TIMEZONE_RE.fullmatch(guard_timezone):
                raise JournalError("guard_timezone must be an explicit IANA-style timezone identifier")
        if guard_day is not None:
            try:
                if not isinstance(guard_day, str) or date.fromisoformat(guard_day).isoformat() != guard_day:
                    raise ValueError
            except ValueError as error:
                raise JournalError("guard_day must be a valid YYYY-MM-DD date") from error
        payload_json = _payload(payload)
        values = (event_id, close_id, scope, server, event_type, source_key, *decimals, amount_currency,
                  occurred, recorded, guard_timezone, guard_day, source_hash, "SYNTHETIC_UNVERIFIED",
                  payload_json, RECORD_SCHEMA_VERSION)
        with self._transaction():
            workflow = self.connection.execute(
                "SELECT account_scope_id,server_id FROM mt5_close_workflows WHERE close_id=?", (close_id,)
            ).fetchone()
            if workflow is None or (workflow[0], workflow[1]) != (scope, server):
                raise JournalStateError("accounting event scope/server does not match workflow")
            old = self.connection.execute(
                "SELECT * FROM accounting_events WHERE accounting_event_id=? OR (account_scope_id=? AND event_type=? AND source_key=?)",
                (event_id, scope, event_type, source_key),
            ).fetchone()
            if old:
                old_values = tuple(old)
                # recorded_at_utc is generated at insertion and is not part
                # of the caller's idempotent event content.
                if old_values[:13] + old_values[14:] == values[:13] + values[14:]:
                    return False
                raise JournalConflictError("accounting idempotency key exists with divergent content")
            self.connection.execute("INSERT INTO accounting_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values)
        return True

    def get_workflow(self, close_id: str) -> dict | None:
        row = self.connection.execute("SELECT * FROM mt5_close_workflows WHERE close_id=?", (close_id,)).fetchone()
        return dict(row) if row else None

    def get_events(self, close_id: str) -> list[dict]:
        rows = self.connection.execute(
            "SELECT * FROM mt5_close_events WHERE close_id=? ORDER BY event_seq", (close_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def get_deals(self, close_id: str) -> list[dict]:
        rows = self.connection.execute(
            "SELECT * FROM mt5_close_deals WHERE close_id=? ORDER BY deal_time_utc,deal_ticket", (close_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def get_accounting_events(self, close_id: str) -> list[dict]:
        rows = self.connection.execute(
            "SELECT * FROM accounting_events WHERE close_id=? ORDER BY occurred_at_utc,accounting_event_id", (close_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        connection = getattr(self, "connection", None)
        if connection is None:
            return
        if self._owns_connection:
            connection.close()
            self.connection = None
        else:
            if not connection.in_transaction:
                connection.execute(f"PRAGMA foreign_keys = {1 if self._original_foreign_keys else 0}")
            connection.row_factory = self._original_row_factory

    def __enter__(self) -> "MT5CloseJournal":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
