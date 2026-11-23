"""Offline, non-authoritative MT5 opening reconciliation assessment.

This module never accesses MT5, executes orders, writes an archive,
authenticates broker observations or releases opening reservations.
"""

from dataclasses import dataclass
from typing import Any

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_position_identity import MT5PositionIdentity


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