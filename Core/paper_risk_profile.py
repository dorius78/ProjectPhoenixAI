"""Local JSON configuration for ordinary paper trading."""

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def _amounts(values, fields):
    if not isinstance(values, dict) or set(values) != set(fields):
        raise ValueError("Invalid paper risk profile fields")
    try:
        amounts = {name: Decimal(value) for name, value in values.items()
                   if isinstance(value, str)}
    except InvalidOperation as exc:
        raise ValueError("Invalid paper risk profile amount") from exc
    if len(amounts) != len(fields) or not all(value.is_finite() for value in amounts.values()):
        raise ValueError("Paper risk amounts must be finite decimal strings")
    return amounts


def load_paper_risk_profile(path, day_start_equity_for_symbol):
    """Return the bridge's risk provider for a versioned local profile.

    The supplied equity function must provide the current paper session's
    opening equity, or None when that reference is unavailable.
    """
    if not callable(day_start_equity_for_symbol):
        raise ValueError("A paper session equity provider is required")
    profile = json.loads(Path(path).read_text(encoding="utf-8"))
    if (not isinstance(profile, dict) or type(profile.get("schema_version")) is not int
            or profile["schema_version"] != 1 or profile.get("account_type") != "ORDINARY"
            or not all(isinstance(profile.get(key), str) and profile[key].strip()
                       for key in ("source", "profile_version"))):
        raise ValueError("Invalid ordinary paper risk profile metadata")

    limits = _amounts(profile.get("limits"), ("risk_per_trade_percent", "daily_loss_percent"))
    if not all(0 < value <= 100 for value in limits.values()):
        raise ValueError("Invalid ordinary paper risk limits")

    symbols = profile.get("symbols")
    if not isinstance(symbols, dict) or not symbols:
        raise ValueError("No symbols in ordinary paper risk profile")
    instruments = {}
    for symbol, values in symbols.items():
        instrument = _amounts(values, (
            "units_per_lot", "estimated_cost_per_lot", "minimum_volume", "maximum_volume", "volume_step",
        ))
        if (not symbol.strip() or instrument["estimated_cost_per_lot"] < 0
                or min(instrument[key] for key in ("units_per_lot", "minimum_volume", "volume_step")) <= 0
                or instrument["maximum_volume"] < instrument["minimum_volume"]):
            raise ValueError("Invalid ordinary paper symbol specification")
        instruments[symbol] = instrument

    def risk_for_symbol(symbol):
        if symbol not in instruments:
            return None
        equity = day_start_equity_for_symbol(symbol)
        if not isinstance(equity, Decimal) or not equity.is_finite() or equity <= 0:
            return None
        return {**limits, **instruments[symbol], "day_start_equity": equity}

    return risk_for_symbol
