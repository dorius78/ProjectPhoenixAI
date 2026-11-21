"""Normalize explicitly supplied, synthetic MT5 history/position snapshots.

No terminal, broker, filesystem, or database access is performed here. The
adapter's content hashes are local digests, not broker authentication.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from typing import Any, Mapping

from Core.mt5_deal_evidence_verifier import (
    CloseEvidence,
    DealEvidence,
    DealVerificationResult,
    MT5DealEvidenceVerifier,
)


_ID_RE = re.compile(r"^[1-9][0-9]*$")


@dataclass(frozen=True)
class MT5HistorySnapshot:
    """Synthetic envelope and raw MT5-shaped mappings supplied by a caller."""

    close_id: str | None
    account_scope_id: str | None
    server_id: str | None
    position_identifier: str | int | None
    symbol: str | None
    initial_volume: Any
    history_deals: tuple[Mapping[str, Any], ...] | None
    positions: tuple[Mapping[str, Any], ...] | None
    snapshot_at_utc: Any
    history_complete_through_utc: Any = None
    position_snapshot_at_utc: Any = None
    expected_position_ticket: str | int | None = None
    expected_order_ticket: str | int | None = None
    request_id: str | int | None = None
    declared_closed_volume: Any = None
    declared_remaining_volume: Any = None
    broker_retcode: int | None = None


@dataclass(frozen=True)
class NormalizedDealMetadata:
    deal_ticket: str | int | None
    order_ticket: str | int | None
    position_identifier: str | int | None
    position_ticket: str | int | None
    deal_entry_raw: str | int | None
    deal_type_raw: str | int | None
    symbol: str | None
    volume: Decimal | None
    time_utc: str | None
    content_hash: str | None
    identity_context_source: str
    content_hash_origin: str


@dataclass(frozen=True)
class AdaptedHistoryEvidence:
    adapter_status: str
    close_evidence: CloseEvidence | None
    verification: DealVerificationResult | None
    normalized_deals: tuple[NormalizedDealMetadata, ...]
    snapshot_at_utc: str | None
    history_complete_through_utc: str | None
    position_snapshot_at_utc: str | None
    position_snapshot_status: str
    remaining_volume_source: str
    source_authenticity: str
    broker_close_verified: bool
    accounting_committable: bool
    economic_validated: bool
    issues: tuple[str, ...]


class MT5HistoryEvidenceAdapter:
    """Bridge synthetic MT5-shaped snapshots to the offline Step 3 verifier."""

    def __init__(self, verifier: MT5DealEvidenceVerifier | None = None):
        self._verifier = verifier or MT5DealEvidenceVerifier()
        if not isinstance(self._verifier, MT5DealEvidenceVerifier):
            raise TypeError("verifier must be an MT5DealEvidenceVerifier")

    def adapt(self, snapshot: MT5HistorySnapshot) -> AdaptedHistoryEvidence:
        if not isinstance(snapshot, MT5HistorySnapshot):
            raise TypeError("snapshot must be an MT5HistorySnapshot")
        issues: list[str] = []
        normalized_deals: list[NormalizedDealMetadata] = []
        deal_evidence: list[DealEvidence] = []
        unsupported = False
        conflicting = False
        incomplete = False

        snapshot_time = self._timestamp(snapshot.snapshot_at_utc)
        if snapshot_time is None:
            issues.append("SNAPSHOT_TIMESTAMP_INVALID_OR_MISSING")
            incomplete = True
        history_through = self._timestamp(snapshot.history_complete_through_utc)
        if snapshot.history_complete_through_utc is None:
            issues.append("HISTORY_COVERAGE_TIMESTAMP_MISSING")
            incomplete = True
        elif history_through is None:
            issues.append("HISTORY_COVERAGE_TIMESTAMP_INVALID")
            conflicting = True
        position_time = self._timestamp(snapshot.position_snapshot_at_utc)
        if snapshot.positions is not None:
            if snapshot.position_snapshot_at_utc is None:
                issues.append("POSITION_SNAPSHOT_TIMESTAMP_MISSING")
                incomplete = True
            elif position_time is None:
                issues.append("POSITION_SNAPSHOT_TIMESTAMP_INVALID")
                conflicting = True
        if snapshot_time is not None and history_through is not None and history_through > snapshot_time:
            issues.append("HISTORY_CUTOFF_AFTER_SNAPSHOT_TIMESTAMP")
            conflicting = True
        if snapshot_time is not None and position_time is not None and position_time > snapshot_time:
            issues.append("POSITION_SNAPSHOT_AFTER_ENVELOPE_TIMESTAMP")
            conflicting = True

        if snapshot.history_deals is None:
            issues.append("HISTORY_SNAPSHOT_UNAVAILABLE")
            incomplete = True
            raw_deals: tuple[Any, ...] = ()
        elif not isinstance(snapshot.history_deals, tuple):
            issues.append("HISTORY_DEALS_MUST_BE_IMMUTABLE_TUPLE")
            conflicting = True
            raw_deals = ()
        else:
            raw_deals = snapshot.history_deals
            if not raw_deals:
                issues.append("HISTORY_SNAPSHOT_EMPTY")
                incomplete = True

        for index, raw in enumerate(raw_deals):
            if not isinstance(raw, Mapping):
                issues.append(f"DEAL_RECORD_MALFORMED:{index}")
                conflicting = True
                continue
            deal_ticket = self._identifier(raw.get("ticket"))
            order_ticket = self._identifier(raw.get("order"))
            position_id = self._identifier(raw.get("position_id"))
            deal_position_ticket = self._identifier(raw.get("position_ticket"))
            volume = self._volume(raw.get("volume"))
            deal_time = self._deal_timestamp(raw)
            symbol = raw.get("symbol") if isinstance(raw.get("symbol"), str) and raw.get("symbol") else None
            entry_raw = self._enum_scalar(raw.get("entry"))
            type_raw = self._enum_scalar(raw.get("type"))
            if deal_ticket is None:
                issues.append(f"DEAL_TICKET_MISSING_OR_INVALID:{index}")
                incomplete = True
            if position_id is None:
                issues.append(f"DEAL_POSITION_IDENTIFIER_MISSING_OR_INVALID:{index}")
                conflicting = True
            if order_ticket is None:
                issues.append(f"DEAL_ORDER_TICKET_MISSING_OR_INVALID:{index}")
                incomplete = True
            if deal_position_ticket is None and raw.get("position_ticket") is not None:
                issues.append(f"DEAL_POSITION_TICKET_INVALID:{index}")
                conflicting = True
            if volume is None:
                issues.append(f"DEAL_VOLUME_MISSING_OR_INVALID:{index}")
                conflicting = True
            if deal_time is None:
                issues.append(f"DEAL_TIMESTAMP_INVALID_OR_MISSING:{index}")
                incomplete = True
            if symbol is None:
                issues.append(f"DEAL_SYMBOL_MISSING:{index}")
                incomplete = True
            if entry_raw is None:
                issues.append(f"DEAL_ENTRY_MISSING:{index}")
                unsupported = True

            raw_scope = raw.get("account_scope_id", snapshot.account_scope_id)
            raw_server = raw.get("server_id", snapshot.server_id)
            if raw_scope != snapshot.account_scope_id or raw_server != snapshot.server_id:
                issues.append(f"DEAL_ENVELOPE_IDENTITY_MISMATCH:{index}")
                conflicting = True

            if volume is None or deal_time is None:
                # Do not synthesize a verifier row with fabricated quantities
                # or timestamps when required raw fields are invalid.
                normalized_deals.append(NormalizedDealMetadata(
                    deal_ticket, order_ticket, position_id, deal_position_ticket,
                    entry_raw, type_raw, symbol, volume, deal_time,
                    None, "CALLER_SNAPSHOT_ENVELOPE", "NO_DIGEST_INVALID_RECORD",
                ))
                continue
            canonical_entry = self._canonical_entry(entry_raw)
            if canonical_entry is None or canonical_entry != "OUT":
                unsupported = True
                issues.append(f"DEAL_ENTRY_UNSUPPORTED:{index}")
            if history_through is not None and deal_time > history_through:
                issues.append(f"DEAL_AFTER_HISTORY_COVERAGE_CUTOFF:{index}")
                conflicting = True
            if snapshot_time is not None and deal_time > snapshot_time:
                issues.append(f"DEAL_AFTER_ENVELOPE_SNAPSHOT:{index}")
                conflicting = True
            if position_time is not None and deal_time > position_time:
                issues.append(f"DEAL_AFTER_POSITION_SNAPSHOT:{index}")
                conflicting = True

            content_material = {
                "account_scope_id": raw_scope,
                "server_id": raw_server,
                "position_identifier": position_id,
                "deal_ticket": deal_ticket,
                "order_ticket": order_ticket,
                "position_ticket": deal_position_ticket,
                "entry": entry_raw,
                "type": type_raw,
                "symbol": symbol,
                "volume": str(volume),
                "time_utc": deal_time,
            }
            content_hash = hashlib.sha256(self._canonical_json(content_material).encode("utf-8")).hexdigest()
            normalized_deals.append(NormalizedDealMetadata(
                deal_ticket, order_ticket, position_id, deal_position_ticket,
                entry_raw, type_raw, symbol, volume, deal_time,
                content_hash, "CALLER_SNAPSHOT_ENVELOPE",
                "ADAPTER_GENERATED_CONTENT_DIGEST_NOT_AUTHENTICATION",
            ))
            deal_evidence.append(DealEvidence(
                account_scope_id=raw_scope,
                server_id=raw_server,
                position_identifier=position_id,
                deal_ticket=deal_ticket,
                volume=volume,
                entry_type=canonical_entry or str(entry_raw),
                source_hash=content_hash,
                evidence_status="SYNTHETIC_UNVERIFIED",
                position_ticket=deal_position_ticket,
                order_ticket=order_ticket,
                symbol=symbol,
            ))

        if position_time is not None and history_through is None:
            issues.append("HISTORY_COVERAGE_END_REQUIRED_FOR_POSITION_RECONCILIATION")
            incomplete = True
        elif position_time is not None and history_through is not None and history_through < position_time:
            issues.append("HISTORY_DOES_NOT_COVER_POSITION_SNAPSHOT_TIME")
            incomplete = True

        position_status, matched_position, position_issues = self._match_position(snapshot, position_time)
        issues.extend(position_issues)
        if position_status in {"UNAVAILABLE", "UNMATCHABLE", "INVALID_SNAPSHOT"}:
            incomplete = True
        if position_status == "ABSENT":
            # An absent position is not a zero residual and does not prove a close.
            incomplete = True
        if position_status in {"AMBIGUOUS", "IDENTITY_CONFLICT", "SYMBOL_CONFLICT", "VOLUME_CONFLICT"}:
            conflicting = True

        remaining_source = "MISSING"
        declared_closed = self._volume(snapshot.declared_closed_volume, allow_zero=True)
        if snapshot.declared_closed_volume is not None and declared_closed is None:
            issues.append("DECLARED_CLOSED_VOLUME_INVALID")
            conflicting = True
        declared_remaining = self._volume(snapshot.declared_remaining_volume, allow_zero=True)
        if declared_remaining is not None:
            remaining_source = "CALLER_DECLARED"
        elif snapshot.declared_remaining_volume is not None:
            issues.append("DECLARED_REMAINING_VOLUME_INVALID")
            conflicting = True
        elif matched_position is not None:
            declared_remaining = self._volume(matched_position.get("volume"), allow_zero=True)
            remaining_source = "MATCHED_POSITION_SNAPSHOT"
            if declared_remaining is None:
                issues.append("POSITION_REMAINING_VOLUME_INVALID")
                conflicting = True

        position_ticket_present = {
            "MATCHED": True,
            "ABSENT": False,
        }.get(position_status)

        if snapshot.close_id is None:
            issues.append("CLOSE_ID_MISSING")
            conflicting = True
        for label, value in (
            ("EXPECTED_POSITION_TICKET", snapshot.expected_position_ticket),
            ("EXPECTED_ORDER_TICKET", snapshot.expected_order_ticket),
        ):
            if value is not None and self._identifier(value) is None:
                issues.append(f"{label}_INVALID")
                conflicting = True
        if snapshot.request_id is not None and (
            isinstance(snapshot.request_id, bool)
            or not isinstance(snapshot.request_id, (str, int))
            or (isinstance(snapshot.request_id, str) and not snapshot.request_id.strip())
            or (isinstance(snapshot.request_id, int) and snapshot.request_id <= 0)
        ):
            issues.append("REQUEST_ID_INVALID")
            conflicting = True
        normalized_initial = self._volume(snapshot.initial_volume)
        close_evidence = CloseEvidence(
            close_id=snapshot.close_id or "",
            account_scope_id=snapshot.account_scope_id,
            server_id=snapshot.server_id,
            position_identifier=snapshot.position_identifier,
            symbol=snapshot.symbol,
            initial_volume=(
                normalized_initial if normalized_initial is not None
                else snapshot.initial_volume
            ),
            deals=tuple(deal_evidence),
            expected_position_ticket=snapshot.expected_position_ticket,
            expected_order_ticket=snapshot.expected_order_ticket,
            request_id=snapshot.request_id,
            declared_closed_volume=declared_closed,
            declared_remaining_volume=declared_remaining,
            position_ticket_present=position_ticket_present,
            broker_retcode=snapshot.broker_retcode,
        )
        verification = self._verifier.verify(close_evidence)
        issues.extend(verification.issues)
        if verification.status == "CONFLICTING_EVIDENCE":
            conflicting = True
        elif verification.status == "UNSUPPORTED_DEAL_SEMANTICS":
            unsupported = True
        elif verification.status == "INCOMPLETE_EVIDENCE":
            incomplete = True

        if conflicting:
            adapter_status = "CONFLICTING_SNAPSHOT"
        elif unsupported:
            adapter_status = "UNSUPPORTED_SNAPSHOT"
        elif incomplete:
            adapter_status = "INCOMPLETE_SNAPSHOT"
        else:
            adapter_status = "ADAPTED"
        return AdaptedHistoryEvidence(
            adapter_status=adapter_status,
            close_evidence=close_evidence,
            verification=verification,
            normalized_deals=tuple(normalized_deals),
            snapshot_at_utc=snapshot_time,
            history_complete_through_utc=history_through,
            position_snapshot_at_utc=position_time,
            position_snapshot_status=position_status,
            remaining_volume_source=remaining_source,
            source_authenticity="NOT_AUTHENTICATED_OFFLINE",
            broker_close_verified=False,
            accounting_committable=False,
            economic_validated=False,
            issues=tuple(dict.fromkeys(issues)),
        )

    def _match_position(self, snapshot: MT5HistorySnapshot, position_time: str | None):
        if snapshot.positions is None:
            return "UNAVAILABLE", None, ["POSITION_SNAPSHOT_UNAVAILABLE"]
        if not isinstance(snapshot.positions, tuple):
            return "INVALID_SNAPSHOT", None, ["POSITIONS_MUST_BE_IMMUTABLE_TUPLE"]
        expected_id = self._identifier(snapshot.position_identifier)
        if expected_id is None:
            return "UNMATCHABLE", None, ["POSITION_SNAPSHOT_CANNOT_MATCH_WITHOUT_POSITION_IDENTIFIER"]
        matches = []
        saw_unmatchable = False
        for index, position in enumerate(snapshot.positions):
            if not isinstance(position, Mapping):
                return "INVALID_SNAPSHOT", None, [f"POSITION_RECORD_MALFORMED:{index}"]
            identifier = self._identifier(position.get("identifier"))
            if identifier is None:
                saw_unmatchable = True
                continue
            if identifier == expected_id:
                matches.append(position)
        if len(matches) > 1:
            return "AMBIGUOUS", None, ["MULTIPLE_POSITIONS_MATCH_POSITION_IDENTIFIER"]
        if not matches:
            state = "UNMATCHABLE" if saw_unmatchable and snapshot.positions else "ABSENT"
            issue = "POSITIONS_CONTAIN_NO_MATCHABLE_IDENTIFIER" if state == "UNMATCHABLE" else "POSITION_NOT_FOUND"
            return state, None, [issue]
        position = matches[0]
        issues: list[str] = []
        if position.get("account_scope_id", snapshot.account_scope_id) != snapshot.account_scope_id:
            return "IDENTITY_CONFLICT", None, ["POSITION_SCOPE_MISMATCH"]
        if position.get("server_id", snapshot.server_id) != snapshot.server_id:
            return "IDENTITY_CONFLICT", None, ["POSITION_SERVER_MISMATCH"]
        ticket = self._identifier(position.get("ticket"))
        expected_ticket = self._identifier(snapshot.expected_position_ticket)
        if expected_ticket is not None and ticket is None:
            return "INVALID_SNAPSHOT", position, ["POSITION_TICKET_MISSING"]
        if expected_ticket is not None and ticket != expected_ticket:
            return "IDENTITY_CONFLICT", None, ["POSITION_TICKET_MISMATCH"]
        if ticket is None:
            return "INVALID_SNAPSHOT", position, ["POSITION_TICKET_MISSING"]
        symbol = position.get("symbol")
        if snapshot.symbol is not None and symbol != snapshot.symbol:
            return "SYMBOL_CONFLICT", None, ["POSITION_SYMBOL_MISMATCH"]
        volume = self._volume(position.get("volume"))
        if volume is None or volume <= 0:
            return "VOLUME_CONFLICT", None, ["POSITION_VOLUME_INVALID"]
        if position_time is None:
            issues.append("POSITION_SNAPSHOT_TIME_MISSING")
        return ("MATCHED" if not issues else "INVALID_SNAPSHOT"), position, issues

    @staticmethod
    def _identifier(value: Any) -> str | int | None:
        if isinstance(value, bool) or isinstance(value, float) or value is None:
            return None
        text = str(value)
        if not _ID_RE.fullmatch(text):
            return None
        return text

    @staticmethod
    def _enum_scalar(value: Any) -> str | int | None:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (str, int)):
            return value
        return None

    @staticmethod
    def _volume(value: Any, *, allow_zero: bool = False) -> Decimal | None:
        if isinstance(value, bool) or value is None:
            return None
        # MT5-shaped snapshots often expose numeric volumes as binary floats.
        # Convert their explicit shortest decimal representation once, then do
        # all validation and aggregation with Decimal (never float arithmetic).
        try:
            result = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if not result.is_finite() or result < 0 or (not allow_zero and result == 0):
            return None
        return result

    @staticmethod
    def _canonical_entry(value: str | int | None) -> str | None:
        if not isinstance(value, str):
            return None
        normalized = value.strip().upper()
        if normalized in {"OUT", "DEAL_ENTRY_OUT"}:
            return "OUT"
        if normalized in {"IN", "INOUT", "OUT_BY", "DEAL_ENTRY_IN", "DEAL_ENTRY_INOUT", "DEAL_ENTRY_OUT_BY"}:
            return normalized.removeprefix("DEAL_ENTRY_")
        return normalized or None

    @staticmethod
    def _timestamp(value: Any) -> str | None:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, int):
            if value <= 0:
                return None
            try:
                parsed = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=value)
            except OverflowError:
                return None
            return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z")
        if not isinstance(value, str) or not value:
            return None
        try:
            parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError:
            return None
        if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
            return None
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

    @classmethod
    def _deal_timestamp(cls, raw: Mapping[str, Any]) -> str | None:
        raw_seconds = raw.get("time")
        raw_milliseconds = raw.get("time_msc")
        seconds = cls._timestamp(raw_seconds) if raw_seconds is not None else None
        if raw_seconds is not None and seconds is None:
            return None
        milliseconds = None
        if raw_milliseconds is not None:
            if (isinstance(raw_milliseconds, bool) or not isinstance(raw_milliseconds, int)
                    or raw_milliseconds <= 0):
                return None
            try:
                milliseconds = (
                    datetime(1970, 1, 1, tzinfo=timezone.utc)
                    + timedelta(milliseconds=raw_milliseconds)
                ).isoformat(timespec="microseconds").replace("+00:00", "Z")
            except OverflowError:
                return None
        if seconds is not None and milliseconds is not None:
            if seconds[:19] != milliseconds[:19]:
                return None
            return milliseconds
        return milliseconds or seconds

    @staticmethod
    def _canonical_json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
