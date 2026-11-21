"""Offline structural verifier for caller-supplied MT5 close-deal evidence.

Results describe internal consistency only. This module does not authenticate
broker data, access SQLite, connect to MT5, or authorize workflow/accounting
state changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from typing import Any
from uuid import UUID


_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_SERVER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ID_RE = re.compile(r"^[1-9][0-9]*$")
_UNSUPPORTED_ENTRY_TYPES = frozenset({"IN", "INOUT", "OUT_BY", "REVERSAL", "REVERSE"})


@dataclass(frozen=True)
class DealEvidence:
    account_scope_id: str
    server_id: str
    position_identifier: str | int | None
    deal_ticket: str | int | None
    volume: Decimal | str | int | float
    entry_type: str
    source_hash: str
    evidence_status: str = "SYNTHETIC_UNVERIFIED"
    position_ticket: str | int | None = None
    order_ticket: str | int | None = None
    symbol: str | None = None


@dataclass(frozen=True)
class CloseEvidence:
    close_id: str
    account_scope_id: str | None
    server_id: str | None
    position_identifier: str | int | None
    symbol: str | None
    initial_volume: Decimal | str | int | float
    deals: tuple[DealEvidence, ...]
    expected_position_ticket: str | int | None = None
    expected_order_ticket: str | int | None = None
    request_id: str | int | None = None
    declared_closed_volume: Decimal | str | int | float | None = None
    declared_remaining_volume: Decimal | str | int | float | None = None
    position_ticket_present: bool | None = None
    broker_retcode: int | None = None


@dataclass(frozen=True)
class DealVerificationResult:
    status: str
    close_id: str
    closed_volume: Decimal | None
    declared_closed_volume: Decimal | None
    reconstructed_remaining_volume: Decimal | None
    declared_remaining_volume: Decimal | None
    unique_deal_tickets: tuple[str, ...]
    deduplicated_deal_tickets: tuple[str, ...]
    request_id_correlation: str
    source_authenticity: str
    broker_close_verified: bool
    accounting_committable: bool
    economic_validated: bool
    issues: tuple[str, ...]


class MT5DealEvidenceVerifier:
    """Check identity, supported exit-deal semantics, duplicates and volumes."""

    def verify(self, evidence: CloseEvidence) -> DealVerificationResult:
        if not isinstance(evidence, CloseEvidence):
            raise TypeError("evidence must be a CloseEvidence instance")
        issues: list[str] = []
        unique_deals: dict[str, DealEvidence] = {}
        unique_tickets: list[str] = []
        deduplicated: list[str] = []
        parsed_volumes: dict[str, Decimal] = {}
        observed_symbols: set[str] = set()
        unsupported = False
        conflicting = False
        incomplete = False

        identity = self._identity(evidence)
        if identity is None:
            issues.append("IDENTITY_MISSING_OR_INVALID")
            conflicting = True
        else:
            scope, server, position_id = identity
            expected_close_id = self.make_close_id(scope, server, position_id)
            if evidence.close_id != expected_close_id:
                issues.append("CLOSE_IDENTITY_MISMATCH")
                conflicting = True

        try:
            initial = self._volume(evidence.initial_volume, "initial_volume", positive=True)
        except ValueError:
            initial = None
            issues.append("INITIAL_VOLUME_INVALID")
            conflicting = True

        if not isinstance(evidence.deals, tuple):
            issues.append("DEAL_COLLECTION_MUST_BE_IMMUTABLE_TUPLE")
            conflicting = True
            deals: tuple[Any, ...] = ()
        else:
            deals = evidence.deals
        if evidence.broker_retcode is not None and (
            isinstance(evidence.broker_retcode, bool) or not isinstance(evidence.broker_retcode, int)
        ):
            issues.append("BROKER_RETCODE_INVALID")
            conflicting = True
        if evidence.position_ticket_present is not None and not isinstance(evidence.position_ticket_present, bool):
            issues.append("POSITION_TICKET_PRESENCE_INVALID")
            conflicting = True

        if not deals:
            issues.append("NO_DEAL_EVIDENCE")
            incomplete = True

        for deal in deals:
            if not isinstance(deal, DealEvidence):
                issues.append("MALFORMED_DEAL_RECORD")
                conflicting = True
                continue
            deal_ticket = self._positive_id(deal.deal_ticket)
            if deal_ticket is None:
                issues.append("DEAL_TICKET_MISSING_OR_INVALID")
                conflicting = True
                continue
            try:
                volume = self._volume(deal.volume, "deal_volume", positive=True)
            except ValueError:
                issues.append(f"DEAL_VOLUME_INVALID:{deal_ticket}")
                conflicting = True
                continue
            if not isinstance(deal.source_hash, str) or not _HASH_RE.fullmatch(deal.source_hash):
                issues.append(f"DEAL_SOURCE_HASH_INVALID:{deal_ticket}")
                conflicting = True
                continue
            if deal.evidence_status != "SYNTHETIC_UNVERIFIED":
                issues.append(f"UNSUPPORTED_PROVENANCE_STATUS:{deal_ticket}")
                unsupported = True
            entry_type = deal.entry_type.upper() if isinstance(deal.entry_type, str) else ""
            if entry_type != "OUT":
                if entry_type in _UNSUPPORTED_ENTRY_TYPES or entry_type:
                    issues.append(f"UNSUPPORTED_ENTRY_SEMANTICS:{deal_ticket}:{entry_type or 'MISSING'}")
                else:
                    issues.append(f"DEAL_ENTRY_TYPE_MISSING:{deal_ticket}")
                unsupported = True

            if identity is not None:
                scope, server, position_id = identity
                deal_identity = self._identity_values(
                    deal.account_scope_id, deal.server_id, deal.position_identifier
                )
                if deal_identity != identity:
                    issues.append(f"DEAL_IDENTITY_MISMATCH:{deal_ticket}")
                    conflicting = True
            if not isinstance(deal.symbol, str) or not deal.symbol.strip():
                issues.append(f"DEAL_SYMBOL_MISSING:{deal_ticket}")
                incomplete = True
            else:
                observed_symbols.add(deal.symbol)
                if evidence.symbol is not None and evidence.symbol != deal.symbol:
                    issues.append(f"DEAL_SYMBOL_MISMATCH:{deal_ticket}")
                    conflicting = True

            expected_position = self._positive_id(evidence.expected_position_ticket)
            observed_position = self._positive_id(deal.position_ticket)
            if expected_position is not None:
                if observed_position is None:
                    issues.append(f"POSITION_TICKET_MISSING:{deal_ticket}")
                    incomplete = True
                elif observed_position != expected_position:
                    issues.append(f"POSITION_TICKET_MISMATCH:{deal_ticket}")
                    conflicting = True

            expected_order = self._positive_id(evidence.expected_order_ticket)
            observed_order = self._positive_id(deal.order_ticket)
            if expected_order is not None:
                if observed_order is None:
                    issues.append(f"ORDER_TICKET_MISSING:{deal_ticket}")
                    incomplete = True
                elif observed_order != expected_order:
                    issues.append(f"ORDER_TICKET_MISMATCH:{deal_ticket}")
                    conflicting = True

            previous = unique_deals.get(deal_ticket)
            normalized = self._normalized_deal(deal, volume)
            if previous is not None:
                if self._normalized_deal(previous, parsed_volumes[deal_ticket]) == normalized:
                    deduplicated.append(deal_ticket)
                    issues.append(f"IDENTICAL_DUPLICATE_DEAL_DEDUPLICATED:{deal_ticket}")
                    continue
                issues.append(f"DIVERGENT_DUPLICATE_DEAL:{deal_ticket}")
                conflicting = True
                continue
            unique_deals[deal_ticket] = deal
            parsed_volumes[deal_ticket] = volume
            unique_tickets.append(deal_ticket)

        if evidence.symbol is None:
            issues.append("EXPECTED_SYMBOL_MISSING")
            incomplete = True
        if len(observed_symbols) > 1:
            issues.append("DEAL_SYMBOLS_CONTRADICT_EACH_OTHER")
            conflicting = True

        closed_volume = sum(parsed_volumes.values(), Decimal("0")) if parsed_volumes else None
        reconstructed_remaining: Decimal | None = None
        if initial is not None and closed_volume is not None:
            reconstructed_remaining = initial - closed_volume
            if reconstructed_remaining < 0:
                issues.append("CLOSED_VOLUME_EXCEEDS_INITIAL_VOLUME")
                conflicting = True

        declared_closed = self._optional_volume(
            evidence.declared_closed_volume, "declared_closed_volume", issues
        )
        declared_remaining = self._optional_volume(
            evidence.declared_remaining_volume, "declared_remaining_volume", issues
        )
        if evidence.declared_closed_volume is None:
            issues.append("DECLARED_CLOSED_VOLUME_MISSING")
            incomplete = True
        elif declared_closed is None:
            conflicting = True
        elif closed_volume is not None and declared_closed != closed_volume:
            issues.append("DECLARED_CLOSED_VOLUME_MISMATCH")
            conflicting = True
        if evidence.declared_remaining_volume is None:
            issues.append("DECLARED_REMAINING_VOLUME_MISSING")
            incomplete = True
        elif declared_remaining is None:
            conflicting = True
        elif reconstructed_remaining is not None and declared_remaining != reconstructed_remaining:
            issues.append("DECLARED_REMAINING_VOLUME_MISMATCH")
            conflicting = True

        if evidence.position_ticket_present is False and not deals:
            issues.append("POSITION_TICKET_ABSENT_IS_NOT_CLOSE_EVIDENCE")
            incomplete = True
        if evidence.broker_retcode is not None and evidence.broker_retcode > 0 and not deals:
            issues.append("POSITIVE_RETCODE_WITHOUT_DEALS_IS_INCOMPLETE")
            incomplete = True
        request_correlation = (
            "NOT_REPRESENTED_IN_V10_DEAL_HISTORY"
            if evidence.request_id is not None else "NOT_PROVIDED"
        )

        if unsupported:
            status = "UNSUPPORTED_DEAL_SEMANTICS"
        elif conflicting:
            status = "CONFLICTING_EVIDENCE"
        elif incomplete or closed_volume is None or reconstructed_remaining is None:
            status = "INCOMPLETE_EVIDENCE"
        elif closed_volume <= 0:
            status = "INCOMPLETE_EVIDENCE"
        elif reconstructed_remaining == 0:
            status = "CONSISTENT_FULL"
        else:
            status = "CONSISTENT_PARTIAL"

        return DealVerificationResult(
            status=status,
            close_id=evidence.close_id if isinstance(evidence.close_id, str) else "",
            closed_volume=closed_volume,
            declared_closed_volume=declared_closed,
            reconstructed_remaining_volume=reconstructed_remaining,
            declared_remaining_volume=declared_remaining,
            unique_deal_tickets=tuple(unique_tickets),
            deduplicated_deal_tickets=tuple(deduplicated),
            request_id_correlation=request_correlation,
            source_authenticity="NOT_AUTHENTICATED_OFFLINE",
            broker_close_verified=False,
            accounting_committable=False,
            economic_validated=False,
            issues=tuple(issues),
        )

    @staticmethod
    def make_close_id(account_scope_id: str, server_id: str, position_identifier: str) -> str:
        """Mirror the stable V10 identity hash without opening a journal."""
        material = json.dumps(
            [account_scope_id, server_id, position_identifier],
            sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        )
        return "mt5-close-v1:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    @classmethod
    def _identity(cls, evidence: CloseEvidence) -> tuple[str, str, str] | None:
        return cls._identity_values(
            evidence.account_scope_id, evidence.server_id, evidence.position_identifier
        )

    @staticmethod
    def _identity_values(scope: Any, server: Any, position_id: Any) -> tuple[str, str, str] | None:
        if not isinstance(scope, str):
            return None
        try:
            parsed_scope = UUID(scope)
        except (TypeError, ValueError, AttributeError):
            return None
        if str(parsed_scope) != scope or parsed_scope.int == 0:
            return None
        if not isinstance(server, str) or not _SERVER_RE.fullmatch(server):
            return None
        normalized_position = MT5DealEvidenceVerifier._positive_id(position_id)
        if normalized_position is None:
            return None
        return scope, server, normalized_position

    @staticmethod
    def _positive_id(value: Any) -> str | None:
        if isinstance(value, bool) or isinstance(value, float) or value is None:
            return None
        text = str(value)
        return text if _ID_RE.fullmatch(text) else None

    @staticmethod
    def _volume(value: Any, name: str, *, positive: bool = False) -> Decimal:
        if isinstance(value, (bool, float)) or value is None:
            raise ValueError(f"{name} must use Decimal or a decimal string/integer")
        try:
            result = value if isinstance(value, Decimal) else Decimal(value)
        except (InvalidOperation, TypeError, ValueError) as error:
            raise ValueError(f"{name} is not a decimal") from error
        if not result.is_finite() or (positive and result <= 0):
            raise ValueError(f"{name} must be finite" + (" and positive" if positive else ""))
        return result

    @classmethod
    def _optional_volume(cls, value: Any, name: str, issues: list[str]) -> Decimal | None:
        if value is None:
            return None
        try:
            result = cls._volume(value, name)
        except ValueError:
            issues.append(f"{name.upper()}_INVALID")
            return None
        if result < 0:
            issues.append(f"{name.upper()}_NEGATIVE")
            return None
        return result

    @staticmethod
    def _normalized_deal(deal: DealEvidence, volume: Decimal) -> tuple[Any, ...]:
        return (
            str(deal.account_scope_id), str(deal.server_id),
            MT5DealEvidenceVerifier._positive_id(deal.position_identifier),
            MT5DealEvidenceVerifier._positive_id(deal.deal_ticket), volume,
            deal.entry_type.upper() if isinstance(deal.entry_type, str) else None,
            deal.source_hash, deal.evidence_status,
            MT5DealEvidenceVerifier._positive_id(deal.position_ticket),
            MT5DealEvidenceVerifier._positive_id(deal.order_ticket), deal.symbol,
        )
