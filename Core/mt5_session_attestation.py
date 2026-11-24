"""Offline evaluation of caller-supplied synthetic records for one session."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum

from Core.mt5_account_scope_binding import (
    MT5AccountScopeBinding, SessionBindingCheck, SyntheticBrokerSession,
)
from Core.mt5_position_identity import _validate_scope


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError("explicit UTC timestamp required")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticAttestation:
    attestation_id: str
    session: SyntheticBrokerSession
    origin: str
    acquired_at: datetime
    valid_from: datetime
    valid_until: datetime
    disposition: str = "DECLARED"

    def __post_init__(self):
        if _validate_scope(self.attestation_id) is None:
            raise ValueError("attestation_id required")
        if type(self.session) is not SyntheticBrokerSession:
            raise TypeError("synthetic session required")
        if self.origin != "SYNTHETIC_FIXTURE":
            raise ValueError("unsupported origin")
        if self.disposition not in ("DECLARED", "REVOKED", "REPLACED"):
            raise ValueError("unsupported disposition")
        for name in ("acquired_at", "valid_from", "valid_until"):
            object.__setattr__(self, name, _utc(getattr(self, name)))
        if self.valid_from >= self.valid_until or self.acquired_at >= self.valid_until:
            raise ValueError("impossible validity interval")

    def to_dict(self):
        return {
            "attestation_id": self.attestation_id,
            "account_scope_id": self.session.account_scope_id,
            "session_id": self.session.session_id,
            "server_id": self.session.server_id,
            "position_mode": self.session.position_mode,
            "origin": self.origin,
            "acquired_at": self.acquired_at.isoformat(),
            "valid_from": self.valid_from.isoformat(),
            "valid_until": self.valid_until.isoformat(),
            "disposition": self.disposition,
            "broker_session_verification": "NOT_VERIFIED",
        }


class AttestationStatus(str, Enum):
    SYNTHETIC_MATCH = "SYNTHETIC_MATCH"
    MISSING = "MISSING"
    INCONSISTENT = "INCONSISTENT"
    DUPLICATE = "DUPLICATE"
    CONFLICT = "CONFLICT"
    FUTURE_ACQUISITION = "FUTURE_ACQUISITION"
    NOT_YET_VALID = "NOT_YET_VALID"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    REPLACED = "REPLACED"


def evaluate_attestations(binding: MT5AccountScopeBinding,
                          records: tuple[SyntheticAttestation, ...], *,
                          evaluated_at: datetime) -> AttestationStatus:
    """Evaluate the full supplied history for one binding; only SYNTHETIC_MATCH passes."""
    instant = _utc(evaluated_at)
    if not isinstance(binding, MT5AccountScopeBinding) or not isinstance(records, tuple):
        return AttestationStatus.INCONSISTENT
    if not records:
        return AttestationStatus.MISSING
    for record in records:
        if type(record) is not SyntheticAttestation or binding.check(record.session).issues:
            return AttestationStatus.INCONSISTENT
    dispositions = {record.disposition for record in records}
    if "REVOKED" in dispositions:
        return AttestationStatus.REVOKED
    if "REPLACED" in dispositions:
        return AttestationStatus.REPLACED
    record = records[0]
    if len(records) > 1:
        if all(other == record for other in records[1:]):
            return AttestationStatus.DUPLICATE
        return AttestationStatus.CONFLICT
    if instant < record.acquired_at:
        return AttestationStatus.FUTURE_ACQUISITION
    if instant < record.valid_from:
        return AttestationStatus.NOT_YET_VALID
    if instant >= record.valid_until:
        return AttestationStatus.EXPIRED
    return AttestationStatus.SYNTHETIC_MATCH


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticAccountObservation:
    """Transient fixture input. Only the validation result is reportable."""

    account_id: int | None = field(repr=False)
    session: SyntheticBrokerSession | None
    trade_mode: str | None
    observed_at: datetime


def check_synthetic_account_session(
    binding: MT5AccountScopeBinding,
    *,
    authorized_account_id: int,
    intent_scope_id: str,
    first: SyntheticAccountObservation,
    current: SyntheticAccountObservation,
    records: tuple[SyntheticAttestation, ...],
    evaluated_at: datetime,
) -> SessionBindingCheck:
    """Compare two synthetic observations against one binding and its supplied history.

    The authorized account ID is the independently supplied fixture mapping for
    this binding. A synthetic match conveys no permission to dispatch an order.
    """
    if type(binding) is not MT5AccountScopeBinding or intent_scope_id != binding.context.account_scope_id:
        return SessionBindingCheck(("INTENT_BINDING_MISMATCH",))
    if type(authorized_account_id) is not int or authorized_account_id <= 0:
        return SessionBindingCheck(("AUTHORIZED_ACCOUNT_INVALID",))
    for observation in (first, current):
        if type(observation) is not SyntheticAccountObservation:
            return SessionBindingCheck(("OBSERVATION_MISSING",))
        if type(observation.account_id) is not int or observation.account_id != authorized_account_id:
            return SessionBindingCheck(("ACCOUNT_ID_MISMATCH",))
        if observation.trade_mode != "DEMO":
            return SessionBindingCheck(("DEMO_MODE_REQUIRED",))
        check = binding.check(observation.session)
        if check.issues:
            return check
    try:
        start, end, now = (_utc(value) for value in
                           (first.observed_at, current.observed_at, evaluated_at))
    except (ValueError, OverflowError):
        return SessionBindingCheck(("INVALID_OBSERVATION_TIME",))
    if not start <= end <= now:
        return SessionBindingCheck(("OBSERVATION_ORDER_INVALID",))
    for instant in (start, now):
        status = evaluate_attestations(binding, records, evaluated_at=instant)
        if status != AttestationStatus.SYNTHETIC_MATCH:
            return SessionBindingCheck((status.value,))
    if first.session != records[0].session or current.session != records[0].session:
        return SessionBindingCheck(("ATTESTED_SESSION_MISMATCH",))
    return SessionBindingCheck(())
