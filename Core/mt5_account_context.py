"""Explicit account and symbol context for offline V10 identity conversion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from Core.mt5_identity_journal_adapter import JournalIdentityFields, to_journal_identity
from Core.mt5_position_identity import (
    MT5PositionIdentity,
    _validate_magic,
    _validate_scope,
    _validate_token,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MT5AccountContext:
    """Structurally valid caller data. Scope and mode are unverified claims."""

    account_scope_id: str
    server_id: str
    phoenix_symbol: str
    broker_symbol: str
    magic: int
    position_mode: Literal["NETTING", "HEDGING"] | None = None

    def __post_init__(self) -> None:
        scope = _validate_scope(self.account_scope_id)
        if scope is None:
            raise ValueError("account_scope_id is required")
        for name in ("server_id", "phoenix_symbol", "broker_symbol"):
            if _validate_token(getattr(self, name), name) is None:
                raise ValueError(f"{name} is required")
        magic = _validate_magic(self.magic)
        if magic is None:
            raise ValueError("magic is required")
        object.__setattr__(self, "magic", magic)
        if self.position_mode is not None and (
            not isinstance(self.position_mode, str)
            or self.position_mode not in ("NETTING", "HEDGING")
        ):
            raise ValueError("position_mode must be NETTING, HEDGING or None")

    def require_matching_identity(self, identity: MT5PositionIdentity) -> None:
        """Reject incomplete identities and exact context mismatches."""
        if not isinstance(identity, MT5PositionIdentity):
            raise TypeError("identity must be an MT5PositionIdentity")
        if not identity.is_complete:
            raise ValueError("a complete MT5 position identity is required")
        for name, expected, observed in (
            ("account_scope_id", self.account_scope_id, identity.account_scope_id),
            ("server_id", self.server_id, identity.server_id),
            ("broker_symbol", self.broker_symbol, identity.symbol),
            ("magic", self.magic, identity.magic),
        ):
            if expected != observed:
                raise ValueError(f"MT5 account context mismatch: {name}")

    def to_journal_identity(self, identity: MT5PositionIdentity) -> JournalIdentityFields:
        """Apply the context check before preparing V10 fields."""
        self.require_matching_identity(identity)
        return to_journal_identity(identity, phoenix_symbol=self.phoenix_symbol)

    def to_dict(self) -> dict[str, str | int | None]:
        """Serialize only contract fields and their fixed verification status."""
        return {
            "account_scope_id": self.account_scope_id,
            "server_id": self.server_id,
            "phoenix_symbol": self.phoenix_symbol,
            "broker_symbol": self.broker_symbol,
            "magic": self.magic,
            "position_mode": self.position_mode,
            "scope_status": "STRUCTURALLY_VALID",
            "scope_provisioning": "NOT_IMPLEMENTED",
            "broker_session_verification": "NOT_VERIFIED",
            "position_mode_verification": "NOT_VERIFIED",
        }
