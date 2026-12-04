"""Offline review protocol for Economic Evidence Store records.

The verifier is read-only. It evaluates stored records alongside explicit
human review attestations and actions, returns an explanatory report, and
never writes verification status back to SQLite or feeds EconomicModelV1.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Iterable, Mapping

from Database.economic_evidence_store import (
    STORE_SCHEMA_VERSION,
    EconomicEvidenceRecord,
    compute_economic_evidence_record_hash,
    evidence_unit_requires_currency,
    is_supported_evidence_unit,
)


_HASH_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_QUANTITY_UNIT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._:/#_-]{0,199}$")
_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,31}$")
_BROKER_SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$")
_REVIEWER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._@-]{1,99}$")
_SENSITIVE_RE = re.compile(
    r"(?i)(password|passwd|token|secret|login|account[_ -]?(?:number|no|id)|"
    r"authorization|bearer|api[_ -]?key|\b\d{6,}\b)"
)
_ALLOWED_STORE_STATES = {"UNVERIFIED", "SOURCE_VERIFIED", "HISTORICAL_VERIFIED"}
_ALLOWED_SCOPES = {"CURRENT_SNAPSHOT", "HISTORICAL"}


def _as_utc(value, field_name):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError(f"{field_name} must be ISO-8601") from error
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _safe_reviewer(value):
    return (
        isinstance(value, str)
        and bool(_REVIEWER_RE.fullmatch(value))
        and not _SENSITIVE_RE.search(value)
    )


def _is_currency(value):
    return isinstance(value, str) and bool(_CURRENCY_RE.fullmatch(value))


@dataclass(frozen=True)
class VerificationChecklist:
    """Caller-supplied review findings; values are assertions, not proof."""

    source_authenticity_confirmed: bool | None
    source_reference_confirmed: bool | None
    content_hash_matches: bool | None
    symbol_mapping_confirmed: bool | None
    unit_confirmed: bool | None
    currency_confirmed: bool | None
    validity_period_confirmed: bool | None
    economic_method_confirmed: bool | None
    reviewed_by: str | None
    reviewed_at_utc: datetime | str | None
    historical_approval: bool = False
    approved_by: str | None = None
    approved_at_utc: datetime | str | None = None
    approval_reference: str | None = None


@dataclass(frozen=True)
class VerificationAction:
    """An externally recorded reject/revoke action for an evidence hash."""

    record_sha256: str
    action: str
    actor: str
    action_at_utc: datetime | str
    reason: str
    action_reference: str


@dataclass(frozen=True)
class EvidenceVerificationResult:
    evidence_id: str | None
    record_sha256: str | None
    canonical_symbol: str | None
    evidence_type: str | None
    workflow_state: str
    lifecycle_state: str
    target_period_coverage: str
    conflict_hashes: tuple[str, ...]
    reasons: tuple[str, ...]
    next_actions: tuple[str, ...]
    model_eligible: bool = False

    def to_dict(self):
        result = asdict(self)
        result["conflict_hashes"] = list(self.conflict_hashes)
        result["reasons"] = list(self.reasons)
        result["next_actions"] = list(self.next_actions)
        return result


@dataclass(frozen=True)
class EconomicEvidenceVerificationReport:
    reviewed_at_utc: datetime
    target_period: tuple[datetime, datetime] | None
    results: tuple[EvidenceVerificationResult, ...]

    def to_dict(self):
        return {
            "protocol": "ECONOMIC_EVIDENCE_VERIFICATION_V1",
            "reviewed_at_utc": self.reviewed_at_utc.isoformat(),
            "target_period": (
                [value.isoformat() for value in self.target_period]
                if self.target_period else None
            ),
            "results": [item.to_dict() for item in self.results],
            # This protocol is an offline report only, never a model feed.
            "model_eligible": False,
        }

    def render_text(self):
        lines = [
            "Economic Evidence Verification V1",
            f"Review time (UTC): {self.reviewed_at_utc.isoformat()}",
            f"Records reviewed: {len(self.results)}",
            "Model eligible: NO (offline review only)",
        ]
        for item in self.results:
            identity = item.record_sha256 or "invalid-record"
            lines.append(
                f"- {item.canonical_symbol or '?'} / {item.evidence_type or '?'} "
                f"[{identity[:12]}]: {item.workflow_state}; "
                f"lifecycle={item.lifecycle_state}; period={item.target_period_coverage}"
            )
            lines.extend(f"  Reason: {reason}" for reason in item.reasons)
            lines.extend(f"  Action: {action}" for action in item.next_actions)
        return "\n".join(lines)


class EconomicEvidenceVerifier:
    """Validate store records offline without persisting or promoting them."""

    _CHECK_FIELDS = (
        "source_authenticity_confirmed",
        "source_reference_confirmed",
        "symbol_mapping_confirmed",
        "unit_confirmed",
        "currency_confirmed",
        "validity_period_confirmed",
        "economic_method_confirmed",
    )

    def validate(
        self,
        records: Iterable[EconomicEvidenceRecord],
        *,
        reviewed_at_utc,
        target_period: tuple[datetime | str, datetime | str] | None = None,
        checklists: Mapping[str, VerificationChecklist] | None = None,
        actions: Iterable[VerificationAction] = (),
    ) -> EconomicEvidenceVerificationReport:
        reviewed_at = _as_utc(reviewed_at_utc, "reviewed_at_utc")
        if target_period is not None:
            if not isinstance(target_period, (tuple, list)) or len(target_period) != 2:
                raise ValueError("target_period must contain start and end timestamps")
            target_start, target_end = (
                _as_utc(target_period[0], "target_period.start"),
                _as_utc(target_period[1], "target_period.end"),
            )
            if target_start > target_end:
                raise ValueError("target_period start must not follow end")
            normalized_period = (target_start, target_end)
        else:
            normalized_period = None

        rows = list(records)
        if checklists is not None and not isinstance(checklists, Mapping):
            raise ValueError("checklists must map record hashes to VerificationChecklist")
        checklists = checklists or {}
        action_map = self._validate_actions(actions, reviewed_at)
        duplicate_hashes = self._find_duplicate_hashes(rows)
        conflicts = self._find_conflicts(rows)

        results = []
        for record in rows:
            results.append(self._evaluate_record(
                record,
                reviewed_at=reviewed_at,
                target_period=normalized_period,
                checklist=checklists.get(getattr(record, "record_sha256", None)),
                actions=action_map.get(getattr(record, "record_sha256", None), ()),
                duplicate=(getattr(record, "record_sha256", None) in duplicate_hashes),
                conflicts=conflicts.get(getattr(record, "record_sha256", None), ()),
            ))
        return EconomicEvidenceVerificationReport(
            reviewed_at_utc=reviewed_at,
            target_period=normalized_period,
            results=tuple(results),
        )

    @staticmethod
    def _validate_actions(actions, reviewed_at):
        action_map = {}
        for action in actions:
            if not isinstance(action, VerificationAction):
                raise ValueError("actions must contain VerificationAction records")
            if not isinstance(action.record_sha256, str) or not _HASH_RE.fullmatch(
                action.record_sha256
            ):
                raise ValueError("verification action has an invalid record hash")
            if not isinstance(action.action, str) or action.action not in {"REJECT", "REVOKE"}:
                raise ValueError("verification action must be REJECT or REVOKE")
            if not _safe_reviewer(action.actor):
                raise ValueError("verification action actor is missing or unsafe")
            if not isinstance(action.reason, str) or not action.reason.strip() or _SENSITIVE_RE.search(action.reason):
                raise ValueError("verification action requires a safe reason")
            if not isinstance(action.action_reference, str) or not action.action_reference.strip() or _SENSITIVE_RE.search(action.action_reference):
                raise ValueError("verification action requires a safe reference")
            action_at = _as_utc(action.action_at_utc, "action_at_utc")
            if action_at > reviewed_at:
                raise ValueError("verification action timestamp is in the future")
            normalized = VerificationAction(
                record_sha256=action.record_sha256.lower(),
                action=action.action,
                actor=action.actor,
                action_at_utc=action_at,
                reason=action.reason,
                action_reference=action.action_reference,
            )
            action_map.setdefault(normalized.record_sha256, []).append(normalized)
        return {key: tuple(value) for key, value in action_map.items()}

    @staticmethod
    def _find_duplicate_hashes(records):
        counts = {}
        for record in records:
            record_hash = getattr(record, "record_sha256", None)
            if isinstance(record_hash, str) and _HASH_RE.fullmatch(record_hash):
                normalized = record_hash.lower()
                counts[normalized] = counts.get(normalized, 0) + 1
        return {key for key, count in counts.items() if count > 1}

    @classmethod
    def _find_conflicts(cls, records):
        by_series = {}
        for record in records:
            if not isinstance(record, EconomicEvidenceRecord):
                continue
            if record.evidence_scope != "HISTORICAL":
                continue
            if (
                not isinstance(record.canonical_symbol, str)
                or not isinstance(record.evidence_type, str)
                or not isinstance(record.record_sha256, str)
                or not _HASH_RE.fullmatch(record.record_sha256)
                or (record.timeframe is not None and not isinstance(record.timeframe, str))
                or (record.from_currency is not None and not isinstance(record.from_currency, str))
                or (record.to_currency is not None and not isinstance(record.to_currency, str))
            ):
                continue
            try:
                start = _as_utc(record.valid_from_utc, "valid_from_utc")
                end = _as_utc(record.valid_until_utc, "valid_until_utc")
            except ValueError:
                continue
            key = (
                record.canonical_symbol,
                record.evidence_type,
                record.timeframe
                if record.evidence_type in {"spread", "chart_price_basis", "historical_price"}
                else None,
                record.from_currency if record.evidence_type == "currency_conversion" else None,
                record.to_currency if record.evidence_type == "currency_conversion" else None,
            )
            by_series.setdefault(key, []).append((record, start, end))

        conflicts = {}
        for series in by_series.values():
            for index, (left, left_start, left_end) in enumerate(series):
                for right, right_start, right_end in series[index + 1:]:
                    overlaps = left_start <= right_end and right_start <= left_end
                    differs = (
                        not cls._values_equivalent(left, right)
                        or left.unit != right.unit
                        or left.currency != right.currency
                        or left.broker_symbol != right.broker_symbol
                    )
                    if overlaps and differs:
                        conflicts.setdefault(left.record_sha256.lower(), set()).add(
                            right.record_sha256.lower()
                        )
                        conflicts.setdefault(right.record_sha256.lower(), set()).add(
                            left.record_sha256.lower()
                        )
        return {key: tuple(sorted(value)) for key, value in conflicts.items()}

    @staticmethod
    def _values_equivalent(left, right):
        if left.value == right.value:
            return True
        if left.unit in {"ISO4217", "enum"}:
            return False
        try:
            return Decimal(str(left.value)) == Decimal(str(right.value))
        except (InvalidOperation, TypeError, ValueError):
            return False

    def _evaluate_record(
        self, record, *, reviewed_at, target_period, checklist, actions, duplicate, conflicts
    ):
        reasons = []
        next_actions = []
        record_hash = getattr(record, "record_sha256", None)
        if isinstance(record_hash, str) and _HASH_RE.fullmatch(record_hash):
            record_hash = record_hash.lower()
        else:
            record_hash = None

        structural_reasons = self._structural_errors(record)
        if structural_reasons:
            workflow = "STRUCTURALLY_INVALID"
            reasons.extend(structural_reasons)
            next_actions.append("correct the source data and append a new record; do not edit this one")
            coverage = "UNKNOWN"
            lifecycle = "UNKNOWN"
        else:
            valid_from = _as_utc(record.valid_from_utc, "valid_from_utc")
            valid_until = _as_utc(record.valid_until_utc, "valid_until_utc")
            if record.evidence_scope == "CURRENT_SNAPSHOT":
                lifecycle = "CURRENT_SNAPSHOT_ONLY"
            elif reviewed_at < valid_from:
                lifecycle = "NOT_YET_VALID"
            elif reviewed_at > valid_until:
                lifecycle = "EXPIRED"
            else:
                lifecycle = "ACTIVE_AT_REVIEW"

            if target_period is None:
                coverage = "NOT_ASSESSED"
            elif valid_from <= target_period[0] and valid_until >= target_period[1]:
                coverage = "COVERED"
            elif valid_from <= target_period[1] and valid_until >= target_period[0]:
                coverage = "PARTIAL"
            else:
                coverage = "OUTSIDE"

            if any(action.action == "REVOKE" for action in actions):
                workflow = "REVOKED"
                reasons.extend(f"revoked: {action.reason}" for action in actions if action.action == "REVOKE")
                next_actions.append("retain the revocation action and append replacement evidence only after a fresh review")
            elif any(action.action == "REJECT" for action in actions):
                workflow = "REJECTED"
                reasons.extend(f"rejected: {action.reason}" for action in actions if action.action == "REJECT")
                next_actions.append("do not use this record; any correction must be a new appended record")
            elif duplicate:
                workflow = "DUPLICATE_INPUT"
                reasons.append("the same record hash appears more than once in the review batch")
                next_actions.append("deduplicate the review batch and preserve the original store rows")
            elif conflicts:
                workflow = "CONFLICTED"
                reasons.append("overlapping historical records disagree for this evidence series")
                reasons.extend(f"conflicting record hash: {item}" for item in conflicts)
                next_actions.append("resolve the source discrepancy; do not choose the latest record automatically")
            elif record.evidence_scope == "CURRENT_SNAPSHOT":
                workflow = "CURRENT_SNAPSHOT_ONLY"
                reasons.append("a current snapshot cannot establish historical terms")
                next_actions.append("obtain evidence whose effective interval covers the historical target")
            else:
                workflow, checklist_reasons, checklist_actions = self._review_state(
                    record, checklist, target_period, reviewed_at
                )
                reasons.extend(checklist_reasons)
                next_actions.extend(checklist_actions)

        return EvidenceVerificationResult(
            evidence_id=getattr(record, "evidence_id", None),
            record_sha256=record_hash,
            canonical_symbol=getattr(record, "canonical_symbol", None),
            evidence_type=getattr(record, "evidence_type", None),
            workflow_state=workflow,
            lifecycle_state=lifecycle,
            target_period_coverage=coverage,
            conflict_hashes=tuple(conflicts),
            reasons=tuple(dict.fromkeys(reasons)),
            next_actions=tuple(dict.fromkeys(next_actions)),
            model_eligible=False,
        )

    def _review_state(self, record, checklist, target_period, reviewed_at_utc):
        reasons = []
        next_actions = []
        if checklist is None:
            if record.verification_status == "HISTORICAL_VERIFIED":
                return (
                    "CLAIMED_VERIFIED_UNSUPPORTED",
                    ["store verification flag is not independent evidence of source authenticity or review"],
                    ["supply the documented review checklist and approval reference"],
                )
            return (
                "ACQUIRED_UNVERIFIED",
                ["no reviewer checklist was supplied"],
                ["inspect the original source and complete the verification checklist"],
            )
        if not isinstance(checklist, VerificationChecklist):
            return (
                "INVALID_REVIEW_CHECKLIST",
                ["checklist must be a VerificationChecklist"],
                ["provide a complete checklist without editing the evidence record"],
            )
        if not isinstance(checklist.historical_approval, bool):
            return (
                "INVALID_REVIEW_CHECKLIST",
                ["historical_approval must be an explicit boolean"],
                ["supply a valid review decision without changing the store record"],
            )

        if checklist.source_authenticity_confirmed is False:
            return (
                "SOURCE_UNVERIFIABLE",
                ["reviewer could not authenticate the originating source"],
                ["obtain evidence from an independently verifiable source"],
            )
        if checklist.source_authenticity_confirmed is not True:
            reasons.append("source authenticity has not been confirmed")
        for field in self._CHECK_FIELDS[1:]:
            value = getattr(checklist, field)
            if value is False:
                reasons.append(f"review check failed: {field}")
            elif value is not True:
                reasons.append(f"review check missing: {field}")

        if record.original_content_sha256:
            if checklist.content_hash_matches is not True:
                reasons.append("original content hash has not been confirmed against the inspected source")
        elif checklist.source_reference_confirmed is not True:
            reasons.append("no confirmed source reference is available")

        try:
            reviewed_at = _as_utc(checklist.reviewed_at_utc, "checklist.reviewed_at_utc")
        except ValueError:
            reviewed_at = None
        if not _safe_reviewer(checklist.reviewed_by) or reviewed_at is None:
            reasons.append("reviewer identity and timezone-aware review timestamp are required")
        elif reviewed_at > reviewed_at_utc:
            reasons.append("review timestamp is in the future")
        if any("review check failed" in reason for reason in reasons):
            return (
                "FORMAL_CHECK_FAILED",
                reasons,
                ["reject the record or correct the underlying source through a new append-only record"],
            )
        if reasons:
            return (
                "FORMAL_CHECK_INCOMPLETE",
                reasons,
                ["complete every source, symbol, unit, currency, validity, and method check"],
            )

        if not checklist.historical_approval:
            if record.verification_status == "HISTORICAL_VERIFIED":
                return (
                    "CLAIMED_VERIFIED_UNSUPPORTED",
                    ["formal checks are complete but the record's historical verified flag has no matching explicit approval"],
                    ["resolve approval metadata or append a corrected, independently reviewed record"],
                )
            return (
                "FORMALLY_CHECKED",
                ["formal checks are complete; historical approval has not been recorded"],
                ["request explicit historical approval; this verifier will not promote the record"],
            )

        if record.evidence_scope != "HISTORICAL":
            return (
                "CURRENT_SNAPSHOT_ONLY",
                ["current snapshots cannot be approved as historical evidence"],
                ["acquire period-valid historical evidence"],
            )
        if target_period is None:
            return (
                "TARGET_PERIOD_REQUIRED",
                ["historical approval requires an explicit target period"],
                ["supply the exact UTC trade or evaluation period"],
            )
        if not (
            record.valid_from_utc <= target_period[0]
            and record.valid_until_utc >= target_period[1]
        ):
            return (
                "OUTSIDE_TARGET_PERIOD",
                ["evidence validity does not cover the complete target period"],
                ["obtain period-valid evidence; do not extrapolate terms"],
            )
        if (
            not _safe_reviewer(checklist.approved_by)
            or checklist.approved_at_utc is None
            or not isinstance(checklist.approval_reference, str)
            or not checklist.approval_reference.strip()
            or _SENSITIVE_RE.search(checklist.approval_reference)
        ):
            return (
                "APPROVAL_INCOMPLETE",
                ["explicit approver, approval timestamp, and safe approval reference are required"],
                ["record the decision through the approved review process; do not infer approval"],
            )
        try:
            approved_at = _as_utc(checklist.approved_at_utc, "checklist.approved_at_utc")
        except ValueError:
            return (
                "APPROVAL_INCOMPLETE",
                ["approval timestamp is invalid"],
                ["supply a timezone-aware approval timestamp"],
            )
        if approved_at > reviewed_at_utc:
            return (
                "APPROVAL_INCOMPLETE",
                ["approval timestamp is in the future"],
                ["supply an approval that has actually occurred"],
            )
        if reviewed_at is None or approved_at < reviewed_at:
            return (
                "APPROVAL_INCOMPLETE",
                ["approval cannot precede the formal review"],
                ["correct the review/approval timestamps"],
            )
        if record.verification_status != "HISTORICAL_VERIFIED":
            return (
                "APPROVAL_NOT_APPENDED",
                ["approval was asserted but the immutable store record is not historically verified"],
                ["append a separately reviewed record through an authorized workflow; do not mutate this row"],
            )
        record_verified_at = _as_utc(record.verified_at_utc, "record.verified_at_utc")
        if (
            record.verified_by != checklist.approved_by
            or record_verified_at != approved_at
        ):
            return (
                "APPROVAL_METADATA_MISMATCH",
                ["store verification metadata does not match the explicit approval"],
                ["reconcile approval metadata using a new append-only record"],
            )
        return (
            "HISTORICAL_APPROVED",
            ["explicit checklist and historical approval match this record and target period"],
            ["retain the review artifacts; a separate integration decision is still required"],
        )

    @staticmethod
    def _structural_errors(record):
        if not isinstance(record, EconomicEvidenceRecord):
            return ["record is not an EconomicEvidenceRecord"]
        errors = []
        if record.schema_version != STORE_SCHEMA_VERSION:
            errors.append("unsupported record schema version")
        if not isinstance(record.evidence_scope, str) or record.evidence_scope not in _ALLOWED_SCOPES:
            errors.append("evidence scope is invalid")
        if not isinstance(record.verification_status, str) or record.verification_status not in _ALLOWED_STORE_STATES:
            errors.append("store verification state is invalid")
        if not isinstance(record.canonical_symbol, str) or not _SYMBOL_RE.fullmatch(record.canonical_symbol):
            errors.append("canonical symbol is invalid")
        if not isinstance(record.broker_symbol, str) or not _BROKER_SYMBOL_RE.fullmatch(record.broker_symbol):
            errors.append("broker symbol is invalid")
        if not is_supported_evidence_unit(record.evidence_type, record.unit):
            errors.append("evidence type or unit is unknown")
        if not isinstance(record.record_sha256, str) or not _HASH_RE.fullmatch(record.record_sha256):
            errors.append("record hash is invalid")
        if not isinstance(record.source, str) or not record.source.strip():
            errors.append("source is missing")
        if not record.source_reference and not record.original_content_sha256:
            errors.append("source reference and original content hash are both missing")
        if record.source_reference and (
            not isinstance(record.source_reference, str)
            or _SENSITIVE_RE.search(record.source_reference)
        ):
            errors.append("source reference is unsafe")
        if record.original_content_sha256 and (
            not isinstance(record.original_content_sha256, str)
            or not _HASH_RE.fullmatch(record.original_content_sha256)
        ):
            errors.append("original content hash is invalid")
        if not isinstance(record.source, str) or _SENSITIVE_RE.search(record.source):
            errors.append("source label is unsafe")
        try:
            acquired = _as_utc(record.acquired_at_utc, "acquired_at_utc")
            valid_from = _as_utc(record.valid_from_utc, "valid_from_utc")
            valid_until = _as_utc(record.valid_until_utc, "valid_until_utc")
            if valid_from > valid_until:
                errors.append("validity interval is reversed")
            if record.evidence_scope == "CURRENT_SNAPSHOT" and not (
                acquired == valid_from == valid_until
            ):
                errors.append("snapshot validity does not equal acquisition time")
        except (AttributeError, TypeError, ValueError):
            errors.append("acquisition/validity timestamps are invalid or timezone-naive")
        if record.currency is not None and not _is_currency(record.currency):
            errors.append("currency is invalid")
        if evidence_unit_requires_currency(record.unit) and record.currency is None:
            errors.append("currency required by the evidence unit is missing")
        if not evidence_unit_requires_currency(record.unit) and record.currency is not None:
            errors.append("currency is present for a unit that does not use one")
        if isinstance(record.evidence_type, str) and record.evidence_type in {"profit_currency", "account_currency"} and (
            not _is_currency(record.value)
        ):
            errors.append("currency-code value is invalid")
        if record.evidence_type == "chart_price_basis" and (
            not isinstance(record.value, str) or record.value not in {"BID", "LAST", "MID"}
        ):
            errors.append("chart price basis value is invalid")
        if record.evidence_type == "quantity_unit" and (
            not isinstance(record.value, str)
            or not _QUANTITY_UNIT_RE.fullmatch(record.value)
        ):
            errors.append("quantity unit value is invalid")
        if record.evidence_type == "currency_conversion":
            if (
                not _is_currency(record.from_currency)
                or not _is_currency(record.to_currency)
                or record.from_currency == record.to_currency
                or record.currency != record.to_currency
            ):
                errors.append("currency conversion direction or target currency is invalid")
        try:
            if not isinstance(record.unit, str) or record.unit not in {"ISO4217", "enum"}:
                number = Decimal(str(record.value))
                if not number.is_finite():
                    errors.append("numeric value is not finite")
                if isinstance(record.evidence_type, str) and record.evidence_type in {
                    "contract_size", "price_value_per_quantity", "tick_size",
                    "currency_conversion", "historical_price"
                } and number <= 0:
                    errors.append("numeric value must be positive for this evidence type")
                if isinstance(record.evidence_type, str) and record.evidence_type in {
                    "contract_size", "price_value_per_quantity", "tick_size", "tick_value",
                    "spread", "commission", "slippage", "currency_conversion",
                    "historical_price"
                } and number < 0:
                    errors.append("numeric value cannot be negative for this evidence type")
        except (InvalidOperation, TypeError, ValueError):
            errors.append("numeric value is invalid")
        if record.evidence_scope == "CURRENT_SNAPSHOT" and record.verification_status == "HISTORICAL_VERIFIED":
            errors.append("snapshot is incorrectly marked as historical verified")
        if record.verification_status == "HISTORICAL_VERIFIED":
            if not _safe_reviewer(record.verified_by):
                errors.append("historical verification actor is missing or unsafe")
            try:
                verified_at = _as_utc(record.verified_at_utc, "verified_at_utc")
                acquired_at = _as_utc(record.acquired_at_utc, "acquired_at_utc")
                if verified_at < acquired_at:
                    errors.append("verification timestamp precedes acquisition")
            except (AttributeError, TypeError, ValueError):
                errors.append("historical verification timestamp is missing or invalid")
        if not errors:
            fields = asdict(record)
            fields.pop("evidence_id", None)
            fields.pop("record_sha256", None)
            for key in (
                "acquired_at_utc", "valid_from_utc", "valid_until_utc", "verified_at_utc"
            ):
                if fields[key] is not None:
                    fields[key] = _as_utc(fields[key], key).isoformat(timespec="microseconds")
            if fields["original_content_sha256"]:
                fields["original_content_sha256"] = fields["original_content_sha256"].lower()
            try:
                expected_hash = compute_economic_evidence_record_hash(fields)
            except (TypeError, ValueError, OverflowError):
                errors.append("record contents cannot be safely hashed")
            else:
                if expected_hash != record.record_sha256.lower():
                    errors.append("record hash does not match the stored record contents")
        return errors
def _assess_journal_bound_historical_review_snapshot(
    records, *, journal, reviewed_at_utc,
    target_period, checklists
):
    """Reconcile historical review with the local audit journal.

    Local journal integrity is not independent source authentication.
    This function never promotes evidence or authorizes execution.
    """
    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
    )

    if not isinstance(journal, EconomicEvidenceAuditJournal):
        raise ValueError("HISTORICAL_JOURNAL_INVALID")

    if target_period is None:
        raise ValueError("HISTORICAL_TARGET_PERIOD_REQUIRED")

    reviewed_at = _as_utc(reviewed_at_utc, "reviewed_at_utc")
    rows = tuple(records)

    if not rows:
        raise ValueError("HISTORICAL_RECORDS_REQUIRED")

    integrity = journal.verify_integrity()
    if integrity.get("valid") is not True:
        raise ValueError("HISTORICAL_JOURNAL_INTEGRITY_FAILED")

    report = EconomicEvidenceVerifier().validate(
        rows,
        reviewed_at_utc=reviewed_at,
        target_period=target_period,
        checklists=checklists,
    )

    import json

    journal_reports = {
        item["report_id"]: item
        for item in journal.list_reports()
    }

    results = []

    for record, review in zip(rows, report.results, strict=True):
        if (
            review.workflow_state != "HISTORICAL_APPROVED"
            or review.target_period_coverage != "COVERED"
        ):
            raise ValueError("HISTORICAL_REVIEW_NOT_APPROVED")

        audit = journal.audit_evidence(
            record.evidence_id, record.record_sha256
        )

        if audit["consistency_issues"]:
            raise ValueError("HISTORICAL_JOURNAL_INCONSISTENT")

        decisions = audit["decision_sequence"]

        if any(item in {"REJECT", "REVOKE"} for item in decisions):
            raise ValueError("HISTORICAL_EVIDENCE_REJECTED_OR_REVOKED")

        approvals = [
            event for event in audit["events"]
            if event["decision_type"] == "APPROVE"
        ]

        if len(approvals) != 1:
            raise ValueError("HISTORICAL_JOURNAL_APPROVAL_REQUIRED")

        approval = approvals[0]
        checklist = checklists[record.record_sha256]

        if any(
            _as_utc(event["decision_at_utc"], "decision_at_utc")
            > reviewed_at
            for event in audit["events"]
        ):
            raise ValueError("HISTORICAL_JOURNAL_FUTURE_EVENT")

        if (
            approval["formal_verification_result"]
            != "HISTORICAL_APPROVED"
            or approval["reviewer_id"] != checklist.approved_by
            or approval["document_reference"]
            != checklist.approval_reference
            or _as_utc(
                approval["decision_at_utc"], "decision_at_utc"
            ) != _as_utc(
                checklist.approved_at_utc, "approved_at_utc"
            )
        ):
            raise ValueError("HISTORICAL_JOURNAL_APPROVAL_MISMATCH")

        stored_report = journal_reports.get(
            approval["report_id"]
        )

        if (
            stored_report is None
            or stored_report["report_sha256"]
            != approval["report_sha256"]
        ):
            raise ValueError("HISTORICAL_APPROVAL_REPORT_MISSING")

        payload = json.loads(stored_report["payload_json"])

        if (
            payload.get("protocol")
            != "ECONOMIC_EVIDENCE_VERIFICATION_V1"
            or payload.get("model_eligible") is not False
        ):
            raise ValueError("HISTORICAL_APPROVAL_REPORT_INVALID")

        period = payload.get("target_period")

        if not isinstance(period, list) or len(period) != 2:
            raise ValueError("HISTORICAL_APPROVAL_PERIOD_INVALID")

        approved_period = tuple(
            _as_utc(value, "approval_period")
            for value in period
        )

        if (
            approved_period[0] >= approved_period[1]
            or approved_period[0] > report.target_period[0]
            or approved_period[1] < report.target_period[1]
        ):
            raise ValueError("HISTORICAL_APPROVAL_PERIOD_NOT_COVERED")

        approved_at = _as_utc(
            approval["decision_at_utc"], "approval_decision_at"
        )

        report_reviewed_at = _as_utc(
            payload.get("reviewed_at_utc"), "approval_report_reviewed_at"
        )

        recorded_at = _as_utc(
            stored_report["recorded_at_utc"], "approval_report_recorded_at"
        )

        if not (
            report_reviewed_at <= recorded_at <= approved_at
        ):
            raise ValueError("HISTORICAL_APPROVAL_REPORT_CHRONOLOGY")

        matching = [
            item for item in payload["results"]
            if item.get("evidence_id") == record.evidence_id
            and item.get("record_sha256") == record.record_sha256
        ]

        if len(matching) != 1:
            raise ValueError("HISTORICAL_APPROVAL_REPORT_AMBIGUOUS")

        reconstructed = EconomicEvidenceVerifier().validate(
            [record],
            reviewed_at_utc=report_reviewed_at,
            target_period=approved_period,
            checklists={record.record_sha256: checklist},
        ).to_dict()

        if matching[0] != reconstructed["results"][0]:
            raise ValueError("HISTORICAL_APPROVAL_REPORT_CONTENT_MISMATCH")

        results.append({
            "evidence_id": record.evidence_id,
            "record_sha256": record.record_sha256,
            "approval_event_sha256": approval["event_sha256"],
            "approval_report_sha256": approval["report_sha256"],
            "workflow_state": review.workflow_state,
            "target_period_coverage": review.target_period_coverage,
        })

    if journal.verify_integrity() != integrity:
        raise ValueError("HISTORICAL_JOURNAL_CHANGED")

    return {
        "protocol": "PHX_HISTORICAL_JOURNAL_REVIEW_V1",
        "status": "PRELIMINARY",
        "target_period": tuple(
            value.isoformat() for value in report.target_period
        ),
        "records": tuple(results),
        "journal_integrity_verified": True,
        "journal_approval_reconciled": True,
        "approval_report_content_reconciled": True,
        "journal_read_snapshot_verified": True,
        "source_authenticated": False,
        "independent_custody_verified": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
    }

def assess_journal_bound_historical_review(
    records, *, journal, reviewed_at_utc,
    target_period, checklists
):
    """Assess local historical approvals in one SQLite read snapshot.

    This does not authenticate external sources or independent custody.
    """
    from Database.economic_evidence_audit_journal import (
        EconomicEvidenceAuditJournal,
    )

    if not isinstance(journal, EconomicEvidenceAuditJournal):
        raise ValueError("HISTORICAL_JOURNAL_INVALID")

    connection = journal.connection

    if connection.in_transaction:
        raise ValueError("HISTORICAL_JOURNAL_TRANSACTION_ACTIVE")

    connection.execute("BEGIN")

    try:
        return _assess_journal_bound_historical_review_snapshot(
            records,
            journal=journal,
            reviewed_at_utc=reviewed_at_utc,
            target_period=target_period,
            checklists=checklists,
        )
    finally:
        connection.rollback()

def canonical_historical_economic_payload(
    record, *, broker_id, server_id, account_profile_id,
    key_id, signed_at_utc, original_content
):
    """Bind historical economic claims to original content and scope."""
    import hashlib
    import json

    if type(record) is not EconomicEvidenceRecord:
        raise ValueError("HISTORICAL_SIGNATURE_RECORD_INVALID")

    if EconomicEvidenceVerifier._structural_errors(record):
        raise ValueError("HISTORICAL_SIGNATURE_RECORD_INVALID")

    if record.evidence_scope != "HISTORICAL":
        raise ValueError("HISTORICAL_SIGNATURE_SCOPE_INVALID")

    identities = {
        "broker_id": broker_id,
        "server_id": server_id,
        "account_profile_id": account_profile_id,
        "key_id": key_id,
        "source_id": record.source,
    }

    for value in identities.values():
        if (
            type(value) is not str
            or not re.fullmatch(r"[A-Za-z0-9_.:@-]{1,256}", value)
        ):
            raise ValueError("HISTORICAL_SIGNATURE_IDENTITY_INVALID")

    if type(original_content) is not bytes or not original_content:
        raise ValueError("HISTORICAL_ORIGINAL_CONTENT_REQUIRED")

    content_digest = hashlib.sha256(original_content).hexdigest()

    if (
        not record.original_content_sha256
        or record.original_content_sha256.lower() != content_digest
    ):
        raise ValueError("HISTORICAL_ORIGINAL_CONTENT_MISMATCH")

    signed_at = _as_utc(signed_at_utc, "signed_at_utc")

    payload = {
        "protocol": "PHX_HISTORICAL_ECONOMIC_SIGNATURE_V1",
        "purpose": "HISTORICAL_ECONOMIC_EVIDENCE",
        **identities,
        "schema_version": record.schema_version,
        "canonical_symbol": record.canonical_symbol,
        "broker_symbol": record.broker_symbol,
        "evidence_scope": record.evidence_scope,
        "evidence_type": record.evidence_type,
        "value": record.value,
        "unit": record.unit,
        "currency": record.currency,
        "source_reference": record.source_reference,
        "original_content_sha256": content_digest,
        "valid_from_utc": _as_utc(
            record.valid_from_utc, "valid_from_utc"
        ).isoformat(timespec="microseconds"),
        "valid_until_utc": _as_utc(
            record.valid_until_utc, "valid_until_utc"
        ).isoformat(timespec="microseconds"),
        "signed_at_utc": signed_at.isoformat(
            timespec="microseconds"
        ),
        "timeframe": record.timeframe,
        "from_currency": record.from_currency,
        "to_currency": record.to_currency,
    }

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def assess_historical_economic_signature(
    record, *, registry, broker_id, server_id,
    account_profile_id, key_id, signed_at_utc,
    assessed_at_utc, original_content, signature
):
    """Verify a historical signature against a declared registry key.

    This does not establish independent source authority,
    trusted signing time, or independent evidence custody.
    """
    import hashlib

    from cryptography.exceptions import (
        InvalidSignature,
        UnsupportedAlgorithm,
    )
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )
    from Core.mt5_broker_trust_registry import (
        BrokerTrustRegistry,
        TrustStatus,
    )

    if type(registry) is not BrokerTrustRegistry:
        raise ValueError("HISTORICAL_SIGNATURE_REGISTRY_INVALID")

    if type(signature) is not bytes or len(signature) != 64:
        raise ValueError("HISTORICAL_SIGNATURE_FORMAT_INVALID")

    payload = canonical_historical_economic_payload(
        record,
        broker_id=broker_id,
        server_id=server_id,
        account_profile_id=account_profile_id,
        key_id=key_id,
        signed_at_utc=signed_at_utc,
        original_content=original_content,
    )

    signed_at = _as_utc(signed_at_utc, "signed_at_utc")
    assessed_at = _as_utc(assessed_at_utc, "assessed_at_utc")
    acquired_at = _as_utc(record.acquired_at_utc, "acquired_at_utc")

    if not signed_at <= acquired_at <= assessed_at:
        raise ValueError("HISTORICAL_SIGNATURE_CHRONOLOGY_INVALID")

    trust = registry.resolve(
        source_id=record.source,
        key_id=key_id,
        server_id=server_id,
        now=signed_at,
    )

    if trust.status is not TrustStatus.DECLARED_KEY_MATCH:
        raise ValueError(trust.reason)

    key = trust.record

    if key is None:
        raise ValueError("HISTORICAL_SIGNATURE_KEY_MISSING")

    try:
        public_key = Ed25519PublicKey.from_public_bytes(
            key.public_key_bytes
        )
        public_key.verify(signature, payload)
    except InvalidSignature as error:
        raise ValueError(
            "HISTORICAL_SIGNATURE_VERIFICATION_FAILED"
        ) from error
    except (ValueError, TypeError, UnsupportedAlgorithm) as error:
        raise ValueError(
            "HISTORICAL_CRYPTOGRAPHIC_VERIFICATION_ERROR"
        ) from error

    return {
        "protocol": "PHX_HISTORICAL_ECONOMIC_SIGNATURE_V1",
        "status": "DECLARED_KEY_SIGNATURE_VALID",
        "evidence_id": record.evidence_id,
        "record_sha256": record.record_sha256,
        "source_id": record.source,
        "broker_id": broker_id,
        "server_id": server_id,
        "account_profile_id": account_profile_id,
        "key_id": key_id,
        "key_fingerprint": key.fingerprint,
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "signature_sha256": hashlib.sha256(signature).hexdigest(),
        "original_content_sha256": hashlib.sha256(
            original_content
        ).hexdigest(),
        "signed_at_utc": signed_at.isoformat(),
        "assessed_at_utc": assessed_at.isoformat(),
        "original_content_hash_verified": True,
        "declared_key_signature_verified": True,
        "trusted_signing_time_verified": False,
        "source_authority_verified": False,
        "source_authenticated": False,
        "independent_custody_verified": False,
        "journal_approval_reconciled": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

@dataclass(frozen=True, slots=True)
class HistoricalEconomicExpectedScope:
    """Caller-declared research scope, not an authority certificate."""

    source_id: str
    broker_id: str
    server_id: str
    account_profile_id: str
    canonical_symbol: str
    broker_symbol: str
    evidence_type: str
    key_id: str
    key_fingerprint: str
    target_start_utc: datetime
    target_end_utc: datetime


def assess_scope_bound_historical_signature(
    record, *, expected_scope, registry,
    broker_id, server_id, account_profile_id,
    key_id, signed_at_utc, assessed_at_utc,
    original_content, signature
):
    """Bind a verified signature to a separately declared scope.

    Scope matching and key pinning do not establish independent
    authority, trusted signing time, or independent custody.
    """
    import hmac

    if type(expected_scope) is not HistoricalEconomicExpectedScope:
        raise ValueError("HISTORICAL_EXPECTED_SCOPE_INVALID")

    if type(record) is not EconomicEvidenceRecord:
        raise ValueError("HISTORICAL_SIGNATURE_RECORD_INVALID")

    if EconomicEvidenceVerifier._structural_errors(record):
        raise ValueError("HISTORICAL_SIGNATURE_RECORD_INVALID")

    expected = expected_scope

    for value in (
        expected.source_id,
        expected.broker_id,
        expected.server_id,
        expected.account_profile_id,
        expected.canonical_symbol,
        expected.broker_symbol,
        expected.evidence_type,
        expected.key_id,
    ):
        if (
            type(value) is not str
            or not re.fullmatch(r"[A-Za-z0-9_.:@-]{1,256}", value)
        ):
            raise ValueError("HISTORICAL_EXPECTED_IDENTITY_INVALID")

    if (
        type(expected.key_fingerprint) is not str
        or not re.fullmatch(
            r"[0-9a-f]{64}", expected.key_fingerprint
        )
    ):
        raise ValueError("HISTORICAL_EXPECTED_KEY_PIN_INVALID")

    bindings = (
        ("SOURCE", record.source, expected.source_id),
        ("BROKER", broker_id, expected.broker_id),
        ("SERVER", server_id, expected.server_id),
        (
            "ACCOUNT_PROFILE",
            account_profile_id,
            expected.account_profile_id,
        ),
        (
            "CANONICAL_SYMBOL",
            record.canonical_symbol,
            expected.canonical_symbol,
        ),
        (
            "BROKER_SYMBOL",
            record.broker_symbol,
            expected.broker_symbol,
        ),
        (
            "EVIDENCE_TYPE",
            record.evidence_type,
            expected.evidence_type,
        ),
        ("KEY_ID", key_id, expected.key_id),
    )

    for label, actual, required in bindings:
        if type(actual) is not str or actual != required:
            raise ValueError(
                f"HISTORICAL_EXPECTED_{label}_MISMATCH"
            )

    start = _as_utc(
        expected.target_start_utc, "target_start_utc"
    )

    end = _as_utc(
        expected.target_end_utc, "target_end_utc"
    )

    assessed_at = _as_utc(
        assessed_at_utc, "assessed_at_utc"
    )

    if start >= end:
        raise ValueError("HISTORICAL_EXPECTED_PERIOD_INVALID")

    if end > assessed_at:
        raise ValueError("HISTORICAL_EXPECTED_PERIOD_IN_FUTURE")

    valid_from = _as_utc(
        record.valid_from_utc, "valid_from_utc"
    )

    valid_until = _as_utc(
        record.valid_until_utc, "valid_until_utc"
    )

    if not valid_from <= start < end <= valid_until:
        raise ValueError("HISTORICAL_EXPECTED_PERIOD_NOT_COVERED")

    result = assess_historical_economic_signature(
        record,
        registry=registry,
        broker_id=broker_id,
        server_id=server_id,
        account_profile_id=account_profile_id,
        key_id=key_id,
        signed_at_utc=signed_at_utc,
        assessed_at_utc=assessed_at_utc,
        original_content=original_content,
        signature=signature,
    )

    if not hmac.compare_digest(
        result["key_fingerprint"],
        expected.key_fingerprint,
    ):
        raise ValueError("HISTORICAL_EXPECTED_KEY_PIN_MISMATCH")

    return {
        **result,
        "scope_protocol": "PHX_HISTORICAL_EXPECTED_SCOPE_V1",
        "status": "DECLARED_SCOPE_SIGNATURE_VALID",
        "canonical_symbol": record.canonical_symbol,
        "broker_symbol": record.broker_symbol,
        "evidence_type": record.evidence_type,
        "target_period": (
            start.isoformat(),
            end.isoformat(),
        ),
        "declared_scope_matched": True,
        "declared_key_pin_matched": True,
        "target_period_covered": True,
        "independent_scope_authority_verified": False,
        "independent_key_pin_verified": False,
        "source_authority_verified": False,
        "source_authenticated": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

def assess_integrated_historical_economic_evidence(
    record, *, expected_scope, registry, journal,
    checklists, broker_id, server_id, account_profile_id,
    key_id, signed_at_utc, assessed_at_utc,
    original_content, signature
):
    """Combine declared signature scope and local journal approval.

    This is a preliminary assessment. It does not establish
    independent source authority, trusted signing time,
    independent custody, or authorization for model use.
    """
    import hashlib
    import json

    signature_result = assess_scope_bound_historical_signature(
        record,
        expected_scope=expected_scope,
        registry=registry,
        broker_id=broker_id,
        server_id=server_id,
        account_profile_id=account_profile_id,
        key_id=key_id,
        signed_at_utc=signed_at_utc,
        assessed_at_utc=assessed_at_utc,
        original_content=original_content,
        signature=signature,
    )

    target_start = _as_utc(
        expected_scope.target_start_utc,
        "target_start_utc",
    )

    target_end = _as_utc(
        expected_scope.target_end_utc,
        "target_end_utc",
    )

    assessed_at = _as_utc(
        assessed_at_utc,
        "assessed_at_utc",
    )

    journal_result = assess_journal_bound_historical_review(
        [record],
        journal=journal,
        reviewed_at_utc=assessed_at,
        target_period=(target_start, target_end),
        checklists=checklists,
    )

    if journal_result.get("journal_integrity_verified") is not True:
        raise ValueError(
            "HISTORICAL_INTEGRATED_JOURNAL_INTEGRITY_REQUIRED"
        )

    if journal_result.get("journal_read_snapshot_verified") is not True:
        raise ValueError(
            "HISTORICAL_INTEGRATED_JOURNAL_SNAPSHOT_REQUIRED"
        )

    if journal_result.get("approval_report_content_reconciled") is not True:
        raise ValueError(
            "HISTORICAL_INTEGRATED_APPROVAL_REPORT_REQUIRED"
        )

    approved_records = journal_result.get("records")

    if (
        not isinstance(approved_records, (tuple, list))
        or len(approved_records) != 1
    ):
        raise ValueError(
            "HISTORICAL_INTEGRATED_APPROVAL_AMBIGUOUS"
        )

    approval = approved_records[0]

    if (
        approval.get("evidence_id") != record.evidence_id
        or approval.get("record_sha256") != record.record_sha256
    ):
        raise ValueError(
            "HISTORICAL_INTEGRATED_RECORD_MISMATCH"
        )

    if tuple(journal_result.get("target_period", ())) != (
        target_start.isoformat(),
        target_end.isoformat(),
    ):
        raise ValueError(
            "HISTORICAL_INTEGRATED_PERIOD_MISMATCH"
        )

    if signature_result.get("record_sha256") != record.record_sha256:
        raise ValueError(
            "HISTORICAL_INTEGRATED_SIGNATURE_RECORD_MISMATCH"
        )

    result = {
        "protocol": "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V1",
        "status": "PRELIMINARY_INTEGRATED_EVIDENCE",
        "evidence_id": record.evidence_id,
        "record_sha256": record.record_sha256,
        "target_period": (
            target_start.isoformat(),
            target_end.isoformat(),
        ),
        "assessed_at_utc": assessed_at.isoformat(),
        "signature_assessment": signature_result,
        "journal_assessment": journal_result,
        "original_content_hash_verified": True,
        "declared_key_signature_verified": True,
        "declared_scope_matched": True,
        "declared_key_pin_matched": True,
        "target_period_covered": True,
        "journal_approval_reconciled": True,
        "journal_read_snapshot_verified": True,
        "independent_scope_authority_verified": False,
        "independent_key_pin_verified": False,
        "source_authority_verified": False,
        "source_authenticated": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return result

def assess_integrated_historical_economic_evidence_v2(
    record,
    *,
    expected_scope,
    registry,
    journal,
    checklists,
    broker_id,
    server_id,
    account_profile_id,
    key_id,
    signed_at_utc,
    assessed_at_utc,
    original_content,
    signature,
    authority_registry,
    authority_attestation,
    authority_signature,
):
    """Integrate V1 evidence with a declared authority attestation.

    This remains preliminary evidence. Independent trust anchor
    acquisition, revocation, trusted time and custody are not
    established by this assessment.
    """
    import hashlib
    import hmac
    import json

    from Core.mt5_broker_trust_registry import (
        assess_historical_authority_attestation,
    )

    v1 = assess_integrated_historical_economic_evidence(
        record,
        expected_scope=expected_scope,
        registry=registry,
        journal=journal,
        checklists=checklists,
        broker_id=broker_id,
        server_id=server_id,
        account_profile_id=account_profile_id,
        key_id=key_id,
        signed_at_utc=signed_at_utc,
        assessed_at_utc=assessed_at_utc,
        original_content=original_content,
        signature=signature,
    )

    assessed_at = _as_utc(
        assessed_at_utc, "assessed_at_utc"
    )

    authority = assess_historical_authority_attestation(
        authority_attestation,
        registry=authority_registry,
        signature=authority_signature,
        assessed_at_utc=assessed_at,
    )

    if (
        authority["status"]
        != "DECLARED_AUTHORITY_SIGNATURE_VALID"
    ):
        raise ValueError("HISTORICAL_AUTHORITY_NOT_VALID")

    bindings = (
        ("source_id", expected_scope.source_id),
        ("broker_id", expected_scope.broker_id),
        ("server_id", expected_scope.server_id),
        ("account_profile_id",
         expected_scope.account_profile_id),
        ("canonical_symbol",
         expected_scope.canonical_symbol),
        ("broker_symbol", expected_scope.broker_symbol),
        ("evidence_type", expected_scope.evidence_type),
        ("source_key_id", expected_scope.key_id),
    )

    for field, expected in bindings:
        if authority[field] != expected:
            raise ValueError(
                "HISTORICAL_AUTHORITY_SCOPE_MISMATCH:"
                + field
            )

    if not hmac.compare_digest(
        authority["source_key_fingerprint"],
        expected_scope.key_fingerprint,
    ):
        raise ValueError(
            "HISTORICAL_AUTHORITY_KEY_PIN_MISMATCH"
        )

    if not hmac.compare_digest(
        authority["source_key_fingerprint"],
        v1["signature_assessment"]["key_fingerprint"],
    ):
        raise ValueError(
            "HISTORICAL_AUTHORITY_ACTUAL_KEY_MISMATCH"
        )

    target_start = _as_utc(
        expected_scope.target_start_utc,
        "target_start_utc",
    )

    target_end = _as_utc(
        expected_scope.target_end_utc,
        "target_end_utc",
    )

    if not (
        authority_attestation.target_start_utc
        <= target_start
        < target_end
        <= authority_attestation.target_end_utc
    ):
        raise ValueError(
            "HISTORICAL_AUTHORITY_PERIOD_NOT_COVERED"
        )

    v1_payload = dict(v1)
    v1_digest = v1_payload.pop("assessment_sha256")

    def canonical_digest(payload):
        return hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            ).encode("ascii")
        ).hexdigest()

    if not hmac.compare_digest(
        v1_digest,
        canonical_digest(v1_payload),
    ):
        raise ValueError(
            "HISTORICAL_V1_ASSESSMENT_DIGEST_MISMATCH"
        )

    result = {
        "protocol":
            "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V2",
        "status":
            "PRELIMINARY_AUTHORITY_BOUND_EVIDENCE",
        "evidence_id": record.evidence_id,
        "record_sha256": record.record_sha256,
        "target_period": (
            target_start.isoformat(),
            target_end.isoformat(),
        ),
        "assessed_at_utc": assessed_at.isoformat(),
        "v1_assessment": v1,
        "v1_assessment_sha256": v1_digest,
        "authority_assessment": authority,
        "authority_attestation_sha256":
            authority["attestation_sha256"],
        "authority_assessment_sha256":
            canonical_digest(authority),
        "declared_authority_signature_verified": True,
        "declared_authority_scope_matched": True,
        "declared_authority_key_pin_matched": True,
        "declared_authority_period_covered": True,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_scope_authority_verified": False,
        "independent_key_pin_verified": False,
        "independent_revocation_status_verified": False,
        "source_authority_verified": False,
        "source_authenticated": False,
        "trusted_signing_time_verified": False,
        "independent_custody_verified": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    result["assessment_sha256"] = canonical_digest(result)

    return result



def assess_integrated_historical_economic_evidence_v3(
    record,
    *,
    expected_scope,
    registry,
    journal,
    checklists,
    broker_id,
    server_id,
    account_profile_id,
    key_id,
    signed_at_utc,
    assessed_at_utc,
    original_content,
    signature,
    authority_registry,
    authority_attestation,
    authority_signature,
    authority_acquisition,
    authority_key_document,
    responder_registry,
    expected_responder_id,
    expected_responder_key_id,
    expected_responder_fingerprint,
    revocation_evidence,
    revocation_signature,
    max_observation_age_seconds,
    timestamp_registry,
    expected_timestamp_authority_id,
    expected_timestamp_key_id,
    expected_timestamp_key_fingerprint,
    economic_timestamp,
    economic_timestamp_signature,
    attestation_timestamp,
    attestation_timestamp_signature,
    revocation_timestamp,
    revocation_timestamp_signature,
    max_timestamp_delay_seconds,
    custodian_registry,
    expected_custodian_id,
    expected_custodian_key_id,
    expected_custodian_fingerprint,
    expected_archive_id,
    expected_archive_object_id,
    custody_receipt,
    custody_manifest,
    custody_signature,
    minimum_retain_until_utc,
    revocation_store=None,
    require_revocation_checkpoint=False,
    revocation_checkpoint_request=None,
    revocation_checkpoint_evidence=None,
    revocation_checkpoint_signature=None,
    require_local_content_archive=False,
    local_content_archive=None,
    require_content_acquisition=False,
    content_acquisition=None,
):
    """Integrate declared historical evidence without granting trust.

    All assessments are recomputed from original inputs.
    Independent external authentication remains mandatory
    before model eligibility or operational authorization.
    """
    import hashlib
    import hmac
    import json

    from Core.mt5_broker_trust_registry import (
        assess_historical_authority_acquisition,
        assess_historical_authority_revocation,
        assess_historical_authority_timestamp,
        assess_historical_authority_custody,
        canonical_historical_authority_attestation,
        canonical_historical_authority_revocation,
        historical_signed_subject_sha256,
        HistoricalRevocationCheckpointRequest,
    )

    def digest(payload):
        return hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            ).encode("ascii")
        ).hexdigest()

    def require_equal(actual, expected, reason):
        if actual != expected:
            raise ValueError(reason)

    def verify_assessment(result, expected_status):
        require_equal(
            result["status"],
            expected_status,
            "HISTORICAL_V3_COMPONENT_STATUS_INVALID",
        )

        unsigned = dict(result)
        declared = unsigned.pop("assessment_sha256")

        if not hmac.compare_digest(
            declared,
            digest(unsigned),
        ):
            raise ValueError(
                "HISTORICAL_V3_COMPONENT_DIGEST_MISMATCH"
            )

        for field in (
            "source_authenticated",
            "model_eligible",
            "execution_authorized",
            "promotion_authorized",
            "release_authorized",
        ):
            if result.get(field) is not False:
                raise ValueError(
                    "HISTORICAL_V3_UNEXPECTED_AUTHORIZATION:"
                    + field
                )

        return declared

    assessed_at = _as_utc(
        assessed_at_utc, "assessed_at_utc"
    )

    signed_at = _as_utc(
        signed_at_utc, "signed_at_utc"
    )

    acquired_at = _as_utc(
        record.acquired_at_utc, "acquired_at_utc"
    )

    # B45C22N1 - Local original content reconciliation.
    from Database.historical_content_archive import (
        HistoricalContentArchive,
    )

    if type(require_local_content_archive) is not bool:
        raise ValueError(
            "HISTORICAL_V3_LOCAL_ARCHIVE_POLICY_INVALID"
        )

    local_archive_requested = (
        require_local_content_archive
        or local_content_archive is not None
    )

    local_archive_assessment = None

    if local_archive_requested:

        if local_content_archive is None:
            raise ValueError(
                "HISTORICAL_V3_LOCAL_ARCHIVE_REQUIRED"
            )

        if type(local_content_archive) is not (
            HistoricalContentArchive
        ):
            raise ValueError(
                "HISTORICAL_V3_LOCAL_ARCHIVE_INVALID"
            )

        if type(original_content) is not bytes:
            raise ValueError(
                "HISTORICAL_V3_LOCAL_CONTENT_INVALID"
            )

        content_digest = hashlib.sha256(
            original_content
        ).hexdigest()

        require_equal(
            content_digest,
            record.original_content_sha256,
            "HISTORICAL_V3_LOCAL_CONTENT_DIGEST_MISMATCH",
        )

        archived_content = (
            local_content_archive.retrieve(
                record.original_content_sha256
            )
        )

        if type(archived_content) is not bytes:
            raise ValueError(
                "HISTORICAL_V3_LOCAL_ARCHIVED_CONTENT_INVALID"
            )

        if not hmac.compare_digest(
            archived_content,
            original_content,
        ):
            raise ValueError(
                "HISTORICAL_V3_LOCAL_ARCHIVED_CONTENT_MISMATCH"
            )

        local_archive_assessment = {
            "protocol":
                "PHX_HISTORICAL_LOCAL_CONTENT_RECONCILIATION_V1",
            "status":
                "PRELIMINARY_LOCAL_CONTENT_RECONCILED",
            "evidence_id": record.evidence_id,
            "record_sha256": record.record_sha256,
            "original_content_sha256": content_digest,
            "content_size": len(archived_content),
            "assessed_at_utc": assessed_at.isoformat(),
            "local_content_retrieved": True,
            "local_content_digest_matched": True,
            "local_original_bytes_matched": True,
            "independent_archive_retrieval_verified": False,
            "independent_archive_immutability_verified": False,
            "independent_custody_verified": False,
            "source_authenticated": False,
            "model_eligible": False,
            "execution_authorized": False,
            "promotion_authorized": False,
            "release_authorized": False,
        }

        local_archive_assessment[
            "assessment_sha256"
        ] = digest(local_archive_assessment)

    # B45C22N4 - Declared content acquisition reconciliation.
    from Core.historical_evidence_acquisition import (
        AcquiredHistoricalContent,
        acquire_historical_content,
    )

    if type(require_content_acquisition) is not bool:
        raise ValueError(
            "HISTORICAL_V3_CONTENT_ACQUISITION_POLICY_INVALID"
        )

    content_acquisition_requested = (
        require_content_acquisition
        or content_acquisition is not None
    )

    content_acquisition_assessment = None

    if content_acquisition_requested:

        if content_acquisition is None:
            raise ValueError(
                "HISTORICAL_V3_CONTENT_ACQUISITION_REQUIRED"
            )

        if type(content_acquisition) is not (
            AcquiredHistoricalContent
        ):
            raise ValueError(
                "HISTORICAL_V3_CONTENT_ACQUISITION_INVALID"
            )

        if local_archive_assessment is None:
            raise ValueError(
                "HISTORICAL_V3_ACQUISITION_ARCHIVE_REQUIRED"
            )

        checked_acquisition = acquire_historical_content(
            acquisition_id=(
                content_acquisition.acquisition_id
            ),
            declared_source_id=(
                content_acquisition.declared_source_id
            ),
            source_reference=(
                content_acquisition.source_reference
            ),
            original_content=(
                content_acquisition.original_content
            ),
            acquired_at_utc=(
                content_acquisition.acquired_at_utc
            ),
            assessed_at_utc=(
                content_acquisition.assessed_at_utc
            ),
            expected_content_sha256=(
                content_acquisition.expected_content_sha256
            ),
        )

        if (
            checked_acquisition != content_acquisition
            or checked_acquisition.expected_digest_matched
            is not content_acquisition.expected_digest_matched
        ):
            raise ValueError(
                "HISTORICAL_V3_ACQUISITION_RESULT_MISMATCH"
            )

        require_equal(
            checked_acquisition.declared_source_id,
            record.source,
            "HISTORICAL_V3_ACQUISITION_SOURCE_MISMATCH",
        )

        require_equal(
            checked_acquisition.source_reference,
            record.source_reference,
            "HISTORICAL_V3_ACQUISITION_REFERENCE_MISMATCH",
        )

        require_equal(
            checked_acquisition.original_content_sha256,
            record.original_content_sha256,
            "HISTORICAL_V3_ACQUISITION_DIGEST_MISMATCH",
        )

        require_equal(
            checked_acquisition.acquired_at_utc,
            acquired_at,
            "HISTORICAL_V3_ACQUISITION_TIME_MISMATCH",
        )

        if not hmac.compare_digest(
            checked_acquisition.original_content,
            original_content,
        ):
            raise ValueError(
                "HISTORICAL_V3_ACQUISITION_BYTES_MISMATCH"
            )

        if not (
            signed_at
            <= checked_acquisition.acquired_at_utc
            <= checked_acquisition.assessed_at_utc
            <= assessed_at
        ):
            raise ValueError(
                "HISTORICAL_V3_ACQUISITION_CHRONOLOGY_INVALID"
            )

        valid_from = _as_utc(
            record.valid_from_utc,
            "valid_from_utc",
        )

        valid_until = _as_utc(
            record.valid_until_utc,
            "valid_until_utc",
        )

        if not (
            valid_from <= valid_until <= acquired_at
        ):
            raise ValueError(
                "HISTORICAL_V3_ACQUISITION_PERIOD_INVALID"
            )

        content_acquisition_assessment = {
            "protocol":
                "PHX_HISTORICAL_CONTENT_ACQUISITION_BINDING_V1",
            "status":
                "PRELIMINARY_DECLARED_CONTENT_ACQUISITION_BOUND",
            "evidence_id": record.evidence_id,
            "record_sha256": record.record_sha256,
            "acquisition_id":
                checked_acquisition.acquisition_id,
            "declared_source_id":
                checked_acquisition.declared_source_id,
            "source_reference":
                checked_acquisition.source_reference,
            "original_content_sha256":
                checked_acquisition.original_content_sha256,
            "expected_content_sha256":
                checked_acquisition.expected_content_sha256,
            "expected_digest_matched":
                checked_acquisition.expected_digest_matched,
            "content_size":
                checked_acquisition.content_size,
            "acquired_at_utc":
                checked_acquisition.acquired_at_utc.isoformat(),
            "acquisition_assessed_at_utc":
                checked_acquisition.assessed_at_utc.isoformat(),
            "assessed_at_utc":
                assessed_at.isoformat(),
            "local_archive_assessment_sha256":
                local_archive_assessment["assessment_sha256"],
            "declared_acquisition_revalidated": True,
            "declared_source_matched": True,
            "declared_reference_matched": True,
            "original_content_matched": True,
            "declared_acquisition_time_matched": True,
            "declared_chronology_valid": True,
            "independent_acquisition_verified": False,
            "trusted_acquisition_time_verified": False,
            "independent_custody_verified": False,
            "source_authenticated": False,
            "model_eligible": False,
            "execution_authorized": False,
            "promotion_authorized": False,
            "release_authorized": False,
        }

        content_acquisition_assessment[
            "assessment_sha256"
        ] = digest(content_acquisition_assessment)

    v2 = assess_integrated_historical_economic_evidence_v2(
        record,
        expected_scope=expected_scope,
        registry=registry,
        journal=journal,
        checklists=checklists,
        broker_id=broker_id,
        server_id=server_id,
        account_profile_id=account_profile_id,
        key_id=key_id,
        signed_at_utc=signed_at,
        assessed_at_utc=assessed_at,
        original_content=original_content,
        signature=signature,
        authority_registry=authority_registry,
        authority_attestation=authority_attestation,
        authority_signature=authority_signature,
    )

    v2_digest = verify_assessment(
        v2,
        "PRELIMINARY_AUTHORITY_BOUND_EVIDENCE",
    )

    authority = v2["authority_assessment"]

    authority_identity = (
        authority["authority_id"],
        authority["authority_key_id"],
        authority["authority_key_fingerprint"],
    )

    acquisition = assess_historical_authority_acquisition(
        authority_acquisition,
        registry=authority_registry,
        original_content=authority_key_document,
        assessed_at_utc=assessed_at,
    )

    acquisition_digest = verify_assessment(
        acquisition,
        "PRELIMINARY_DECLARED_ACQUISITION_RECONCILED",
    )

    require_equal(
        (
            acquisition["authority_id"],
            acquisition["authority_key_id"],
            acquisition["authority_key_fingerprint"],
        ),
        authority_identity,
        "HISTORICAL_V3_ACQUISITION_AUTHORITY_MISMATCH",
    )

    if (
        authority_acquisition.acquired_at_utc
        > authority_attestation.issued_at_utc
    ):
        raise ValueError(
            "HISTORICAL_V3_AUTHORITY_ACQUIRED_AFTER_ISSUANCE"
        )

    canonical_historical_authority_revocation(
        revocation_evidence
    )

    require_equal(
        (
            revocation_evidence.authority_id,
            revocation_evidence.authority_key_id,
            revocation_evidence.authority_key_fingerprint,
        ),
        authority_identity,
        "HISTORICAL_V3_REVOCATION_AUTHORITY_MISMATCH",
    )

    revocation = assess_historical_authority_revocation(
        revocation_evidence,
        authority_registry=authority_registry,
        responder_registry=responder_registry,
        expected_responder_id=expected_responder_id,
        expected_responder_key_id=expected_responder_key_id,
        expected_responder_fingerprint=(
            expected_responder_fingerprint
        ),
        signature=revocation_signature,
        assessed_at_utc=assessed_at,
        max_observation_age_seconds=(
            max_observation_age_seconds
        ),
        revocation_store=revocation_store,
    )

    revocation_digest = verify_assessment(
        revocation,
        "PRELIMINARY_DECLARED_GOOD_STATUS",
    )

    require_equal(
        (
            revocation["authority_id"],
            revocation["authority_key_id"],
            revocation["authority_key_fingerprint"],
        ),
        authority_identity,
        "HISTORICAL_V3_REVOCATION_AUTHORITY_MISMATCH",
    )

    if (
        revocation_evidence.observed_at_utc
        < authority_attestation.issued_at_utc
    ):
        raise ValueError(
            "HISTORICAL_V3_REVOCATION_PRECEDES_ATTESTATION"
        )

    source_resolution = registry.resolve(
        source_id=record.source,
        key_id=key_id,
        server_id=server_id,
        now=signed_at,
    )

    if source_resolution.status != "DECLARED_KEY_MATCH":
        raise ValueError(source_resolution.reason)

    source_key = source_resolution.record

    require_equal(
        source_key.fingerprint,
        expected_scope.key_fingerprint,
        "HISTORICAL_V3_SOURCE_PIN_MISMATCH",
    )

    authority_resolution = authority_registry.resolve(
        authority_id=authority_identity[0],
        key_id=authority_identity[1],
        assessed_at_utc=assessed_at,
    )

    if (
        authority_resolution["status"]
        != "DECLARED_ROOT_MATCH"
    ):
        raise ValueError(authority_resolution["reason"])

    authority_root = authority_resolution["root"]

    require_equal(
        authority_root.fingerprint,
        authority_identity[2],
        "HISTORICAL_V3_AUTHORITY_PIN_MISMATCH",
    )

    responder_resolution = responder_registry.resolve(
        authority_id=expected_responder_id,
        key_id=expected_responder_key_id,
        assessed_at_utc=assessed_at,
    )

    if (
        responder_resolution["status"]
        != "DECLARED_ROOT_MATCH"
    ):
        raise ValueError(responder_resolution["reason"])

    responder_root = responder_resolution["root"]

    require_equal(
        responder_root.fingerprint,
        expected_responder_fingerprint,
        "HISTORICAL_V3_RESPONDER_PIN_MISMATCH",
    )

    economic_payload = canonical_historical_economic_payload(
        record,
        broker_id=broker_id,
        server_id=server_id,
        account_profile_id=account_profile_id,
        key_id=key_id,
        signed_at_utc=signed_at,
        original_content=original_content,
    )

    attestation_payload = (
        canonical_historical_authority_attestation(
            authority_attestation
        )
    )

    revocation_payload = (
        canonical_historical_authority_revocation(
            revocation_evidence
        )
    )

    signature_assessment = v2[
        "v1_assessment"
    ]["signature_assessment"]

    require_equal(
        hashlib.sha256(economic_payload).hexdigest(),
        signature_assessment["payload_sha256"],
        "HISTORICAL_V3_ECONOMIC_PAYLOAD_MISMATCH",
    )

    require_equal(
        hashlib.sha256(signature).hexdigest(),
        signature_assessment["signature_sha256"],
        "HISTORICAL_V3_ECONOMIC_SIGNATURE_MISMATCH",
    )

    require_equal(
        hashlib.sha256(attestation_payload).hexdigest(),
        authority["attestation_sha256"],
        "HISTORICAL_V3_ATTESTATION_PAYLOAD_MISMATCH",
    )

    require_equal(
        hashlib.sha256(authority_signature).hexdigest(),
        authority["signature_sha256"],
        "HISTORICAL_V3_ATTESTATION_SIGNATURE_MISMATCH",
    )

    require_equal(
        hashlib.sha256(revocation_payload).hexdigest(),
        revocation["evidence_sha256"],
        "HISTORICAL_V3_REVOCATION_PAYLOAD_MISMATCH",
    )

    require_equal(
        hashlib.sha256(revocation_signature).hexdigest(),
        revocation["signature_sha256"],
        "HISTORICAL_V3_REVOCATION_SIGNATURE_MISMATCH",
    )

    timestamp_inputs = (
        (
            "economic",
            economic_timestamp,
            economic_timestamp_signature,
            "HISTORICAL_ECONOMIC_SIGNATURE",
            record.evidence_id,
            economic_payload,
            signature,
            source_key.public_key_bytes,
            signed_at,
        ),
        (
            "attestation",
            attestation_timestamp,
            attestation_timestamp_signature,
            "AUTHORITY_ATTESTATION",
            authority_attestation.attestation_id,
            attestation_payload,
            authority_signature,
            authority_root.public_key_bytes,
            authority_attestation.issued_at_utc,
        ),
        (
            "revocation",
            revocation_timestamp,
            revocation_timestamp_signature,
            "AUTHORITY_REVOCATION",
            revocation_evidence.evidence_id,
            revocation_payload,
            revocation_signature,
            responder_root.public_key_bytes,
            revocation_evidence.issued_at_utc,
        ),
    )

    timestamps = {}
    timestamp_digests = {}

    for (
        role,
        evidence,
        time_signature,
        subject_type,
        subject_id,
        subject_payload,
        subject_signature,
        subject_public_key,
        subject_signed_at,
    ) in timestamp_inputs:

        result = assess_historical_authority_timestamp(
            evidence,
            timestamp_registry=timestamp_registry,
            expected_timestamp_authority_id=(
                expected_timestamp_authority_id
            ),
            expected_timestamp_key_id=(
                expected_timestamp_key_id
            ),
            expected_timestamp_key_fingerprint=(
                expected_timestamp_key_fingerprint
            ),
            expected_subject_type=subject_type,
            expected_subject_id=subject_id,
            subject_payload=subject_payload,
            subject_signature=subject_signature,
            subject_public_key=subject_public_key,
            subject_signed_at_utc=subject_signed_at,
            timestamp_signature=time_signature,
            assessed_at_utc=assessed_at,
            max_timestamp_delay_seconds=(
                max_timestamp_delay_seconds
            ),
        )

        timestamp_digests[role] = verify_assessment(
            result,
            "PRELIMINARY_DECLARED_TIMESTAMP_BOUND",
        )

        timestamps[role] = result

    timestamp_ids = {
        result["timestamp_id"]
        for result in timestamps.values()
    }

    if len(timestamp_ids) != 3:
        raise ValueError(
            "HISTORICAL_V3_DUPLICATE_TIMESTAMP_ID"
        )

    custody = assess_historical_authority_custody(
        custody_receipt,
        custodian_registry=custodian_registry,
        expected_custodian_id=expected_custodian_id,
        expected_custodian_key_id=expected_custodian_key_id,
        expected_custodian_fingerprint=(
            expected_custodian_fingerprint
        ),
        expected_archive_id=expected_archive_id,
        expected_archive_object_id=expected_archive_object_id,
        expected_evidence_id=record.evidence_id,
        original_content=original_content,
        subject_payload=economic_payload,
        subject_signature=signature,
        producer_public_key=source_key.public_key_bytes,
        original_manifest=custody_manifest,
        receipt_signature=custody_signature,
        assessed_at_utc=assessed_at,
        minimum_retain_until_utc=minimum_retain_until_utc,
    )

    custody_digest = verify_assessment(
        custody,
        "PRELIMINARY_DECLARED_CUSTODY_RECEIPT_BOUND",
    )

    require_equal(
        custody["document_sha256"],
        record.original_content_sha256,
        "HISTORICAL_V3_CUSTODY_DOCUMENT_MISMATCH",
    )

    require_equal(
        custody["signed_subject_sha256"],
        historical_signed_subject_sha256(
            economic_payload,
            signature,
        ),
        "HISTORICAL_V3_CUSTODY_SUBJECT_MISMATCH",
    )

    require_equal(
        custody["signed_subject_sha256"],
        timestamps["economic"]["subject_sha256"],
        "HISTORICAL_V3_TIMESTAMP_CUSTODY_MISMATCH",
    )

    if not (
        signed_at
        <= custody_receipt.deposited_at_utc
        <= assessed_at
    ):
        raise ValueError(
            "HISTORICAL_V3_CUSTODY_CHRONOLOGY_INVALID"
        )

    if economic_timestamp.timestamped_at_utc > acquired_at:
        raise ValueError(
            "HISTORICAL_V3_ECONOMIC_TIMESTAMP_AFTER_ACQUISITION"
        )

    fingerprints = {
        "source": source_key.fingerprint,
        "authority": authority_root.fingerprint,
        "responder": responder_root.fingerprint,
        "timestamp": expected_timestamp_key_fingerprint,
        "custodian": custody["custodian_key_fingerprint"],
    }

    if len(set(fingerprints.values())) != 5:
        raise ValueError(
            "HISTORICAL_V3_ROLE_KEYS_NOT_SEPARATE"
        )

    # B45C20G4D2 - Optional strict checkpoint reconciliation.

    checkpoint_assessment = None
    checkpoint_digest = None

    if type(require_revocation_checkpoint) is not bool:
        raise ValueError(
            "HISTORICAL_V3_CHECKPOINT_POLICY_INVALID"
        )

    checkpoint_inputs = (
        revocation_checkpoint_request,
        revocation_checkpoint_evidence,
        revocation_checkpoint_signature,
    )

    checkpoint_requested = (
        require_revocation_checkpoint
        or any(
            item is not None
            for item in checkpoint_inputs
        )
    )

    if checkpoint_requested:

        if revocation_store is None:
            raise ValueError(
                "HISTORICAL_V3_CHECKPOINT_STORE_REQUIRED"
            )

        if any(
            item is None
            for item in checkpoint_inputs
        ):
            raise ValueError(
                "HISTORICAL_V3_CHECKPOINT_INPUTS_REQUIRED"
            )

        if (
            type(revocation_checkpoint_request)
            is not HistoricalRevocationCheckpointRequest
        ):
            raise ValueError(
                "HISTORICAL_V3_CHECKPOINT_REQUEST_INVALID"
            )

        request_payload = (
            revocation_checkpoint_request.request_payload()
        )

        require_equal(
            (
                request_payload["custodian_id"],
                request_payload["custodian_key_id"],
                request_payload[
                    "custodian_key_fingerprint"
                ],
            ),
            (
                expected_custodian_id,
                expected_custodian_key_id,
                expected_custodian_fingerprint,
            ),
            "HISTORICAL_V3_CHECKPOINT_CUSTODIAN_MISMATCH",
        )

        checkpoint_assessment = (
            revocation_checkpoint_request.consume(
                revocation_checkpoint_evidence,
                signature=revocation_checkpoint_signature,
                custodian_registry=custodian_registry,
                revocation_store=revocation_store,
            )
        )

        if (
            checkpoint_assessment.get(
                "external_confirmation_pending"
            ) is not False
        ):
            raise ValueError(
                "HISTORICAL_V3_CHECKPOINT_CONFIRMATION_PENDING"
            )

        checkpoint_digest = verify_assessment(
            checkpoint_assessment,
            "PRELIMINARY_DECLARED_CHECKPOINT_COHERENT",
        )

        require_equal(
            checkpoint_assessment[
                "local_checkpoint"
            ],
            checkpoint_assessment[
                "declared_checkpoint"
            ],
            "HISTORICAL_V3_CHECKPOINT_HEAD_MISMATCH",
        )

        if (
            checkpoint_assessment.get(
                "local_prefix_verified"
            ) is not True
            or checkpoint_assessment.get(
                "local_head_matches_declared"
            ) is not True
            or checkpoint_assessment.get(
                "pending_event_count"
            ) != 0
        ):
            raise ValueError(
                "HISTORICAL_V3_CHECKPOINT_INCOHERENT"
            )

        persistence = revocation.get(
            "local_revocation_persistence_receipt"
        )

        if (
            type(persistence) is not dict
            or persistence.get("declared_status") != "GOOD"
        ):
            raise ValueError(
                "HISTORICAL_V3_CHECKPOINT_RECEIPT_REQUIRED"
            )

        confirmed_head = checkpoint_assessment[
            "declared_checkpoint"
        ]

        # Conservative rule: the current GOOD event must
        # be the exact confirmed archive head.

        require_equal(
            persistence["sequence"],
            confirmed_head["event_count"],
            "HISTORICAL_V3_CHECKPOINT_EVENT_COUNT_MISMATCH",
        )

        require_equal(
            persistence["event_sha256"],
            confirmed_head["chain_head_sha256"],
            "HISTORICAL_V3_CHECKPOINT_EVENT_HASH_MISMATCH",
        )

        require_equal(
            persistence["evidence_sha256"],
            revocation["evidence_sha256"],
            "HISTORICAL_V3_CHECKPOINT_EVIDENCE_MISMATCH",
        )

        final_checkpoint = revocation_store.checkpoint(
            expected=confirmed_head
        )

        require_equal(
            final_checkpoint,
            confirmed_head,
            "HISTORICAL_V3_CHECKPOINT_CHANGED",
        )

    result = {
        "protocol":
            "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V3",
        "status":
            "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE",
        "evidence_id": record.evidence_id,
        "record_sha256": record.record_sha256,
        "target_period": v2["target_period"],
        "assessed_at_utc": assessed_at.isoformat(),
        "v2_assessment": v2,
        "v2_assessment_sha256": v2_digest,
        "acquisition_assessment": acquisition,
        "acquisition_assessment_sha256": acquisition_digest,
        "revocation_assessment": revocation,
        "revocation_assessment_sha256": revocation_digest,
        "timestamp_assessments": timestamps,
        "timestamp_assessment_sha256": timestamp_digests,
        "custody_assessment": custody,
        "custody_assessment_sha256": custody_digest,
        "declared_role_key_fingerprints": fingerprints,
        "declared_authority_provenance_reconciled": True,
        "declared_authority_revocation_reconciled": True,
        "declared_timestamp_chain_reconciled": True,
        "declared_custody_reconciled": True,
        "declared_cross_component_chronology_valid": True,
        "declared_role_keys_separate": True,
        "declared_original_materials_reconciled": True,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_scope_authority_verified": False,
        "independent_key_pin_verified": False,
        "independent_revocation_status_verified": False,
        "revocation_rollback_protection_verified": False,
        "trusted_signing_time_verified": False,
        "independent_archive_retrieval_verified": False,
        "independent_archive_immutability_verified": False,
        "independent_custody_verified": False,
        "independent_role_ownership_verified": False,
        "source_authority_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    if checkpoint_requested:
        result.update({
            "declared_revocation_checkpoint_reconciled": True,
            "revocation_checkpoint_assessment":
                checkpoint_assessment,
            "revocation_checkpoint_assessment_sha256":
                checkpoint_digest,
            "independent_checkpoint_current_verified": False,
        })

    if local_archive_requested:

        local_archive_digest = verify_assessment(
            local_archive_assessment,
            "PRELIMINARY_LOCAL_CONTENT_RECONCILED",
        )

        result.update({
            "local_original_content_reconciled": True,
            "local_content_archive_assessment":
                local_archive_assessment,
            "local_content_archive_assessment_sha256":
                local_archive_digest,
        })

    if content_acquisition_requested:

        content_acquisition_digest = verify_assessment(
            content_acquisition_assessment,
            "PRELIMINARY_DECLARED_CONTENT_ACQUISITION_BOUND",
        )

        require_equal(
            content_acquisition_assessment[
                "local_archive_assessment_sha256"
            ],
            result[
                "local_content_archive_assessment_sha256"
            ],
            "HISTORICAL_V3_ACQUISITION_ARCHIVE_DIGEST_MISMATCH",
        )

        result.update({
            "declared_content_acquisition_reconciled": True,
            "content_acquisition_assessment":
                content_acquisition_assessment,
            "content_acquisition_assessment_sha256":
                content_acquisition_digest,
            "trusted_acquisition_time_verified": False,
        })

    result["assessment_sha256"] = digest(result)

    return result


# ============================================================
# V10.5 B45C27B1 - Historical Economic Semantic Extraction
# ============================================================

@dataclass(frozen=True, slots=True)
class ExtractedHistoricalEconomicContent:
    """Immutable extracted claims, not authenticated evidence."""

    protocol: str
    source_id: str
    source_reference: str
    canonical_symbol: str
    broker_symbol: str
    evidence_scope: str
    evidence_type: str
    value: str
    unit: str
    currency: str | None
    valid_from_utc: datetime
    valid_until_utc: datetime
    timeframe: str | None
    from_currency: str | None
    to_currency: str | None
    original_content_sha256: str

    @property
    def source_authenticated(self):
        return False

    @property
    def independent_source_verified(self):
        return False

    @property
    def semantic_binding_verified(self):
        return False

    @property
    def model_eligible(self):
        return False

    @property
    def execution_authorized(self):
        return False

    @property
    def promotion_authorized(self):
        return False

    @property
    def release_authorized(self):
        return False


def extract_historical_economic_content(original_content):
    """Extract one explicitly versioned economic JSON claim.

    This parser does not infer missing data, authenticate a
    provider, or authorize economic model consumption.
    """
    import hashlib
    import json

    if (
        type(original_content) is not bytes
        or not original_content
        or len(original_content) > 65536
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_CONTENT_INVALID"
        )

    def unique_object(pairs):
        result = {}

        for key, value in pairs:
            if key in result:
                raise ValueError(
                    "HISTORICAL_SEMANTIC_DUPLICATE_FIELD"
                )

            result[key] = value

        return result

    def reject_number(value):
        raise ValueError(
            "HISTORICAL_SEMANTIC_JSON_NUMBER_FORBIDDEN"
        )

    try:
        document = json.loads(
            original_content.decode("utf-8", errors="strict"),
            object_pairs_hook=unique_object,
            parse_float=reject_number,
            parse_int=reject_number,
            parse_constant=reject_number,
        )
    except (
        UnicodeError,
        json.JSONDecodeError,
        RecursionError,
    ) as error:
        raise ValueError(
            "HISTORICAL_SEMANTIC_DOCUMENT_INVALID"
        ) from error

    required = {
        "protocol",
        "source_id",
        "source_reference",
        "canonical_symbol",
        "broker_symbol",
        "evidence_scope",
        "evidence_type",
        "value",
        "unit",
        "currency",
        "valid_from_utc",
        "valid_until_utc",
        "timeframe",
        "from_currency",
        "to_currency",
    }

    if type(document) is not dict:
        raise ValueError(
            "HISTORICAL_SEMANTIC_DOCUMENT_INVALID"
        )

    if set(document) != required:
        raise ValueError(
            "HISTORICAL_SEMANTIC_FIELDS_INVALID"
        )

    if document["protocol"] != (
        "PHX_HISTORICAL_ECONOMIC_CONTENT_V1"
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_PROTOCOL_UNSUPPORTED"
        )

    if document["evidence_scope"] != "HISTORICAL":
        raise ValueError(
            "HISTORICAL_SEMANTIC_SCOPE_INVALID"
        )

    for field in (
        "source_id",
        "canonical_symbol",
        "broker_symbol",
        "evidence_type",
        "unit",
    ):
        value = document[field]

        if (
            type(value) is not str
            or not re.fullmatch(
                r"[A-Za-z0-9_.:@/#-]{1,256}",
                value,
            )
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_IDENTITY_INVALID:"
                + field
            )

    if not re.fullmatch(
        r"[A-Za-z0-9_.:@-]{1,256}",
        document["source_id"],
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_SOURCE_INVALID"
        )

    if _SENSITIVE_RE.search(document["source_id"]):
        raise ValueError(
            "HISTORICAL_SEMANTIC_SOURCE_INVALID"
        )

    if not _SYMBOL_RE.fullmatch(
        document["canonical_symbol"]
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_SYMBOL_INVALID"
        )

    if not _BROKER_SYMBOL_RE.fullmatch(
        document["broker_symbol"]
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_BROKER_SYMBOL_INVALID"
        )

    reference = document["source_reference"]

    if (
        type(reference) is not str
        or not reference
        or len(reference) > 2048
        or reference != reference.strip()
        or not reference.isascii()
        or any(ord(char) < 32 or ord(char) == 127
               for char in reference)
        or _SENSITIVE_RE.search(reference)
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_REFERENCE_INVALID"
        )

    evidence_type = document["evidence_type"]
    unit = document["unit"]

    if not is_supported_evidence_unit(
        evidence_type, unit
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_UNIT_UNSUPPORTED"
        )

    currency = document["currency"]

    for field in (
        "currency",
        "from_currency",
        "to_currency",
    ):
        value = document[field]

        if value is not None and (
            type(value) is not str
            or not _CURRENCY_RE.fullmatch(value)
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_CURRENCY_INVALID:"
                + field
            )

    if evidence_unit_requires_currency(unit):
        if currency is None:
            raise ValueError(
                "HISTORICAL_SEMANTIC_CURRENCY_REQUIRED"
            )
    elif currency is not None:
        raise ValueError(
            "HISTORICAL_SEMANTIC_CURRENCY_UNEXPECTED"
        )

    if evidence_type == "currency_conversion":
        if (
            document["from_currency"] is None
            or document["to_currency"] is None
            or document["from_currency"]
            == document["to_currency"]
            or currency != document["to_currency"]
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_CONVERSION_INVALID"
            )
    elif (
        document["from_currency"] is not None
        or document["to_currency"] is not None
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_CONVERSION_UNEXPECTED"
        )

    timeframe = document["timeframe"]

    if timeframe is not None and (
        type(timeframe) is not str
        or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,32}", timeframe
        )
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_TIMEFRAME_INVALID"
        )

    value = document["value"]

    if (
        type(value) is not str
        or not value
        or len(value) > 200
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_VALUE_INVALID"
        )

    if unit == "ISO4217":
        if not _CURRENCY_RE.fullmatch(value):
            raise ValueError(
                "HISTORICAL_SEMANTIC_VALUE_INVALID"
            )

    elif unit == "enum":
        if evidence_type == "chart_price_basis":
            if value not in {"BID", "LAST", "MID"}:
                raise ValueError(
                    "HISTORICAL_SEMANTIC_VALUE_INVALID"
                )

        elif evidence_type == "quantity_unit":
            if not _QUANTITY_UNIT_RE.fullmatch(value):
                raise ValueError(
                    "HISTORICAL_SEMANTIC_VALUE_INVALID"
                )

        else:
            raise ValueError(
                "HISTORICAL_SEMANTIC_ENUM_UNSUPPORTED"
            )

    else:
        if not re.fullmatch(
            r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?",
            value,
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_DECIMAL_INVALID"
            )

        try:
            number = Decimal(value)
        except InvalidOperation as error:
            raise ValueError(
                "HISTORICAL_SEMANTIC_DECIMAL_INVALID"
            ) from error

        if not number.is_finite():
            raise ValueError(
                "HISTORICAL_SEMANTIC_DECIMAL_INVALID"
            )

        if evidence_type in {
            "contract_size",
            "price_value_per_quantity",
            "tick_size",
            "currency_conversion",
            "historical_price",
        } and number <= 0:
            raise ValueError(
                "HISTORICAL_SEMANTIC_POSITIVE_REQUIRED"
            )

        if evidence_type in {
            "contract_size",
            "price_value_per_quantity",
            "tick_size",
            "tick_value",
            "spread",
            "commission",
            "slippage",
            "currency_conversion",
            "historical_price",
        } and number < 0:
            raise ValueError(
                "HISTORICAL_SEMANTIC_NEGATIVE_FORBIDDEN"
            )

    timestamps = {}

    for field in (
        "valid_from_utc",
        "valid_until_utc",
    ):
        raw = document[field]

        if (
            type(raw) is not str
            or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
                r"T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                r"(?:\.[0-9]{1,6})?"
                r"(?:Z|\+00:00)",
                raw,
            )
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_TIMESTAMP_INVALID:"
                + field
            )

        timestamps[field] = _as_utc(raw, field)

    if (
        timestamps["valid_from_utc"]
        >= timestamps["valid_until_utc"]
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_PERIOD_INVALID"
        )

    return ExtractedHistoricalEconomicContent(
        **{
            **document,
            **timestamps,
        },
        original_content_sha256=hashlib.sha256(
            original_content
        ).hexdigest(),
    )


# ============================================================
# V10.5 B45C27C1 - Historical Economic Semantic Binding
# ============================================================

def assess_historical_semantic_binding(
    record, *, original_content, assessed_at_utc
):
    """Reconcile original economic content with a historical record.

    This is a preliminary semantic assessment only.

    It does not authenticate the external source, establish
    independent authority, authorize statistical inclusion,
    modify the evidence store, or authorize trading.
    """

    import hashlib
    import json
    import hmac

    from Database.economic_evidence_store import (
        _safe_label,
        _TIMEFRAMES,
    )

    if type(record) is not EconomicEvidenceRecord:
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_INVALID"
        )

    if (
        type(record.schema_version) is not int
        or record.schema_version != STORE_SCHEMA_VERSION
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_SCHEMA_INVALID"
        )

    if (
        type(record.evidence_id) is not str
        or not re.fullmatch(
            r"[A-Za-z0-9_.:@-]{1,256}",
            record.evidence_id,
        )
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_ID_INVALID"
        )

    if type(record.value) is not str:
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_VALUE_INVALID"
        )

    if (
        not record.value
        or len(record.value) > 200
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_VALUE_INVALID"
        )

    try:
        structural_errors = (
            EconomicEvidenceVerifier._structural_errors(
                record
            )
        )
    except (
        ValueError,
        TypeError,
        AttributeError,
        ArithmeticError,
    ) as error:
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_INVALID"
        ) from error

    if structural_errors:
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_INVALID"
        )

    if record.evidence_scope != "HISTORICAL":
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_SCOPE_INVALID"
        )

    if (
        type(assessed_at_utc) is not datetime
        or assessed_at_utc.tzinfo is not timezone.utc
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_ASSESSMENT_TIME_INVALID"
        )

    extracted = extract_historical_economic_content(
        original_content
    )

    if (
        type(record.original_content_sha256) is not str
        or not _HASH_RE.fullmatch(
            record.original_content_sha256
        )
        or not hmac.compare_digest(
            record.original_content_sha256.lower(),
            extracted.original_content_sha256,
        )
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_CONTENT_HASH_MISMATCH"
        )

    try:
        _safe_label(
            extracted.source_id,
            "source",
        )

        _safe_label(
            extracted.source_reference,
            "source_reference",
        )

    except ValueError as error:
        raise ValueError(
            "HISTORICAL_SEMANTIC_STORE_LABEL_INVALID"
        ) from error

    if extracted.timeframe is not None:

        if extracted.timeframe not in _TIMEFRAMES:
            raise ValueError(
                "HISTORICAL_SEMANTIC_STORE_TIMEFRAME_INVALID"
            )

        if extracted.evidence_type not in {
            "spread",
            "chart_price_basis",
        }:
            raise ValueError(
                "HISTORICAL_SEMANTIC_TIMEFRAME_SCOPE_INVALID"
            )

    comparisons = {
        "source": (
            record.source,
            extracted.source_id,
        ),
        "source_reference": (
            record.source_reference,
            extracted.source_reference,
        ),
        "canonical_symbol": (
            record.canonical_symbol,
            extracted.canonical_symbol,
        ),
        "broker_symbol": (
            record.broker_symbol,
            extracted.broker_symbol,
        ),
        "evidence_scope": (
            record.evidence_scope,
            extracted.evidence_scope,
        ),
        "evidence_type": (
            record.evidence_type,
            extracted.evidence_type,
        ),
        "unit": (
            record.unit,
            extracted.unit,
        ),
        "currency": (
            record.currency,
            extracted.currency,
        ),
        "timeframe": (
            record.timeframe,
            extracted.timeframe,
        ),
        "from_currency": (
            record.from_currency,
            extracted.from_currency,
        ),
        "to_currency": (
            record.to_currency,
            extracted.to_currency,
        ),
    }

    for field, values in comparisons.items():

        actual, expected = values

        if (
            type(actual) is not type(expected)
            or actual != expected
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_FIELD_MISMATCH:"
                + field
            )

    if extracted.unit in {"ISO4217", "enum"}:

        value_matches = (
            record.value == extracted.value
        )

        comparison_method = "EXACT_CODE"

    else:

        if not re.fullmatch(
            r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?",
            record.value,
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_RECORD_DECIMAL_INVALID"
            )

        try:
            actual_value = Decimal(record.value)
            expected_value = Decimal(extracted.value)

        except InvalidOperation as error:
            raise ValueError(
                "HISTORICAL_SEMANTIC_RECORD_DECIMAL_INVALID"
            ) from error

        if (
            not actual_value.is_finite()
            or not expected_value.is_finite()
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_RECORD_DECIMAL_INVALID"
            )

        value_matches = (
            actual_value == expected_value
        )

        comparison_method = "EXACT_DECIMAL"

    if not value_matches:
        raise ValueError(
            "HISTORICAL_SEMANTIC_VALUE_MISMATCH"
        )

    valid_from = _as_utc(
        record.valid_from_utc,
        "record.valid_from_utc",
    )

    valid_until = _as_utc(
        record.valid_until_utc,
        "record.valid_until_utc",
    )

    acquired_at = _as_utc(
        record.acquired_at_utc,
        "record.acquired_at_utc",
    )

    if (
        valid_from != extracted.valid_from_utc
        or valid_until != extracted.valid_until_utc
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_PERIOD_MISMATCH"
        )

    if acquired_at > assessed_at_utc:
        raise ValueError(
            "HISTORICAL_SEMANTIC_ACQUISITION_IN_FUTURE"
        )

    if record.verified_at_utc is not None:

        verified_at = _as_utc(
            record.verified_at_utc,
            "record.verified_at_utc",
        )

        if not (
            acquired_at <= verified_at <= assessed_at_utc
        ):
            raise ValueError(
                "HISTORICAL_SEMANTIC_VERIFICATION_TIME_INVALID"
            )

    result = {
        "protocol": (
            "PHX_HISTORICAL_ECONOMIC_SEMANTIC_BINDING_V1"
        ),
        "status": (
            "PRELIMINARY_SEMANTIC_CONTENT_RECONCILED"
        ),
        "content_protocol": extracted.protocol,
        "evidence_id": record.evidence_id,
        "record_sha256": record.record_sha256,
        "original_content_sha256": (
            extracted.original_content_sha256
        ),
        "source_id": extracted.source_id,
        "source_reference": extracted.source_reference,
        "canonical_symbol": extracted.canonical_symbol,
        "broker_symbol": extracted.broker_symbol,
        "evidence_scope": extracted.evidence_scope,
        "evidence_type": extracted.evidence_type,
        "extracted_value": extracted.value,
        "record_value": record.value,
        "value_comparison_method": comparison_method,
        "unit": extracted.unit,
        "currency": extracted.currency,
        "timeframe": extracted.timeframe,
        "from_currency": extracted.from_currency,
        "to_currency": extracted.to_currency,
        "valid_from_utc": valid_from.isoformat(
            timespec="microseconds"
        ),
        "valid_until_utc": valid_until.isoformat(
            timespec="microseconds"
        ),
        "acquired_at_utc": acquired_at.isoformat(
            timespec="microseconds"
        ),
        "assessed_at_utc": assessed_at_utc.isoformat(
            timespec="microseconds"
        ),
        "record_integrity_checked": True,
        "original_content_hash_verified": True,
        "semantic_fields_reconciled": True,
        "economic_value_reconciled": True,
        "validity_period_reconciled": True,
        "store_constraints_reconciled": True,
        "semantic_binding_verified": True,
        "independent_source_verified": False,
        "independent_acquisition_verified": False,
        "independent_authority_verified": False,
        "independent_custody_verified": False,
        "trusted_signing_time_verified": False,
        "source_authenticated": False,
        "model_eligible": False,
        "execution_authorized": False,
        "promotion_authorized": False,
        "release_authorized": False,
    }

    encoded = json.dumps(
        result,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")

    result["assessment_sha256"] = (
        hashlib.sha256(encoded).hexdigest()
    )

    return result


# ============================================================
# V10.5 B45C27D1
# Semantic Binding and Integrated Historical Evidence V3
# ============================================================

def assess_semantically_bound_historical_economic_evidence_v3(
    record,
    *,
    original_content,
    assessed_at_utc,
    **verification_inputs,
):
    """Require semantic reconciliation before V3 verification.

    Original content and economic values are reconciled locally.
    Existing V3 signature, authority, revocation, timestamp,
    acquisition and custody requirements are not replaced.

    This assessment does not establish independent source
    authenticity, model eligibility or trading authorization.
    """

    import hashlib
    import hmac
    import json

    def canonical_digest(payload):

        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")

        return hashlib.sha256(encoded).hexdigest()

    def verify_digest(assessment, reason):

        if type(assessment) is not dict:
            raise ValueError(reason)

        digest = assessment.get("assessment_sha256")

        if (
            type(digest) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise ValueError(reason)

        payload = dict(assessment)

        payload.pop("assessment_sha256")

        try:
            expected = canonical_digest(payload)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(reason) from error

        if not hmac.compare_digest(digest, expected):
            raise ValueError(reason)

        return digest

    semantic = assess_historical_semantic_binding(
        record,
        original_content=original_content,
        assessed_at_utc=assessed_at_utc,
    )

    semantic_digest = verify_digest(
        semantic,
        "HISTORICAL_SEMANTIC_ASSESSMENT_DIGEST_INVALID",
    )

    if (
        semantic.get("protocol")
        != "PHX_HISTORICAL_ECONOMIC_SEMANTIC_BINDING_V1"
        or semantic.get("status")
        != "PRELIMINARY_SEMANTIC_CONTENT_RECONCILED"
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_ASSESSMENT_INVALID"
        )

    semantic_positive_flags = (
        "record_integrity_checked",
        "original_content_hash_verified",
        "semantic_fields_reconciled",
        "economic_value_reconciled",
        "validity_period_reconciled",
        "store_constraints_reconciled",
        "semantic_binding_verified",
    )

    for field in semantic_positive_flags:

        if semantic.get(field) is not True:
            raise ValueError(
                "HISTORICAL_SEMANTIC_REQUIREMENT_FAILED:"
                + field
            )

    semantic_negative_flags = (
        "independent_source_verified",
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_custody_verified",
        "trusted_signing_time_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    )

    for field in semantic_negative_flags:

        if semantic.get(field) is not False:
            raise ValueError(
                "HISTORICAL_SEMANTIC_UNSAFE_STATE:"
                + field
            )

    if (
        semantic.get("evidence_id") != record.evidence_id
        or semantic.get("record_sha256") != record.record_sha256
        or semantic.get("original_content_sha256")
        != hashlib.sha256(original_content).hexdigest()
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_RECORD_BINDING_INVALID"
        )

    acquired_at = _as_utc(
        record.acquired_at_utc,
        "acquired_at_utc",
    )

    valid_until = _as_utc(
        record.valid_until_utc,
        "valid_until_utc",
    )

    if valid_until > acquired_at:
        raise ValueError(
            "HISTORICAL_SEMANTIC_PERIOD_AFTER_ACQUISITION"
        )

    integrated = (
        assess_integrated_historical_economic_evidence_v3(
            record,
            original_content=original_content,
            assessed_at_utc=assessed_at_utc,
            **verification_inputs,
        )
    )

    integrated_digest = verify_digest(
        integrated,
        "HISTORICAL_SEMANTIC_V3_DIGEST_INVALID",
    )

    if (
        integrated.get("protocol")
        != "PHX_HISTORICAL_INTEGRATED_EVIDENCE_V3"
        or integrated.get("status")
        != "PRELIMINARY_RECONCILED_HISTORICAL_EVIDENCE"
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_V3_ASSESSMENT_INVALID"
        )

    if (
        integrated.get("evidence_id") != record.evidence_id
        or integrated.get("record_sha256")
        != record.record_sha256
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_V3_RECORD_MISMATCH"
        )

    integrated_negative_flags = (
        "independent_acquisition_verified",
        "independent_authority_verified",
        "independent_scope_authority_verified",
        "independent_key_pin_verified",
        "independent_revocation_status_verified",
        "revocation_rollback_protection_verified",
        "trusted_signing_time_verified",
        "independent_archive_retrieval_verified",
        "independent_archive_immutability_verified",
        "independent_custody_verified",
        "independent_role_ownership_verified",
        "source_authority_verified",
        "source_authenticated",
        "model_eligible",
        "execution_authorized",
        "promotion_authorized",
        "release_authorized",
    )

    for field in integrated_negative_flags:

        if integrated.get(field) is not False:
            raise ValueError(
                "HISTORICAL_SEMANTIC_V3_UNSAFE_STATE:"
                + field
            )

    if (
        "independent_checkpoint_current_verified"
        in integrated
        and integrated["independent_checkpoint_current_verified"]
        is not False
    ):
        raise ValueError(
            "HISTORICAL_SEMANTIC_V3_CHECKPOINT_UNSAFE"
        )

    result = {
        "protocol": (
            "PHX_HISTORICAL_SEMANTIC_INTEGRATED_EVIDENCE_V1"
        ),
        "status": (
            "PRELIMINARY_SEMANTICALLY_RECONCILED_EVIDENCE"
        ),
        "evidence_id": record.evidence_id,
        "record_sha256": record.record_sha256,
        "original_content_sha256": (
            semantic["original_content_sha256"]
        ),
        "assessed_at_utc": assessed_at_utc.isoformat(
            timespec="microseconds"
        ),
        "semantic_assessment": semantic,
        "semantic_assessment_sha256": semantic_digest,
        "v3_assessment": integrated,
        "v3_assessment_sha256": integrated_digest,
        "semantic_binding_verified": True,
        "historical_period_before_acquisition": True,
        "integrated_v3_reconciled": True,
    }

    for field in (
        semantic_negative_flags
        + integrated_negative_flags
    ):
        result[field] = False

    result[
        "independent_checkpoint_current_verified"
    ] = False

    result["assessment_sha256"] = canonical_digest(
        result
    )

    return result
