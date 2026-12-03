"""Isolated append-only audit journal for economic evidence reviews.

SQLite triggers protect against ordinary application UPDATE/DELETE operations.
This is not immutable storage against a filesystem/database administrator.
The journal records human decisions; it never promotes evidence or authorizes
EconomicModelV1, a strategy, Backtest, Portfolio, or trading.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3
from uuid import uuid4


JOURNAL_SCHEMA_VERSION = 1
PROTOCOL_VERSION = "ECONOMIC_EVIDENCE_VERIFICATION_V1"
REPORTS_TABLE = "verification_reports"
EVENTS_TABLE = "verification_events"
JOURNAL_TABLES = {REPORTS_TABLE, EVENTS_TABLE}

_SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_UUID_RE = re.compile(
    r"^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[1-8][a-fA-F0-9]{3}-"
    r"[89aAbB][a-fA-F0-9]{3}-[a-fA-F0-9]{12}$"
)
_SAFE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._:/#-]{0,199}$")
_SENSITIVE_RE = re.compile(
    r"(?i)(password|passwd|token|secret|login|account[_ -]?(?:number|no|id)|"
    r"authorization|bearer|api[_ -]?key|\b\d{6,}\b)"
)
_DECISIONS = {"REVIEW", "APPROVE", "REJECT", "REVOKE"}
_FORMAL_STATES = {
    "ACQUIRED_UNVERIFIED",
    "FORMAL_CHECK_INCOMPLETE",
    "FORMAL_CHECK_FAILED",
    "SOURCE_UNVERIFIABLE",
    "FORMALLY_CHECKED",
    "HISTORICAL_APPROVED",
    "CLAIMED_VERIFIED_UNSUPPORTED",
    "REJECTED",
    "REVOKED",
    "DUPLICATE_INPUT",
    "CONFLICTED",
    "CURRENT_SNAPSHOT_ONLY",
    "STRUCTURALLY_INVALID",
    "INVALID_REVIEW_CHECKLIST",
    "TARGET_PERIOD_REQUIRED",
    "OUTSIDE_TARGET_PERIOD",
    "APPROVAL_INCOMPLETE",
    "APPROVAL_NOT_APPENDED",
    "APPROVAL_METADATA_MISMATCH",
}


class EconomicEvidenceAuditJournalError(ValueError):
    """Base error for rejected audit journal operations."""


class DuplicateAuditJournalRecordError(EconomicEvidenceAuditJournalError):
    """Raised when an identical report or decision is appended twice."""


def _utc(value, field_name):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise EconomicEvidenceAuditJournalError(
                f"{field_name} must be ISO-8601"
            ) from error
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise EconomicEvidenceAuditJournalError(
            f"{field_name} must be timezone-aware"
        )
    try:
        if value.utcoffset() is None:
            raise EconomicEvidenceAuditJournalError(
                f"{field_name} must be timezone-aware"
            )
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError) as error:
        raise EconomicEvidenceAuditJournalError(f"{field_name} is invalid") from error


def _iso_utc(value):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _safe_identifier(value, field_name):
    if (
        not isinstance(value, str)
        or not _SAFE_ID_RE.fullmatch(value)
        or _SENSITIVE_RE.search(value)
    ):
        raise EconomicEvidenceAuditJournalError(
            f"{field_name} is missing, malformed, or potentially sensitive"
        )
    return value


def _safe_evidence_id(value):
    if isinstance(value, str) and _UUID_RE.fullmatch(value):
        return value
    return _safe_identifier(value, "evidence_id")


def _safe_hash(value, field_name):
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise EconomicEvidenceAuditJournalError(f"{field_name} must be SHA-256 hex")
    return value.lower()


def _safe_text(value, field_name, *, max_length=2000):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > max_length
        or _SENSITIVE_RE.search(value)
    ):
        raise EconomicEvidenceAuditJournalError(
            f"{field_name} is missing, too long, or potentially sensitive"
        )
    return value.strip()


def _canonical_json(value):
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise EconomicEvidenceAuditJournalError(
            "report payload must be finite JSON data"
        ) from error


def _sha256(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class EconomicEvidenceAuditJournal:
    """Persist verification reports and decisions in a separate SQLite file."""

    def __init__(self, database_path):
        if (
            database_path is None
            or not str(database_path).strip()
            or str(database_path).strip() == ":memory:"
        ):
            raise EconomicEvidenceAuditJournalError("an explicit SQLite path is required")
        self.database_path = str(database_path)
        self.connection = sqlite3.connect(self.database_path, timeout=5.0)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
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
        if tables and tables != JOURNAL_TABLES:
            raise EconomicEvidenceAuditJournalError(
                "database is not isolated for the economic evidence audit journal"
            )
        version = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
        if version not in {0, JOURNAL_SCHEMA_VERSION}:
            raise EconomicEvidenceAuditJournalError(
                f"unsupported audit-journal schema version: {version}"
            )
        if version == 0 and tables:
            raise EconomicEvidenceAuditJournalError(
                "unversioned audit-journal database is not supported"
            )
        if not tables:
            self.connection.executescript(f"""
                CREATE TABLE {REPORTS_TABLE} (
                    sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_id TEXT NOT NULL UNIQUE,
                    report_sha256 TEXT NOT NULL UNIQUE,
                    protocol_version TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE {EVENTS_TABLE} (
                    sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    evidence_id TEXT NOT NULL,
                    evidence_sha256 TEXT NOT NULL CHECK(length(evidence_sha256) = 64),
                    report_id TEXT NOT NULL REFERENCES {REPORTS_TABLE}(report_id),
                    report_sha256 TEXT NOT NULL CHECK(length(report_sha256) = 64),
                    formal_verification_result TEXT NOT NULL,
                    decision_type TEXT NOT NULL CHECK(decision_type IN ('REVIEW', 'APPROVE', 'REJECT', 'REVOKE')),
                    reviewer_id TEXT NOT NULL,
                    document_reference TEXT NOT NULL,
                    decision_at_utc TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    protocol_version TEXT NOT NULL,
                    decision_sha256 TEXT NOT NULL UNIQUE,
                    previous_event_sha256 TEXT,
                    event_sha256 TEXT NOT NULL UNIQUE
                );
                CREATE INDEX idx_verification_events_evidence
                    ON {EVENTS_TABLE}(evidence_id, sequence_id);
                CREATE TRIGGER reports_no_update BEFORE UPDATE ON {REPORTS_TABLE}
                    BEGIN SELECT RAISE(ABORT, 'verification reports are append-only'); END;
                CREATE TRIGGER reports_no_delete BEFORE DELETE ON {REPORTS_TABLE}
                    BEGIN SELECT RAISE(ABORT, 'verification reports are append-only'); END;
                CREATE TRIGGER events_no_update BEFORE UPDATE ON {EVENTS_TABLE}
                    BEGIN SELECT RAISE(ABORT, 'verification events are append-only'); END;
                CREATE TRIGGER events_no_delete BEFORE DELETE ON {EVENTS_TABLE}
                    BEGIN SELECT RAISE(ABORT, 'verification events are append-only'); END;
                PRAGMA user_version = {JOURNAL_SCHEMA_VERSION};
            """)
        else:
            expected_columns = {
                REPORTS_TABLE: {
                    "sequence_id", "report_id", "report_sha256", "protocol_version",
                    "recorded_at_utc", "payload_json",
                },
                EVENTS_TABLE: {
                    "sequence_id", "event_id", "evidence_id", "evidence_sha256",
                    "report_id", "report_sha256", "formal_verification_result",
                    "decision_type", "reviewer_id", "document_reference",
                    "decision_at_utc", "reason", "protocol_version", "decision_sha256",
                    "previous_event_sha256", "event_sha256",
                },
            }
            for table_name, required in expected_columns.items():
                columns = {
                    row["name"] for row in self.connection.execute(
                        f"PRAGMA table_info({table_name})"
                    )
                }
                if columns != required:
                    raise EconomicEvidenceAuditJournalError(
                        f"existing {table_name} schema is incomplete or unexpected"
                    )
            triggers = {
                row["name"]: row["sql"] or ""
                for row in self.connection.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type='trigger'"
                )
            }
            required_trigger_action = {
                "reports_no_update": "BEFORE UPDATE",
                "reports_no_delete": "BEFORE DELETE",
                "events_no_update": "BEFORE UPDATE",
                "events_no_delete": "BEFORE DELETE",
            }
            for name, required_action in required_trigger_action.items():
                definition = triggers.get(name, "").upper()
                if required_action not in definition:
                    raise EconomicEvidenceAuditJournalError(
                        "existing journal is missing append-only protection triggers"
                    )
                if "RAISE(ABORT" not in definition:
                    raise EconomicEvidenceAuditJournalError(
                        "existing journal append-only trigger is not fail-closed"
                    )

    def record_report(
        self, report_id, report, *, recorded_at_utc, protocol_version=PROTOCOL_VERSION
    ):
        report_id = _safe_identifier(report_id, "report_id")
        protocol_version = _safe_identifier(protocol_version, "protocol_version")
        recorded_at = _utc(recorded_at_utc, "recorded_at_utc")
        payload = report.to_dict() if hasattr(report, "to_dict") else report
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise EconomicEvidenceAuditJournalError(
                "report must contain a results list from the offline verifier"
            )
        if payload.get("protocol") != protocol_version:
            raise EconomicEvidenceAuditJournalError(
                "report protocol does not match protocol_version"
            )
        if payload.get("model_eligible") is not False:
            raise EconomicEvidenceAuditJournalError(
                "verification report cannot claim model eligibility"
            )
        for result in payload["results"]:
            if not isinstance(result, dict):
                raise EconomicEvidenceAuditJournalError("report result must be an object")
            _safe_evidence_id(result.get("evidence_id"))
            _safe_hash(result.get("record_sha256"), "report evidence hash")
            if result.get("model_eligible") is not False:
                raise EconomicEvidenceAuditJournalError(
                    "report result cannot claim model eligibility"
                )
        payload_json = _canonical_json(payload)
        report_hash = _sha256(payload_json)
        try:
            with self.connection:
                self.connection.execute(
                    f"INSERT INTO {REPORTS_TABLE} "
                    "(report_id, report_sha256, protocol_version, recorded_at_utc, payload_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (report_id, report_hash, protocol_version, _iso_utc(recorded_at), payload_json),
                )
        except sqlite3.IntegrityError as error:
            raise DuplicateAuditJournalRecordError(
                "report identifier or identical report payload already exists"
            ) from error
        return {"report_id": report_id, "report_sha256": report_hash}

    def append_event(
        self,
        *,
        evidence_id,
        evidence_sha256,
        report_id,
        report_sha256,
        formal_verification_result,
        decision_type,
        reviewer_id,
        document_reference,
        decision_at_utc,
        reason,
        protocol_version=PROTOCOL_VERSION,
    ):
        evidence_id = _safe_evidence_id(evidence_id)
        evidence_hash = _safe_hash(evidence_sha256, "evidence_sha256")
        report_id = _safe_identifier(report_id, "report_id")
        report_hash = _safe_hash(report_sha256, "report_sha256")
        reviewer_id = _safe_identifier(reviewer_id, "reviewer_id")
        document_reference = _safe_identifier(document_reference, "document_reference")
        reason = _safe_text(reason, "reason")
        protocol_version = _safe_identifier(protocol_version, "protocol_version")
        decision_at = _utc(decision_at_utc, "decision_at_utc")
        if not isinstance(decision_type, str) or decision_type not in _DECISIONS:
            raise EconomicEvidenceAuditJournalError("decision_type is unsupported")
        if (
            not isinstance(formal_verification_result, str)
            or formal_verification_result not in _FORMAL_STATES
        ):
            raise EconomicEvidenceAuditJournalError(
                "formal_verification_result is unsupported"
            )
        if decision_type == "APPROVE" and formal_verification_result not in {
            "FORMALLY_CHECKED", "HISTORICAL_APPROVED"
        }:
            raise EconomicEvidenceAuditJournalError(
                "APPROVE requires a matching FORMALLY_CHECKED or HISTORICAL_APPROVED "
                "report; this does not promote evidence"
            )

        report_row = self.connection.execute(
            f"SELECT report_sha256, protocol_version, payload_json FROM {REPORTS_TABLE} WHERE report_id = ?",
            (report_id,),
        ).fetchone()
        if report_row is None or report_row["report_sha256"] != report_hash:
            raise EconomicEvidenceAuditJournalError(
                "referenced verification report is missing or its hash does not match"
            )
        if report_row["protocol_version"] != protocol_version:
            raise EconomicEvidenceAuditJournalError(
                "event and report protocol versions do not match"
            )
        report_payload = json.loads(report_row["payload_json"])
        matching_results = [
            item for item in report_payload["results"]
            if item.get("evidence_id") == evidence_id
            and item.get("record_sha256", "").lower() == evidence_hash
        ]
        if not matching_results:
            raise EconomicEvidenceAuditJournalError(
                "report does not contain the referenced evidence id and hash"
            )
        if len(matching_results) != 1:
            raise EconomicEvidenceAuditJournalError(
                "report contains an ambiguous duplicate reference to this evidence"
            )
        if any(item.get("workflow_state") == formal_verification_result for item in matching_results) is False:
            raise EconomicEvidenceAuditJournalError(
                "formal result does not match the referenced report"
            )

        prior = self.connection.execute(
            f"SELECT decision_at_utc, event_sha256, evidence_sha256 FROM {EVENTS_TABLE} "
            "WHERE evidence_id = ? ORDER BY sequence_id DESC LIMIT 1",
            (evidence_id,),
        ).fetchone()
        if prior and prior["evidence_sha256"] != evidence_hash:
            raise EconomicEvidenceAuditJournalError(
                "evidence id is already bound to a different content hash"
            )
        if prior and decision_at < _utc(prior["decision_at_utc"], "stored decision timestamp"):
            raise EconomicEvidenceAuditJournalError(
                "decision timestamps must be appended in nondecreasing order per evidence"
            )
        previous_hash = prior["event_sha256"] if prior else None
        event_id = str(uuid4())
        decision_payload = {
            "evidence_id": evidence_id,
            "evidence_sha256": evidence_hash,
            "report_id": report_id,
            "report_sha256": report_hash,
            "formal_verification_result": formal_verification_result,
            "decision_type": decision_type,
            "reviewer_id": reviewer_id,
            "document_reference": document_reference,
            "decision_at_utc": _iso_utc(decision_at),
            "reason": reason,
            "protocol_version": protocol_version,
        }
        decision_hash = _sha256(_canonical_json(decision_payload))
        event_payload = {"event_id": event_id, **decision_payload, "previous_event_sha256": previous_hash}
        event_hash = _sha256(_canonical_json(event_payload))
        try:
            with self.connection:
                inserted = self.connection.execute(
                    f"INSERT INTO {EVENTS_TABLE} "
                    "(event_id, evidence_id, evidence_sha256, report_id, report_sha256, "
                    "formal_verification_result, decision_type, reviewer_id, document_reference, "
                    "decision_at_utc, reason, protocol_version, decision_sha256, "
                    "previous_event_sha256, event_sha256) "
                    "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? "
                    f"WHERE (SELECT event_sha256 FROM {EVENTS_TABLE} WHERE evidence_id = ? "
                    "ORDER BY sequence_id DESC LIMIT 1) IS ?",
                    (
                        event_id, evidence_id, evidence_hash, report_id, report_hash,
                        formal_verification_result, decision_type, reviewer_id,
                        document_reference, _iso_utc(decision_at), reason, protocol_version,
                        decision_hash, previous_hash, event_hash, evidence_id, previous_hash,
                    ),
                )
                if inserted.rowcount != 1:
                    raise EconomicEvidenceAuditJournalError("event chain head changed before append")
        except sqlite3.IntegrityError as error:
            raise DuplicateAuditJournalRecordError(
                "identical decision already exists or journal reference is invalid"
            ) from error
        return self.get_event(event_id)

    def list_reports(self):
        rows = self.connection.execute(
            f"SELECT * FROM {REPORTS_TABLE} ORDER BY sequence_id"
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def list_events(self, evidence_id=None):
        if evidence_id is None:
            rows = self.connection.execute(
                f"SELECT * FROM {EVENTS_TABLE} ORDER BY sequence_id"
            ).fetchall()
        else:
            evidence_id = _safe_evidence_id(evidence_id)
            rows = self.connection.execute(
                f"SELECT * FROM {EVENTS_TABLE} WHERE evidence_id = ? ORDER BY sequence_id",
                (evidence_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def get_event(self, event_id):
        if not isinstance(event_id, str) or not _UUID_RE.fullmatch(event_id):
            raise EconomicEvidenceAuditJournalError("event_id must be a generated UUID")
        row = self.connection.execute(
            f"SELECT * FROM {EVENTS_TABLE} WHERE event_id = ?", (event_id,)
        ).fetchone()
        return None if row is None else dict(row)

    def audit_evidence(self, evidence_id, evidence_sha256):
        evidence_id = _safe_evidence_id(evidence_id)
        evidence_hash = _safe_hash(evidence_sha256, "evidence_sha256")
        events = self.list_events(evidence_id)
        if any(item["evidence_sha256"] != evidence_hash for item in events):
            raise EconomicEvidenceAuditJournalError(
                "evidence id is associated with a different content hash"
            )
        issues = []
        decisions = []
        for event in events:
            decision = event["decision_type"]
            if decision != "REVIEW":
                if decision == "REVOKE" and "APPROVE" not in decisions:
                    issues.append("REVOKE_WITHOUT_PRIOR_APPROVAL")
                if decision == "APPROVE" and any(
                    prior in {"REJECT", "REVOKE"} for prior in decisions
                ):
                    issues.append("APPROVAL_AFTER_REJECTION_OR_REVOCATION")
                if decision == "REJECT" and "APPROVE" in decisions:
                    issues.append("REJECTION_AFTER_APPROVAL")
                decisions.append(decision)
        return {
            "evidence_id": evidence_id,
            "evidence_sha256": evidence_hash,
            "events": events,
            "decision_sequence": tuple(decisions),
            "consistency_issues": tuple(dict.fromkeys(issues)),
            "model_eligible": False,
        }

    def verify_integrity(self):
        """Check stored hashes and per-evidence event chains offline."""
        issues = []
        reports = self.connection.execute(
            f"SELECT * FROM {REPORTS_TABLE} ORDER BY sequence_id"
        ).fetchall()
        report_by_id = {}
        for row in reports:
            try:
                payload = json.loads(row["payload_json"])
                canonical = _canonical_json(payload)
                if canonical != row["payload_json"] or _sha256(canonical) != row["report_sha256"]:
                    issues.append(f"REPORT_HASH_MISMATCH:{row['report_id']}")
                if payload.get("protocol") != row["protocol_version"]:
                    issues.append(f"REPORT_PROTOCOL_MISMATCH:{row['report_id']}")
                report_by_id[row["report_id"]] = (row["report_sha256"], payload)
            except (json.JSONDecodeError, EconomicEvidenceAuditJournalError, AttributeError):
                issues.append(f"REPORT_PAYLOAD_INVALID:{row['report_id']}")

        previous_by_evidence = {}
        rows = self.connection.execute(
            f"SELECT * FROM {EVENTS_TABLE} ORDER BY sequence_id"
        ).fetchall()
        for row in rows:
            evidence_id = row["evidence_id"]
            previous = previous_by_evidence.get(evidence_id)
            decision_payload = {
                "evidence_id": evidence_id,
                "evidence_sha256": row["evidence_sha256"],
                "report_id": row["report_id"],
                "report_sha256": row["report_sha256"],
                "formal_verification_result": row["formal_verification_result"],
                "decision_type": row["decision_type"],
                "reviewer_id": row["reviewer_id"],
                "document_reference": row["document_reference"],
                "decision_at_utc": row["decision_at_utc"],
                "reason": row["reason"],
                "protocol_version": row["protocol_version"],
            }
            if row["previous_event_sha256"] != previous:
                issues.append(f"EVENT_CHAIN_LINK_MISMATCH:{row['event_id']}")
            if _sha256(_canonical_json(decision_payload)) != row["decision_sha256"]:
                issues.append(f"DECISION_HASH_MISMATCH:{row['event_id']}")
            event_payload = {
                "event_id": row["event_id"],
                **decision_payload,
                "previous_event_sha256": previous,
            }
            if _sha256(_canonical_json(event_payload)) != row["event_sha256"]:
                issues.append(f"EVENT_HASH_MISMATCH:{row['event_id']}")
            report_entry = report_by_id.get(row["report_id"])
            if report_entry is None or report_entry[0] != row["report_sha256"]:
                issues.append(f"EVENT_REPORT_REFERENCE_MISMATCH:{row['event_id']}")
            else:
                matching = [
                    item for item in report_entry[1].get("results", [])
                    if item.get("evidence_id") == evidence_id
                    and item.get("record_sha256") == row["evidence_sha256"]
                    and item.get("workflow_state") == row["formal_verification_result"]
                ]
                if len(matching) != 1:
                    issues.append(f"EVENT_REPORT_CONTENT_MISMATCH:{row['event_id']}")
            previous_by_evidence[evidence_id] = row["event_sha256"]
        return {
            "valid": not issues,
            "report_count": len(reports),
            "event_count": len(rows),
            "issues": tuple(issues),
            "model_eligible": False,
        }

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
