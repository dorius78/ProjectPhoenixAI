"""Validated, offline representation of MT5 position identity.

This module contains no broker integration. ``COMPLETE`` means the required
identity fields are present and well-formed; it does not authenticate MT5 data
or prove that a broker position exists.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from numbers import Integral
import re
from typing import Any
from uuid import UUID


_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_RESOLVER_REASON = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_RESOLVER_STATUSES = frozenset({"RESOLVED", "UNRESOLVED", "AMBIGUOUS"})
_REQUIRED_FIELDS = (
    "account_scope_id",
    "server_id",
    "position_identifier",
    "position_ticket",
    "symbol",
    "magic",
)


def _validate_scope(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("account_scope_id must be a canonical opaque UUID")
    try:
        parsed = UUID(value)
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError("account_scope_id must be a canonical opaque UUID") from error
    if parsed.int == 0 or str(parsed) != value:
        raise ValueError("account_scope_id must be a canonical non-zero UUID")
    return value


def _validate_token(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _SAFE_TOKEN.fullmatch(value):
        raise ValueError(f"{name} must be a non-empty safe token")
    return value


def _validate_positive_id(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, Integral) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive integer identifier")
    return int(value)


def _validate_magic(value: Any) -> int | None:
    if value is None:
        return None
    if not isinstance(value, Integral) or isinstance(value, bool) or value < 0:
        raise ValueError("magic must be a non-negative integer")
    return int(value)


@dataclass(frozen=True, slots=True)
class MT5PositionIdentity:
    """Immutable identity fields, with required and optional values explicit.

    ``position_identifier`` is the stable lifecycle key component. The current
    ``position_ticket`` is required for a complete operational identity but may
    change over time. Order and deal tickets are optional supporting IDs and
    are never substituted for either position field. ``symbol`` is the exact
    MT5 symbol supplied by the caller; it is descriptive/cross-check data, not
    an identity key or an alias for Phoenix's canonical symbol.
    """

    account_scope_id: str | None = None
    server_id: str | None = None
    position_identifier: int | None = None
    position_ticket: int | None = None
    order_ticket: int | None = None
    deal_ticket: int | None = None
    symbol: str | None = None
    magic: int | None = None
    resolver_status: str | None = None
    resolver_reason: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "account_scope_id", _validate_scope(self.account_scope_id))
        object.__setattr__(self, "server_id", _validate_token(self.server_id, "server_id"))
        object.__setattr__(
            self, "position_identifier",
            _validate_positive_id(self.position_identifier, "position_identifier"),
        )
        object.__setattr__(
            self, "position_ticket",
            _validate_positive_id(self.position_ticket, "position_ticket"),
        )
        object.__setattr__(
            self, "order_ticket", _validate_positive_id(self.order_ticket, "order_ticket")
        )
        object.__setattr__(
            self, "deal_ticket", _validate_positive_id(self.deal_ticket, "deal_ticket")
        )
        object.__setattr__(self, "symbol", _validate_token(self.symbol, "symbol"))
        object.__setattr__(self, "magic", _validate_magic(self.magic))

        if self.resolver_status is not None and self.resolver_status not in _RESOLVER_STATUSES:
            raise ValueError("resolver_status is not recognized")
        if self.resolver_reason is not None and (
            not isinstance(self.resolver_reason, str)
            or not _RESOLVER_REASON.fullmatch(self.resolver_reason)
        ):
            raise ValueError("resolver_reason must be a safe reason code")

    @classmethod
    def from_resolution(
        cls,
        resolution: Any,
        *,
        account_scope_id: str | None,
        server_id: str | None,
        symbol: str | None,
        magic: int | None,
    ) -> MT5PositionIdentity:
        """Adapt a Step 6-shaped result without importing the broker module.

        Scope, server, symbol and magic must be supplied by the caller. This
        method never derives or generates them from a ticket or account data.
        """
        status = getattr(resolution, "status", None)
        if status not in _RESOLVER_STATUSES:
            status = "UNRESOLVED"
            reason = "RESOLVER_RESULT_MISSING_OR_INVALID"
        else:
            reason = getattr(resolution, "reason", None)

        return cls(
            account_scope_id=account_scope_id,
            server_id=server_id,
            position_identifier=getattr(resolution, "position_identifier", None),
            position_ticket=getattr(resolution, "position_ticket", None),
            order_ticket=getattr(resolution, "order_ticket", None),
            deal_ticket=getattr(resolution, "deal_ticket", None),
            symbol=symbol,
            magic=magic,
            resolver_status=status,
            resolver_reason=reason,
        )

    @property
    def missing_fields(self) -> tuple[str, ...]:
        return tuple(name for name in _REQUIRED_FIELDS if getattr(self, name) is None)

    @property
    def state(self) -> str:
        if self.resolver_status == "AMBIGUOUS":
            return "AMBIGUOUS"
        if self.missing_fields or self.resolver_status == "UNRESOLVED":
            return "INCOMPLETE"
        return "COMPLETE"

    @property
    def is_complete(self) -> bool:
        return self.state == "COMPLETE"

    @property
    def stable_key(self) -> tuple[str, str, int] | None:
        """Return (scope, server, position_identifier), if those fields exist.

        This is an identity key only. Its presence does not mean the current
        operational ticket is available or the source has been authenticated.
        """
        if (self.account_scope_id is None or self.server_id is None
                or self.position_identifier is None):
            return None
        return self.account_scope_id, self.server_id, self.position_identifier

    def to_dict(self) -> dict[str, Any]:
        """Serialize an explicit allowlist; no arbitrary broker/account fields."""
        return {
            "schema_version": 1,
            "identity_state": self.state,
            "account_scope_id": self.account_scope_id,
            "server_id": self.server_id,
            "position_identifier": self.position_identifier,
            "position_ticket": self.position_ticket,
            "order_ticket": self.order_ticket,
            "deal_ticket": self.deal_ticket,
            "symbol": self.symbol,
            "magic": self.magic,
            "resolver_status": self.resolver_status,
            "resolver_reason": self.resolver_reason,
            "missing_fields": list(self.missing_fields),
        }

    def to_json(self) -> str:
        return json.dumps(
            self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
