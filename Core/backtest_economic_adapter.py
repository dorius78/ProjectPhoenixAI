"""Backtest-only adapter from closed trade records to Economic Model V1.

The adapter is deliberately separate from the live/DEMO execution paths. It
does not infer quantity units, quote basis, contract terms, costs, or FX rates
from ``trade['pnl']`` or current broker metadata. An optional input provider
must return explicit, time-valid economic evidence; otherwise the model stays
NOT_VALIDATED.
"""

from dataclasses import dataclass
from typing import Callable, Mapping
from datetime import datetime

from Core.economic_model import (
    CurrencyConversion,
    EconomicEvaluation,
    EconomicModelV1,
    EconomicTrade,
    InstrumentTerms,
    TradeCosts,
)


@dataclass(frozen=True)
class BacktestEconomicInputs:
    """Explicit per-run inputs; this is not populated from broker defaults."""

    quantity_unit: str
    price_basis: str
    instrument: InstrumentTerms | None
    costs: TradeCosts | None
    conversions: Mapping[tuple[str, str, datetime], CurrencyConversion]


class BacktestEconomicAdapter:
    """Evaluate a Core closed-trade record without changing that record."""

    def __init__(self, model=None, inputs_provider: Callable | None = None):
        self.model = model or EconomicModelV1()
        self.inputs_provider = inputs_provider

    def evaluate_trade(self, trade: dict) -> EconomicEvaluation:
        inputs = None
        provider_error = False
        if self.inputs_provider is not None:
            try:
                inputs = self.inputs_provider(trade)
            except Exception:
                # A missing/failed evidence source is a validation failure,
                # never a reason to fall back to guessed terms or zero costs.
                provider_error = True

        if inputs is not None and not isinstance(inputs, BacktestEconomicInputs):
            inputs = None
            provider_error = True

        economic_trade = EconomicTrade(
            symbol=trade.get("symbol", ""),
            side=trade.get("side", ""),
            entry_price=trade.get("entry"),
            exit_price=trade.get("exit"),
            quantity=trade.get("size"),
            quantity_unit=inputs.quantity_unit if inputs is not None else "",
            opened_at=trade.get("open_time"),
            closed_at=trade.get("close_time"),
            # The Core history does not carry a verified price basis. Require
            # the evidence provider to state MID explicitly before costs can
            # be evaluated and avoid assuming that Close is a mid price.
            price_basis=inputs.price_basis if inputs is not None else "UNKNOWN",
        )
        result = self.model.evaluate(
            economic_trade,
            instrument=inputs.instrument if inputs is not None else None,
            costs=inputs.costs if inputs is not None else None,
            conversions=inputs.conversions if inputs is not None else None,
        )

        if provider_error:
            from dataclasses import replace

            result = replace(
                result,
                validation_status="NOT_VALIDATED",
                net_pnl_account_currency=None,
                net_pnl_verified=False,
                reasons=tuple(dict.fromkeys(
                    (*result.reasons, "backtest economic input provider failed")
                )),
            )
        return result
