from dataclasses import dataclass
from Core.mt5_position_identity import (
    _validate_scope,
    _validate_token,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PaperPositionIdentity:
    account_scope_id: str
    server_id: str
    position_id: str
    account_currency: str

    def __post_init__(self):
        _validate_scope(self.account_scope_id)
        _validate_scope(self.position_id)
        _validate_token(self.server_id, "server_id")

        currency = self.account_currency
        if (
            not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or currency != currency.upper()
        ):
            raise ValueError("INVALID_ACCOUNT_CURRENCY")

    @property
    def trade_id(self):
        return (
            f"PAPER:{self.account_scope_id}:"
            f"{self.position_id}"
        )
