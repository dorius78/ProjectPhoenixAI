"""Isolated append-only storage for sourced economic observations.

This store is deliberately not connected to the operational trade database,
Backtest, Portfolio, or broker adapters. Imported records are UNVERIFIED by
default. Only explicitly reviewed historical evidence can be returned by
``find_historical_evidence``; current snapshots are never promoted to
historical terms by this component.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import sqlite3
from uuid import uuid4


STORE_SCHEMA_VERSION = 1
TABLE_NAME = "economic_evidence"

_UNIT_BY_TYPE = {
    "contract_size": {
        "base_currency_units_per_lot",
        "contract_units_per_lot",
        "underlying_units_per_lot",
    },
    "price_value_per_quantity": {
        "profit_currency_per_price_unit_per_quantity",
    },
    "tick_size": {"price_unit"},
    "tick_value": {"currency_per_tick_per_quantity"},
    "profit_currency": {"ISO4217"},
    "account_currency": {"ISO4217"},
    "quantity_unit": {"enum"},
    "spread": {"price_unit", "broker_point"},
    "commission": {"money_per_lot_per_side", "money_posting"},
    "slippage": {"price_unit"},
    "financing": {"money_per_lot_per_rollover", "money_posting"},
    "currency_conversion": {"target_currency_per_source_currency"},
    "historical_price": {"price_unit"},
    "chart_price_basis": {"enum"},
}

_CURRENCY_REQUIRED_UNITS = {
    "base_currency_units_per_lot",
    "profit_currency_per_price_unit_per_quantity",
    "currency_per_tick_per_quantity",
    "money_per_lot_per_side",
    "money_posting",
    "money_per_lot_per_rollover",
    "target_currency_per_source_currency",
}
_NUMERIC_UNITS = set().union(*_UNIT_BY_TYPE.values()) - {"ISO4217", "enum"}
_NON_NEGATIVE_TYPES = {
    "contract_size",
    "price_value_per_quantity",
    "tick_size",
    "tick_value",
    "spread",
    "commission",
    "slippage",
    "currency_conversion",
    "historical_price",
}
_TIMEFRAMES = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,31}$")
_BROKER_SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$")
_SAFE_LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._:/#-]{0,199}$")
_ENUM_VALUE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._:/#_-]{0,199}$")
_SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_SENSITIVE_TEXT_RE = re.compile(
    r"(?i)(password|passwd|token|secret|login|account[_ -]?(?:number|no|id)|"
    r"authorization|bearer|api[_ -]?key|\b\d{6,}\b)"
)


def is_supported_evidence_unit(evidence_type, unit):
    """Return whether a unit is registered for an evidence type."""
    return (
        isinstance(evidence_type, str)
        and isinstance(unit, str)
        and unit in _UNIT_BY_TYPE.get(evidence_type, set())
    )


def evidence_unit_requires_currency(unit):
    """Return whether a registered unit must carry an explicit currency."""
    return isinstance(unit, str) and unit in _CURRENCY_REQUIRED_UNITS


def compute_economic_evidence_record_hash(fields):
    """Hash normalized record fields using the store's canonical JSON format."""
    payload = json.dumps(
        fields, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class EconomicEvidenceError(ValueError):
    """Base class for rejected economic evidence records."""


class DuplicateEconomicEvidenceError(EconomicEvidenceError):
    """Raised when the exact same normalized observation is appended twice."""


@dataclass(frozen=True)
class EconomicEvidenceRecord:
    evidence_id: str
    schema_version: int
    canonical_symbol: str
    broker_symbol: str
    evidence_scope: str
    evidence_type: str
    value: str
    unit: str
    currency: str | None
    source: str
    source_reference: str | None
    acquired_at_utc: datetime
    valid_from_utc: datetime
    valid_until_utc: datetime
    verification_status: str
    verified_at_utc: datetime | None
    verified_by: str | None
    original_content_sha256: str | None
    record_sha256: str
    timeframe: str | None = None
    from_currency: str | None = None
    to_currency: str | None = None

    def to_model_evidence(self):
        """Map provenance without promoting store claims to model verification."""
        from Core.economic_model import Evidence

        return Evidence(
            source=self.source,
            reference=self.source_reference or self.original_content_sha256 or self.record_sha256,
            verified=False,
            valid_from=self.valid_from_utc,
            valid_until=self.valid_until_utc,
        )


def _utc_datetime(value, field_name: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise EconomicEvidenceError(f"{field_name} must be ISO-8601") from error
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise EconomicEvidenceError(f"{field_name} must be timezone-aware UTC")
    try:
        if value.utcoffset() is None:
            raise EconomicEvidenceError(f"{field_name} must be timezone-aware UTC")
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError) as error:
        raise EconomicEvidenceError(f"{field_name} is invalid") from error


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _safe_label(value, field_name: str, *, optional=False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not _SAFE_LABEL_RE.fullmatch(value):
        raise EconomicEvidenceError(f"{field_name} has an invalid format")
    if _SENSITIVE_TEXT_RE.search(value):
        raise EconomicEvidenceError(f"{field_name} must not contain sensitive data")
    return value


def _currency(value, field_name: str, *, optional=True) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not _CURRENCY_RE.fullmatch(value):
        raise EconomicEvidenceError(f"{field_name} must be a three-letter uppercase currency code")
    return value


def _decimal_value(value, evidence_type: str) -> str:
    if isinstance(value, bool) or value is None:
        raise EconomicEvidenceError("value must be a finite number or supported code")
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise EconomicEvidenceError("value must be a finite number or supported code") from error
    if not decimal_value.is_finite():
        raise EconomicEvidenceError("value must be finite")
    if evidence_type in _NON_NEGATIVE_TYPES and decimal_value < 0:
        raise EconomicEvidenceError("value cannot be negative for this evidence type")
    if evidence_type in {
        "contract_size", "price_value_per_quantity", "tick_size",
        "currency_conversion", "historical_price"
    } and decimal_value <= 0:
        raise EconomicEvidenceError("value must be positive for this evidence type")
    return format(decimal_value, "f")


class EconomicEvidenceStore:
    """Append-only SQLite store requiring an explicit, isolated database path."""

    def __init__(self, database_path):
        if database_path is None or str(database_path).strip() in {"", ":memory:"}:
            if str(database_path).strip() != ":memory:":
                raise EconomicEvidenceError("an explicit SQLite path is required")
        self.database_path = str(database_path)
        self.connection = sqlite3.connect(self.database_path, timeout=5.0)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA recursive_triggers = ON")
        try:
            self._initialize_schema()
        except Exception:
            self.connection.close()
            raise

    def _initialize_schema(self):
        tables = {
            row[0]
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if tables and tables != {TABLE_NAME}:
            raise EconomicEvidenceError(
                "database is not isolated for economic evidence; refusing to modify it"
            )
        version = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
        if version not in {0, STORE_SCHEMA_VERSION}:
            raise EconomicEvidenceError(f"unsupported evidence-store schema version: {version}")
        if version == 0 and tables:
            raise EconomicEvidenceError("unversioned economic evidence database is not supported")

        if not tables:
            self.connection.executescript(f"""
                CREATE TABLE {TABLE_NAME} (
                    sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    evidence_id TEXT NOT NULL UNIQUE,
                    schema_version INTEGER NOT NULL CHECK(schema_version = {STORE_SCHEMA_VERSION}),
                    canonical_symbol TEXT NOT NULL,
                    broker_symbol TEXT NOT NULL,
                    evidence_scope TEXT NOT NULL CHECK(evidence_scope IN ('CURRENT_SNAPSHOT', 'HISTORICAL')),
                    evidence_type TEXT NOT NULL,
                    value TEXT NOT NULL,
                    unit TEXT NOT NULL,
                    currency TEXT,
                    source TEXT NOT NULL,
                    source_reference TEXT,
                    acquired_at_utc TEXT NOT NULL,
                    valid_from_utc TEXT NOT NULL,
                    valid_until_utc TEXT NOT NULL,
                    verification_status TEXT NOT NULL CHECK(verification_status IN ('UNVERIFIED', 'SOURCE_VERIFIED', 'HISTORICAL_VERIFIED')),
                    verified_at_utc TEXT,
                    verified_by TEXT,
                    original_content_sha256 TEXT,
                    record_sha256 TEXT NOT NULL UNIQUE,
                    timeframe TEXT,
                    from_currency TEXT,
                    to_currency TEXT
                );
                CREATE INDEX idx_economic_evidence_lookup
                    ON {TABLE_NAME}(canonical_symbol, evidence_type, evidence_scope, valid_from_utc, valid_until_utc);
                CREATE TRIGGER economic_evidence_no_replace
                BEFORE INSERT ON {TABLE_NAME}
                WHEN EXISTS (
                    SELECT 1 FROM {TABLE_NAME}
                    WHERE evidence_id = NEW.evidence_id
                       OR record_sha256 = NEW.record_sha256
                )
                BEGIN
                    SELECT RAISE(ABORT, 'economic evidence is append-only');
                END;
                CREATE TRIGGER economic_evidence_no_update
                BEFORE UPDATE ON {TABLE_NAME}
                BEGIN
                    SELECT RAISE(ABORT, 'economic evidence is append-only');
                END;
                CREATE TRIGGER economic_evidence_no_delete
                BEFORE DELETE ON {TABLE_NAME}
                BEGIN
                    SELECT RAISE(ABORT, 'economic evidence is append-only');
                END;
            """)
            self.connection.execute(f"PRAGMA user_version = {STORE_SCHEMA_VERSION}")
            self.connection.commit()
        else:
            columns = {
                row[1]
                for row in self.connection.execute(f"PRAGMA table_info({TABLE_NAME})")
            }
            required = {
                "sequence_id", "evidence_id", "schema_version", "canonical_symbol", "broker_symbol",
                "evidence_scope", "evidence_type", "value", "unit", "currency",
                "source", "source_reference", "acquired_at_utc", "valid_from_utc",
                "valid_until_utc", "verification_status", "verified_at_utc",
                "verified_by", "original_content_sha256", "record_sha256", "timeframe",
                "from_currency", "to_currency",
            }
            if columns != required:
                raise EconomicEvidenceError("economic evidence schema does not match version 1")
            self.connection.execute("""
                CREATE TRIGGER IF NOT EXISTS economic_evidence_no_replace
                BEFORE INSERT ON economic_evidence
                WHEN EXISTS (
                    SELECT 1 FROM economic_evidence
                    WHERE evidence_id = NEW.evidence_id
                       OR record_sha256 = NEW.record_sha256
                )
                BEGIN SELECT RAISE(ABORT, 'economic evidence is append-only'); END
            """)
            self.connection.execute("""
                CREATE TRIGGER IF NOT EXISTS economic_evidence_no_update
                BEFORE UPDATE ON economic_evidence
                BEGIN SELECT RAISE(ABORT, 'economic evidence is append-only'); END
            """)
            self.connection.execute("""
                CREATE TRIGGER IF NOT EXISTS economic_evidence_no_delete
                BEFORE DELETE ON economic_evidence
                BEGIN SELECT RAISE(ABORT, 'economic evidence is append-only'); END
            """)
            self.connection.commit()

    def append(
        self,
        *,
        canonical_symbol,
        broker_symbol,
        evidence_scope,
        evidence_type,
        value,
        unit,
        source,
        acquired_at_utc=None,
        valid_from_utc,
        valid_until_utc,
        currency=None,
        source_reference=None,
        original_content_sha256=None,
        verification_status="UNVERIFIED",
        verified_at_utc=None,
        verified_by=None,
        timeframe=None,
        from_currency=None,
        to_currency=None,
    ) -> EconomicEvidenceRecord:
        canonical_symbol = str(canonical_symbol).strip().upper() if isinstance(canonical_symbol, str) else ""
        broker_symbol = str(broker_symbol).strip() if isinstance(broker_symbol, str) else ""
        if not _SYMBOL_RE.fullmatch(canonical_symbol):
            raise EconomicEvidenceError("canonical_symbol has an invalid format")
        if not _BROKER_SYMBOL_RE.fullmatch(broker_symbol):
            raise EconomicEvidenceError("broker_symbol has an invalid format")
        if not isinstance(evidence_scope, str) or evidence_scope not in {
            "CURRENT_SNAPSHOT", "HISTORICAL"
        }:
            raise EconomicEvidenceError("evidence_scope is not supported")
        if not isinstance(evidence_type, str) or evidence_type not in _UNIT_BY_TYPE:
            raise EconomicEvidenceError("evidence_type is not supported")
        if not isinstance(unit, str) or unit not in _UNIT_BY_TYPE[evidence_type]:
            raise EconomicEvidenceError("unit is unknown for this evidence_type")
        if not isinstance(verification_status, str) or verification_status not in {
            "UNVERIFIED", "SOURCE_VERIFIED", "HISTORICAL_VERIFIED"
        }:
            raise EconomicEvidenceError("verification_status is not supported")
        if evidence_scope != "HISTORICAL" and verification_status == "HISTORICAL_VERIFIED":
            raise EconomicEvidenceError("current snapshots cannot be historical verified evidence")

        acquired = _utc_datetime(
            acquired_at_utc or datetime.now(timezone.utc), "acquired_at_utc"
        )
        valid_from = _utc_datetime(valid_from_utc, "valid_from_utc")
        valid_until = _utc_datetime(valid_until_utc, "valid_until_utc")
        verified_at = (
            _utc_datetime(verified_at_utc, "verified_at_utc")
            if verified_at_utc is not None else None
        )
        if valid_from > valid_until:
            raise EconomicEvidenceError("valid_from_utc must not follow valid_until_utc")
        if evidence_scope == "CURRENT_SNAPSHOT" and not (
            valid_from == acquired == valid_until
        ):
            raise EconomicEvidenceError(
                "current snapshot validity must equal its acquisition timestamp"
            )

        currency = _currency(currency, "currency")
        from_currency = _currency(from_currency, "from_currency")
        to_currency = _currency(to_currency, "to_currency")
        if unit in _CURRENCY_REQUIRED_UNITS and currency is None:
            raise EconomicEvidenceError("currency is required for this unit")
        if unit not in _CURRENCY_REQUIRED_UNITS and currency is not None:
            raise EconomicEvidenceError("currency is not applicable to this unit")
        if evidence_type == "currency_conversion":
            if from_currency is None or to_currency is None or from_currency == to_currency:
                raise EconomicEvidenceError("currency conversion requires distinct from/to currencies")
            if currency != to_currency:
                raise EconomicEvidenceError("conversion currency must match to_currency")
        elif from_currency is not None or to_currency is not None:
            raise EconomicEvidenceError("from/to currencies apply only to currency_conversion")

        if evidence_type in {"profit_currency", "account_currency"}:
            if not isinstance(value, str) or not _CURRENCY_RE.fullmatch(value):
                raise EconomicEvidenceError("currency evidence value must be a three-letter uppercase code")
            normalized_value = value
        elif evidence_type == "chart_price_basis":
            if not isinstance(value, str) or value not in {"BID", "LAST", "MID"}:
                raise EconomicEvidenceError("chart_price_basis value must be BID, LAST, or MID")
            normalized_value = value
        elif evidence_type == "quantity_unit":
            if not isinstance(value, str) or not _ENUM_VALUE_RE.fullmatch(value):
                raise EconomicEvidenceError("quantity_unit value has an invalid format")
            normalized_value = value
        elif unit in _NUMERIC_UNITS:
            normalized_value = _decimal_value(value, evidence_type)
        else:
            raise EconomicEvidenceError("value type is not supported")

        if timeframe is not None and (
            not isinstance(timeframe, str) or timeframe not in _TIMEFRAMES
        ):
            raise EconomicEvidenceError("timeframe is not supported")
        if timeframe is not None and evidence_type not in {"spread", "chart_price_basis"}:
            raise EconomicEvidenceError("timeframe applies only to market observations")

        source = _safe_label(source, "source")
        source_reference = _safe_label(source_reference, "source_reference", optional=True)
        verified_by = _safe_label(verified_by, "verified_by", optional=True)
        if original_content_sha256 is not None and (
            not isinstance(original_content_sha256, str)
            or not _SHA256_RE.fullmatch(original_content_sha256)
        ):
            raise EconomicEvidenceError("original_content_sha256 must be a SHA-256 hex digest")
        if not source_reference and not original_content_sha256:
            raise EconomicEvidenceError("source_reference or original_content_sha256 is required")
        if verification_status == "HISTORICAL_VERIFIED":
            if verified_at is None or not verified_by:
                raise EconomicEvidenceError(
                    "historical verification requires verified_at_utc and verified_by"
                )
            if verified_at < acquired:
                raise EconomicEvidenceError("verified_at_utc cannot precede acquisition")
        elif verified_at is not None or verified_by is not None:
            raise EconomicEvidenceError("verification metadata requires HISTORICAL_VERIFIED")

        fields = {
            "schema_version": STORE_SCHEMA_VERSION,
            "canonical_symbol": canonical_symbol,
            "broker_symbol": broker_symbol,
            "evidence_scope": evidence_scope,
            "evidence_type": evidence_type,
            "value": normalized_value,
            "unit": unit,
            "currency": currency,
            "source": source,
            "source_reference": source_reference,
            "acquired_at_utc": _iso_utc(acquired),
            "valid_from_utc": _iso_utc(valid_from),
            "valid_until_utc": _iso_utc(valid_until),
            "verification_status": verification_status,
            "verified_at_utc": _iso_utc(verified_at) if verified_at else None,
            "verified_by": verified_by,
            "original_content_sha256": original_content_sha256.lower()
            if original_content_sha256 else None,
            "timeframe": timeframe,
            "from_currency": from_currency,
            "to_currency": to_currency,
        }
        record_hash = compute_economic_evidence_record_hash(fields)
        evidence_id = str(uuid4())
        try:
            with self.connection:
                self.connection.execute(
                    f"""INSERT INTO {TABLE_NAME} (
                        evidence_id, schema_version, canonical_symbol, broker_symbol,
                        evidence_scope, evidence_type, value, unit, currency, source,
                        source_reference, acquired_at_utc, valid_from_utc, valid_until_utc,
                        verification_status, verified_at_utc, verified_by,
                        original_content_sha256, record_sha256, timeframe,
                        from_currency, to_currency
                    ) VALUES (
                        :evidence_id, :schema_version, :canonical_symbol, :broker_symbol,
                        :evidence_scope, :evidence_type, :value, :unit, :currency, :source,
                        :source_reference, :acquired_at_utc, :valid_from_utc, :valid_until_utc,
                        :verification_status, :verified_at_utc, :verified_by,
                        :original_content_sha256, :record_sha256, :timeframe,
                        :from_currency, :to_currency
                    )""",
                    {"evidence_id": evidence_id, **fields, "record_sha256": record_hash},
                )
        except sqlite3.IntegrityError as error:
            if (
                "record_sha256" in str(error)
                or "UNIQUE constraint failed" in str(error)
                or "append-only" in str(error)
            ):
                raise DuplicateEconomicEvidenceError(
                    "duplicate economic evidence record"
                ) from error
            raise EconomicEvidenceError("economic evidence violates store constraints") from error
        return self.get_record(evidence_id)

    def get_record(self, evidence_id: str) -> EconomicEvidenceRecord | None:
        row = self.connection.execute(
            f"SELECT * FROM {TABLE_NAME} WHERE evidence_id = ?", (evidence_id,)
        ).fetchone()
        return self._record_from_row(row) if row else None

    def list_records(self, *, canonical_symbol=None, evidence_type=None, evidence_scope=None):
        clauses = []
        params = []
        for column, value in (
            ("canonical_symbol", canonical_symbol.upper() if isinstance(canonical_symbol, str) else canonical_symbol),
            ("evidence_type", evidence_type),
            ("evidence_scope", evidence_scope),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.connection.execute(
            f"SELECT * FROM {TABLE_NAME} {where} ORDER BY sequence_id",
            params,
        ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def find_historical_evidence(self, *, canonical_symbol, evidence_type, at_utc):
        """Return all verified historical matches; never choose among conflicts."""
        at = _iso_utc(_utc_datetime(at_utc, "at_utc"))
        rows = self.connection.execute(
            f"""SELECT * FROM {TABLE_NAME}
                WHERE canonical_symbol = ? AND evidence_type = ?
                  AND evidence_scope = 'HISTORICAL'
                  AND verification_status = 'HISTORICAL_VERIFIED'
                  AND valid_from_utc <= ? AND valid_until_utc >= ?
                ORDER BY sequence_id""",
            (str(canonical_symbol).strip().upper(), evidence_type, at, at),
        ).fetchall()
        return [self._record_from_row(row) for row in rows]

    @staticmethod
    def _record_from_row(row) -> EconomicEvidenceRecord:
        def dt(column):
            value = row[column]
            return datetime.fromisoformat(value) if value else None

        return EconomicEvidenceRecord(
            evidence_id=row["evidence_id"],
            schema_version=row["schema_version"],
            canonical_symbol=row["canonical_symbol"],
            broker_symbol=row["broker_symbol"],
            evidence_scope=row["evidence_scope"],
            evidence_type=row["evidence_type"],
            value=row["value"],
            unit=row["unit"],
            currency=row["currency"],
            source=row["source"],
            source_reference=row["source_reference"],
            acquired_at_utc=dt("acquired_at_utc"),
            valid_from_utc=dt("valid_from_utc"),
            valid_until_utc=dt("valid_until_utc"),
            verification_status=row["verification_status"],
            verified_at_utc=dt("verified_at_utc"),
            verified_by=row["verified_by"],
            original_content_sha256=row["original_content_sha256"],
            record_sha256=row["record_sha256"],
            timeframe=row["timeframe"],
            from_currency=row["from_currency"],
            to_currency=row["to_currency"],
        )

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
