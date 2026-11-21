"""Compare a declared synthetic session with an explicit Step 9 binding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_position_identity import _validate_scope, _validate_token


def _validate_session_id(value: str | None) -> str | None:
    # Use the same opaque UUID format as scope, with a separate field and role.
    try:
        return _validate_scope(value)
    except ValueError:
        raise ValueError("session_id must be a canonical non-zero UUID") from None


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticBrokerSession:
    """Caller-supplied synthetic data. Missing fields remain explicit."""

    account_scope_id: str | None
    server_id: str | None
    session_id: str | None
    position_mode: Literal["NETTING", "HEDGING"] | None = None

    def __post_init__(self) -> None:
        _validate_scope(self.account_scope_id)
        _validate_token(self.server_id, "server_id")
        _validate_session_id(self.session_id)
        if self.position_mode is not None and (
            not isinstance(self.position_mode, str)
            or self.position_mode not in ("NETTING", "HEDGING")
        ):
            raise ValueError("position_mode must be NETTING, HEDGING or None")


@dataclass(frozen=True, slots=True)
class SessionBindingCheck:
    """Result of a structural check over synthetic input."""

    issues: tuple[str, ...]

    @property
    def status(self) -> Literal["BLOCKED", "SYNTHETIC_MATCH"]:
        return "BLOCKED" if self.issues else "SYNTHETIC_MATCH"

    def to_dict(self) -> dict[str, str | list[str]]:
        return {
            "status": self.status,
            "issues": list(self.issues),
            "broker_session_verification": "NOT_VERIFIED",
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class MT5AccountScopeBinding:
    """Expected Step 9 context and independently supplied session identifier."""

    context: MT5AccountContext
    expected_session_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.context, MT5AccountContext):
            raise TypeError("context must be an MT5AccountContext")
        if _validate_session_id(self.expected_session_id) is None:
            raise ValueError("expected_session_id is required")

    def check(self, session: SyntheticBrokerSession | None) -> SessionBindingCheck:
        """Report a structural match only when all required claims agree."""
        if session is None:
            return SessionBindingCheck(("SESSION_MISSING",))
        if not isinstance(session, SyntheticBrokerSession):
            return SessionBindingCheck(("SESSION_NOT_SYNTHETIC",))

        issues = []
        for field, expected, observed in (
            ("ACCOUNT_SCOPE_ID", self.context.account_scope_id, session.account_scope_id),
            ("SERVER_ID", self.context.server_id, session.server_id),
            ("SESSION_ID", self.expected_session_id, session.session_id),
        ):
            if observed is None:
                issues.append(f"{field}_MISSING")
            elif observed != expected:
                issues.append(f"{field}_MISMATCH")

        expected_mode = self.context.position_mode
        if expected_mode is not None:
            if session.position_mode is None:
                issues.append("POSITION_MODE_MISSING")
            elif session.position_mode != expected_mode:
                issues.append("POSITION_MODE_MISMATCH")
        return SessionBindingCheck(tuple(issues))

    def to_dict(self) -> dict[str, str | None]:
        """Serialize the expected association as explicit safe fields."""
        return {
            "account_scope_id": self.context.account_scope_id,
            "server_id": self.context.server_id,
            "expected_session_id": self.expected_session_id,
            "position_mode": self.context.position_mode,
            "session_source": "DECLARED_SYNTHETIC",
            "broker_session_verification": "NOT_VERIFIED",
        }
