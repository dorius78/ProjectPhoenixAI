"""Translate a validated position identity into V10 workflow identity fields."""

from __future__ import annotations

import re
from typing import TypedDict

from Core.mt5_position_identity import MT5PositionIdentity


# Match the V10 journal token contract without importing the storage layer.
_JOURNAL_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_SQLITE_INTEGER_MAX = (1 << 63) - 1


class JournalIdentityFields(TypedDict):
    account_scope_id: str
    server_id: str
    position_identifier: str
    position_ticket: str
    opening_order_ticket: str | None
    opening_deal_ticket: str | None
    symbol: str
    broker_symbol: str
    magic: int


def to_journal_identity(
    identity: MT5PositionIdentity, *, phoenix_symbol: str
) -> JournalIdentityFields:
    """Prepare identity kwargs for create_workflow using structural data only.

    The caller supplies the exact canonical Phoenix symbol and any separate
    workflow inputs, such as initial volume and creation time. This function
    does not resolve symbol mappings, attest provenance, or persist anything.
    """
    if not isinstance(identity, MT5PositionIdentity):
        raise TypeError("identity must be an MT5PositionIdentity")
    key = identity.stable_key
    ticket, broker_symbol, magic = identity.position_ticket, identity.symbol, identity.magic
    if not identity.is_complete or key is None or ticket is None or broker_symbol is None or magic is None:
        raise ValueError("a complete MT5 position identity is required")
    if not isinstance(phoenix_symbol, str) or not _JOURNAL_TOKEN.fullmatch(phoenix_symbol):
        raise ValueError("phoenix_symbol must be an explicit valid journal token")
    if not _JOURNAL_TOKEN.fullmatch(broker_symbol):
        raise ValueError("broker_symbol must be a valid journal token")
    if magic > _SQLITE_INTEGER_MAX:
        raise ValueError("magic exceeds the V10 SQLite INTEGER range")

    scope, server, identifier = key
    return {
        "account_scope_id": scope,
        "server_id": server,
        "position_identifier": str(identifier),
        "position_ticket": str(ticket),
        "opening_order_ticket": (
            str(identity.order_ticket) if identity.order_ticket is not None else None
        ),
        "opening_deal_ticket": (
            str(identity.deal_ticket) if identity.deal_ticket is not None else None
        ),
        "symbol": phoenix_symbol,
        "broker_symbol": broker_symbol,
        "magic": magic,
    }
