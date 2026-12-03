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
