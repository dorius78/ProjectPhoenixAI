"""Single dispatch boundary for MT5 openings. No broker session issuer is installed."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_account_scope_binding import MT5AccountScopeBinding
from Core.mt5_session_attestation import (
    SyntheticAccountObservation, SyntheticAttestation, check_synthetic_account_session,
)
from Database.mt5_opening_intent_store import MT5OpeningIntentStore


@dataclass(frozen=True, slots=True)
class SyntheticSessionEvidence:
    binding: MT5AccountScopeBinding
    authorized_account_id: int = field(repr=False)
    first: SyntheticAccountObservation
    current: SyntheticAccountObservation
    history: tuple[SyntheticAttestation, ...]


@dataclass(frozen=True, slots=True)
class OpeningAttempt:
    """Reservation for the current synchronous call; never an execution permit."""

    store: MT5OpeningIntentStore
    intent_id: str
    context: MT5AccountContext
    side: str
    stop_loss: float
    take_profit: float
    guard_decision: tuple | None
    synthetic_session: SyntheticSessionEvidence | None = None


_attempt = ContextVar("mt5_opening_attempt", default=None)


@contextmanager
def reserved_opening(attempt):
    token = _attempt.set(attempt)
    try:
        yield
    finally:
        _attempt.reset(token)


class OpeningDenied(Exception):
    """The opening transport was never invoked by this call."""


def dispatch_opening(request, *, canonical_symbol, side):
    """Require a current reservation, guard decision and broker-bound permit.

    A future trusted issuer must bind the archive, intent, exact request,
    authorized account, scope, server and current session generation, check
    expiry and revocation, and atomically consume the permit before transport.
    No caller-provided account/session claim can complete that last step.
    """
    attempt = _attempt.get()
    if type(attempt) is not OpeningAttempt or type(attempt.store) is not MT5OpeningIntentStore:
        raise OpeningDenied("OPENING_RESERVATION_REQUIRED")
    context = attempt.context
    if type(context) is not MT5AccountContext or (
        context.phoenix_symbol != canonical_symbol or context.broker_symbol != request["symbol"]
        or context.magic != request["magic"] or attempt.side != side
        or attempt.stop_loss != request["sl"] or attempt.take_profit != request["tp"]
    ):
        raise OpeningDenied("OPENING_REQUEST_MISMATCH")
    try:
        matches = attempt.store.matches_prepared(attempt.intent_id, context)
    except Exception:
        raise OpeningDenied("OPENING_ARCHIVE_UNVERIFIABLE") from None
    if not matches:
        raise OpeningDenied("OPENING_RESERVATION_MISMATCH")
    decision = attempt.guard_decision
    if type(decision) is not tuple or len(decision) != 2 or decision[0] is not True:
        raise OpeningDenied("OPENING_GUARD_REQUIRED")
    evidence = attempt.synthetic_session
    if evidence is not None:
        if (type(evidence) is not SyntheticSessionEvidence
                or type(evidence.binding) is not MT5AccountScopeBinding
                or evidence.binding.context != context):
            raise OpeningDenied("OPENING_SESSION_BINDING_MISMATCH")
        check = check_synthetic_account_session(
            evidence.binding, authorized_account_id=evidence.authorized_account_id,
            intent_scope_id=context.account_scope_id, first=evidence.first,
            current=evidence.current, records=evidence.history,
            evaluated_at=datetime.now(timezone.utc),
        )
        if check.issues:
            raise OpeningDenied(check.issues[0])
    # 4.1 can establish SYNTHETIC_MATCH only. Even a matching PREPARED
    # row and positive guard cannot attest the terminal or consume a permit.
    raise OpeningDenied("BROKER_ACCOUNT_SESSION_UNVERIFIED")
