"""Offline, non-authoritative MT5 opening reconciliation assessment.

This module never accesses MT5, executes orders, writes an archive,
authenticates broker observations or releases opening reservations.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_position_identity import MT5PositionIdentity, _validate_scope


@dataclass(frozen=True, slots=True)
class OpeningReconciliationResult:
    status: str
    reason: str
    identity: MT5PositionIdentity | None = None
    broker_verified: bool = False
    release_authorized: bool = False


class MT5OpeningReconciliation:
    """Evaluate explicitly supplied synthetic opening observations."""

    @staticmethod
    def evaluate(
        context: MT5AccountContext,
        intent: dict[str, Any] | None,
        identity: MT5PositionIdentity | None,
    ) -> OpeningReconciliationResult:
        blocked = lambda reason: OpeningReconciliationResult(
            status="BLOCKED",
            reason=reason,
        )

        if type(context) is not MT5AccountContext:
            return blocked("INVALID_CONTEXT")

        if type(intent) is not dict:
            return blocked("MISSING_INTENT")

        if intent.get("state") not in (
            "PREPARED",
            "ACCEPTED",
            "SUBMISSION_UNKNOWN",
        ):
            return blocked("INVALID_INTENT_STATE")

        expected = (
            ("account_scope_id", context.account_scope_id),
            ("server_id", context.server_id),
            ("phoenix_symbol", context.phoenix_symbol),
            ("broker_symbol", context.broker_symbol),
        )
        for field, value in expected:
            if intent.get(field) != value:
                return blocked("INTENT_CONTEXT_MISMATCH")

        if str(intent.get("magic")) != str(context.magic):
            return blocked("INTENT_MAGIC_MISMATCH")

        if type(identity) is not MT5PositionIdentity:
            return blocked("MISSING_POSITION_IDENTITY")

        if not identity.is_complete:
            return blocked("INCOMPLETE_POSITION_IDENTITY")

        try:
            context.require_matching_identity(identity)
        except (TypeError, ValueError):
            return blocked("POSITION_CONTEXT_MISMATCH")

        for field in (
            "order_ticket",
            "deal_ticket",
            "position_ticket",
            "position_identifier",
        ):
            recorded = intent.get(field)
            if recorded is not None:
                if str(recorded) != str(getattr(identity, field)):
                    return blocked("IDENTIFIER_MISMATCH")

        return OpeningReconciliationResult(
            status="SYNTHETIC_MATCH",
            reason="BROKER_AUTHENTICITY_NOT_VERIFIED",
            identity=identity,
        )


@dataclass(frozen=True, slots=True)
class OpeningArchiveBinding:
    archive_id: str
    account_scope_id: str
    server_id: str


@dataclass(frozen=True, slots=True)
class SyntheticOpeningFill:
    """Opening history row. Volume uses integral steps of the same symbol."""

    order_ticket: int
    deal_ticket: int
    position_identifier: int
    symbol: str
    magic: int
    entry: str
    side: str
    volume_steps: int
    at: datetime


@dataclass(frozen=True, slots=True)
class SyntheticOpeningHistory:
    """Candidate rows and position snapshot for one synthetic archive and intent."""

    binding: OpeningArchiveBinding
    intent_id: str
    history_from: datetime
    complete_through: datetime
    snapshot_at: datetime
    all_pages_read: bool
    order_volume_steps: int
    fills: tuple[SyntheticOpeningFill, ...]
    positions: tuple[MT5PositionIdentity, ...]


@dataclass(frozen=True, slots=True)
class OpeningHistoryResult(OpeningReconciliationResult):
    deal_tickets: tuple[int, ...] = ()


def _utc_instant(value):
    return type(value) is datetime and value.utcoffset() == timedelta(0)


def correlate_opening_history(
    context: MT5AccountContext, binding: OpeningArchiveBinding, intent: dict[str, Any] | None,
    history: SyntheticOpeningHistory | None,
) -> OpeningHistoryResult:
    """Read-only assessment of a recovered SQLite row and separately bound evidence.

    Only a recorded order or deal anchors an opening. The intent UUID labels
    the assessment; it is not an MT5 execution identifier. Candidate rows must
    describe a single fully filled opening order and a single current position.
    """
    def blocked(reason):
        return OpeningHistoryResult("BLOCKED", reason)

    if type(context) is not MT5AccountContext or type(binding) is not OpeningArchiveBinding:
        return blocked("MISSING_BINDING")
    if type(intent) is not dict or type(history) is not SyntheticOpeningHistory:
        return blocked("MISSING_EVIDENCE")
    try:
        if not _validate_scope(binding.archive_id) or not _validate_scope(intent.get("intent_id")):
            return blocked("MISSING_REFERENCE")
    except ValueError:
        return blocked("INVALID_REFERENCE")
    if (binding.account_scope_id != context.account_scope_id or binding.server_id != context.server_id
            or history.binding != binding or history.intent_id != intent["intent_id"]):
        return blocked("BINDING_MISMATCH")
    for key, expected in (("archive_id", binding.archive_id), ("account_scope_id", binding.account_scope_id),
                          ("server_id", binding.server_id)):
        if key in intent and intent[key] != expected:
            return blocked("BINDING_MISMATCH")
    state = intent.get("state")
    if state not in ("PREPARED", "ACCEPTED", "SUBMISSION_UNKNOWN"):
        return blocked("INVALID_INTENT_STATE")
    if (intent.get("phoenix_symbol") != context.phoenix_symbol
            or intent.get("broker_symbol") != context.broker_symbol
            or str(intent.get("magic")) != str(context.magic)):
        return blocked("INTENT_CONTEXT_MISMATCH")
    try:
        prepared = datetime.fromisoformat(intent["prepared_at"])
        observed = None if state == "PREPARED" else datetime.fromisoformat(intent["observed_at"])
    except (KeyError, TypeError, ValueError):
        return blocked("INVALID_INTENT_TIME")
    if (not all(_utc_instant(t) for t in (prepared, history.history_from, history.complete_through,
                                          history.snapshot_at))
            or history.all_pages_read is not True
            or not history.history_from <= prepared <= history.snapshot_at <= history.complete_through):
        return blocked("INCOMPLETE_HISTORY")
    if observed is not None and (not _utc_instant(observed) or not prepared <= observed <= history.snapshot_at):
        return blocked("INVALID_INTENT_TIME")
    if state == "PREPARED":
        return blocked("NO_RECORDED_DISPATCH_OUTCOME")
    if type(history.positions) is not tuple or len(history.positions) != 1:
        return blocked("POSITION_SNAPSHOT_INCONCLUSIVE")
    position = history.positions[0]
    try:
        context.require_matching_identity(position)
    except (ValueError, TypeError):
        return blocked("POSITION_CONTEXT_MISMATCH")
    if position.resolver_status != "RESOLVED":
        return blocked("POSITION_UNRESOLVED")
    if type(history.fills) is not tuple or not history.fills:
        return blocked("MISSING_FILLS")
    deals = {}
    for fill in history.fills:
        if (type(fill) is not SyntheticOpeningFill or fill.entry != "IN" or fill.side not in ("BUY", "SELL")
                or type(fill.magic) is not int or fill.magic != context.magic or fill.symbol != context.broker_symbol
                or any(type(n) is not int or n <= 0 for n in
                       (fill.order_ticket, fill.deal_ticket, fill.position_identifier, fill.volume_steps))
                or not _utc_instant(fill.at) or not prepared <= fill.at <= history.snapshot_at
                or fill.position_identifier != position.position_identifier):
            return blocked("INVALID_OPENING_FILL")
    for fill in history.fills:
        if deals.setdefault(fill.deal_ticket, fill) != fill:
            return blocked("CONFLICTING_DEAL")
    orders = {fill.order_ticket for fill in deals.values()}
    if len(orders) != 1 or len({fill.side for fill in deals.values()}) != 1:
        return blocked("AMBIGUOUS_OPENING")
    order = orders.pop()
    if (type(history.order_volume_steps) is not int or
            sum(fill.volume_steps for fill in deals.values()) != history.order_volume_steps):
        return blocked("INCOMPLETE_FILL_VOLUME")
    if intent.get("order_ticket") is None and intent.get("deal_ticket") is None:
        return blocked("MISSING_ORDER_OR_DEAL_ANCHOR")
    for key, candidates in (("order_ticket", (order,)), ("deal_ticket", deals),
                            ("position_ticket", (position.position_ticket,)),
                            ("position_identifier", (position.position_identifier,))):
        if key not in intent:
            return blocked("INCOMPLETE_INTENT")
        recorded = intent[key]
        if recorded is not None and str(recorded) not in {str(n) for n in candidates}:
            return blocked("IDENTIFIER_MISMATCH")
    if ((position.order_ticket is not None and position.order_ticket != order)
            or (position.deal_ticket is not None and position.deal_ticket not in deals)):
        return blocked("POSITION_HISTORY_MISMATCH")
    return OpeningHistoryResult("SYNTHETIC_MATCH", "BROKER_AUTHENTICITY_NOT_VERIFIED",
                                identity=position, deal_tickets=tuple(sorted(deals)))
