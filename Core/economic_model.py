"""Isolated, evidence-gated monetary evaluation for closed trades.

Economic Model V1 deliberately does not connect to a broker or mutate a
portfolio. Callers must supply trade-time instrument terms, observed costs,
and time-valid conversion rates. Missing or unverified inputs remain None.

Conventions used by this version:
* entry/exit prices are mid prices;
* spread values are full bid/ask widths in quote-price units, so half is
  charged on each side;
* slippage values are non-negative adverse price deviations per side;
* commission and financing observations are exact monetary amounts for one
  posting/event (commission cannot be negative; financing may be a credit);
* ``price_value_per_quantity`` converts one price-unit move for one quantity
  unit to ``profit_currency``;
* conversion rates mean target/account-currency units per one source-currency
  unit and are only applied at their evidenced timestamp; the supplied map is
  keyed by ``(from_currency, to_currency, UTC timestamp)``.

These conventions are part of the output contract. They do not assert any
TenTrade-specific values or establish that caller-supplied evidence is
authentic; production callers must verify its source before setting
``Evidence.verified``. Evidence references must be non-secret identifiers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping


MODEL_VERSION = "PHOENIX_ECONOMIC_MODEL_V1"

ASSUMPTIONS = (
    "entry and exit prices are mid prices",
    "each full observed spread incurs half-spread at that side",
    "slippage is a non-negative adverse price deviation at each side",
    "commission and financing values are exact monetary postings",
    "financing charge is signed: positive is a debit, negative is a credit",
    "FX rate is account-currency units per one source-currency unit",
    "instrument multiplier is profit-currency per price-unit per quantity-unit",
    "no rounding is performed; display precision is a caller responsibility",
)

FORMULAS = (
    "arithmetic PnL = sign(BUY:+1, SELL:-1) * (exit - entry) * quantity",
    "gross profit-currency PnL = arithmetic PnL * price_value_per_quantity",
    "spread side cost = full_spread_price / 2 * quantity * price_value_per_quantity",
    "slippage side cost = adverse_slippage_price * quantity * price_value_per_quantity",
    "commission = sum of explicit entry and exit monetary postings",
    "financing = sum of explicit signed financing postings",
    "net account-currency PnL = gross - spread - commission - slippage - financing",
    "FX conversion is applied per posting at its own evidenced timestamp",
)


@dataclass(frozen=True)
class Evidence:
    """Source and effective interval supporting an input value."""

    source: str
    reference: str
    verified: bool
    valid_from: datetime
    valid_until: datetime


@dataclass(frozen=True)
class EconomicTrade:
    symbol: str
    side: str
    entry_price: Any
    exit_price: Any
    quantity: Any
    quantity_unit: str
    opened_at: datetime
    closed_at: datetime
    price_basis: str = "MID"


@dataclass(frozen=True)
class InstrumentTerms:
    """Historically applicable multiplier and currency terms for a symbol."""

    symbol: str
    quantity_unit: str
    price_value_per_quantity: Any
    profit_currency: str
    account_currency: str
    evidence: Evidence


@dataclass(frozen=True)
class PriceObservation:
    """A spread width or adverse slippage in raw quote-price units."""

    value: Any
    observed_at: datetime
    evidence: Evidence


@dataclass(frozen=True)
class MoneyObservation:
    """A single exact charge posting; financing may be negative (a credit)."""

    amount: Any
    currency: str
    observed_at: datetime
    evidence: Evidence


@dataclass(frozen=True)
class TradeCosts:
    spread_entry: PriceObservation | None = None
    spread_exit: PriceObservation | None = None
    slippage_entry: PriceObservation | None = None
    slippage_exit: PriceObservation | None = None
    commission_entry: MoneyObservation | None = None
    commission_exit: MoneyObservation | None = None
    financing: tuple[MoneyObservation, ...] | None = None


@dataclass(frozen=True)
class CurrencyConversion:
    """Explicit direct conversion; no inverse or cross-rate is inferred."""

    from_currency: str
    to_currency: str
    target_per_source: Any
    evidence: Evidence


@dataclass(frozen=True)
class EconomicEvaluation:
    model_version: str
    validation_status: str
    arithmetic_price_pnl: Decimal | None
    arithmetic_pnl_unit: str | None
    profit_currency: str | None
    account_currency: str | None
    gross_pnl_profit_currency: Decimal | None
    gross_pnl_account_currency: Decimal | None
    spread_cost_account_currency: Decimal | None
    commission_cost_account_currency: Decimal | None
    slippage_cost_account_currency: Decimal | None
    financing_cost_account_currency: Decimal | None
    net_pnl_account_currency: Decimal | None
    gross_pnl_verified: bool
    costs_verified: bool
    net_pnl_verified: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
    provenance: Mapping[str, Any] = field(default_factory=dict)
    assumptions: tuple[str, ...] = ASSUMPTIONS
    formulas: tuple[str, ...] = FORMULAS

    financing_debits_account_currency: Decimal | None = None
    financing_credits_account_currency: Decimal | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly representation without float coercion."""
        return {
            "model_version": self.model_version,
            "validation_status": self.validation_status,
            "arithmetic_price_pnl": _decimal_string(self.arithmetic_price_pnl),
            "arithmetic_pnl_unit": self.arithmetic_pnl_unit,
            "profit_currency": self.profit_currency,
            "account_currency": self.account_currency,
            "gross_pnl_profit_currency": _decimal_string(
                self.gross_pnl_profit_currency
            ),
            "gross_pnl_account_currency": _decimal_string(
                self.gross_pnl_account_currency
            ),
            "spread_cost_account_currency": _decimal_string(
                self.spread_cost_account_currency
            ),
            "commission_cost_account_currency": _decimal_string(
                self.commission_cost_account_currency
            ),
            "slippage_cost_account_currency": _decimal_string(
                self.slippage_cost_account_currency
            ),
            "financing_cost_account_currency": _decimal_string(
                self.financing_cost_account_currency
            ),
            "net_pnl_account_currency": _decimal_string(
                self.net_pnl_account_currency
            ),
            "financing_debits_account_currency": _decimal_string(
                self.financing_debits_account_currency
            ),
            "financing_credits_account_currency": _decimal_string(
                self.financing_credits_account_currency
            ),
            "gross_pnl_verified": self.gross_pnl_verified,
            "costs_verified": self.costs_verified,
            "net_pnl_verified": self.net_pnl_verified,
            "reasons": list(self.reasons),
            "provenance": dict(self.provenance),
            "assumptions": list(self.assumptions),
            "formulas": list(self.formulas),
        }


def _decimal_string(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _as_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _as_utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime) or value.tzinfo is None:
        return None
    try:
        offset = value.utcoffset()
    except (OverflowError, ValueError):
        return None
    if offset is None:
        return None
    try:
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None


def _currency(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    return normalized if re.fullmatch(r"[A-Z][A-Z0-9]{2,7}", normalized) else None


def _evidence_payload(evidence: Any) -> dict[str, Any] | None:
    if not isinstance(evidence, Evidence):
        return None
    return {
        "source": evidence.source,
        "reference": evidence.reference,
        "verified": evidence.verified is True,
        "valid_from": evidence.valid_from.isoformat()
        if isinstance(evidence.valid_from, datetime) else None,
        "valid_until": evidence.valid_until.isoformat()
        if isinstance(evidence.valid_until, datetime) else None,
    }


class EconomicModelV1:
    """Pure evaluator for one closed trade; it has no broker/portfolio access."""

    @staticmethod
    def financing_components(row):
        """Read the explicit account-currency totals and their ledger evidence."""
        from decimal import Inexact, localcontext

        def amount(value):
            if isinstance(value, bool) or not isinstance(value, (str, Decimal, float, int)):
                raise ValueError("invalid financing amount")
            result = Decimal(str(value))
            if not result.is_finite():
                raise ValueError("nonfinite financing amount")
            return result

        try:
            debits = amount(row["financing_debits"])
            credits = amount(row["financing_credits"])
            provenance = row["provenance"]
            components = provenance["financing_components"]
            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                if (min(debits, credits) < 0 or debits - credits != amount(row["financing_cost"])
                        or debits != amount(components["debits"]) or credits != amount(components["credits"])):
                    raise ValueError("financing components do not reconcile")
            postings = [v for k, v in provenance.items() if isinstance(k, str) and re.fullmatch(r"financing_[0-9]+", k)]
            if len(postings) < (2 if debits and credits else 1) or any(
                not isinstance(e, dict) or e.get("verified") is not True
                or any(not isinstance(e.get(k), str) or not e[k].strip() for k in ("source", "reference"))
                for e in postings
            ):
                raise ValueError("missing verified financing postings")

            refs = set()
            posting_amounts = []

            for posting in postings:
                ref = (posting["source"], posting["reference"])
                if ref in refs:
                    raise ValueError("duplicate financing evidence")
                refs.add(ref)

                converted = amount(posting["account_amount"])
                posting_amounts.append(converted)

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True

                posting_debits = sum(
                    (v for v in posting_amounts if v > 0),
                    Decimal(0),
                )
                posting_credits = sum(
                    (-v for v in posting_amounts if v < 0),
                    Decimal(0),
                )

                if posting_debits != debits or posting_credits != credits:
                    raise ValueError(
                        "financing postings do not reconcile"
                    )

        except (ArithmeticError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError("invalid financing evidence") from exc
        return debits, credits

    @staticmethod
    def reprice_accounting_costs(
        *,
        gross_pnl: Decimal,
        spread_cost: Decimal,
        commission_cost: Decimal,
        slippage_cost: Decimal,
        financing_debits: Decimal,
        financing_credits: Decimal,
        cost_multiplier: Decimal,
        slippage_multiplier: Decimal,
    ) -> dict[str, Decimal]:
        """Reprice a validated ledger row without simulating a new execution.

        Financing debits receive the non-slippage cost multiplier; financing
        credits are excluded under cost stress and preserved otherwise.
        """
        from decimal import Inexact, localcontext

        values = (
            gross_pnl,
            spread_cost,
            commission_cost,
            slippage_cost,
            financing_debits,
            financing_credits,
            cost_multiplier,
            slippage_multiplier,
        )
        if any(not isinstance(value, Decimal) or not value.is_finite() for value in values):
            raise ValueError("accounting stress inputs must be finite Decimals")
        if min(spread_cost, commission_cost, slippage_cost, financing_debits, financing_credits) < 0:
            raise ValueError("transaction costs cannot be negative")
        if cost_multiplier < 1 or slippage_multiplier < 1:
            raise ValueError("stress multipliers cannot reduce observed costs")

        with localcontext() as context:
            context.prec = 64
            context.traps[Inexact] = True
            stressed_spread = spread_cost * cost_multiplier
            stressed_commission = commission_cost * cost_multiplier
            stressed_slippage = slippage_cost * slippage_multiplier
            stressed_debits = financing_debits * cost_multiplier
            stressed_credits = Decimal(0) if cost_multiplier > 1 else financing_credits
            stressed_financing = stressed_debits - stressed_credits
            net = (
                gross_pnl
                - stressed_spread
                - stressed_commission
                - stressed_slippage
                - stressed_financing
            )
        return {
            "gross_pnl": gross_pnl,
            "spread_cost": stressed_spread,
            "commission_cost": stressed_commission,
            "slippage_cost": stressed_slippage,
            "financing_cost": stressed_financing,
            "financing_debits": stressed_debits,
            "financing_credits": stressed_credits,
            "net_pnl": net,
        }

    def estimate_stop_loss_per_lot(
        self, *, symbol, side, entry, stop_loss,
        instrument, estimated_cost_per_lot,
        cost_evidence, evaluated_at, conversions=None,
    ) -> Decimal | None:
        """Estimate stop loss in account currency, not realized PnL.

        Instrument quantity must be expressed in lots.
        Costs are prospective account-currency estimates per lot.
        No future execution price or conversion rate is guaranteed.
        """
        try:
            at = _as_utc(evaluated_at)
            if at is None or side not in ("BUY", "SELL"):
                return None

            if not isinstance(instrument, InstrumentTerms):
                return None

            if (
                not isinstance(symbol, str)
                or not symbol.strip()
                or instrument.symbol != symbol
                or instrument.quantity_unit != "lots"
            ):
                return None

            values = (
                entry, stop_loss,
                instrument.price_value_per_quantity,
                estimated_cost_per_lot,
            )

            if not all(
                isinstance(v, Decimal) and v.is_finite()
                for v in values
            ):
                return None

            multiplier = instrument.price_value_per_quantity

            if min(entry, stop_loss, multiplier) <= 0:
                return None

            if estimated_cost_per_lot < 0:
                return None

            if side == "BUY" and stop_loss >= entry:
                return None

            if side == "SELL" and stop_loss <= entry:
                return None

            reasons = []

            if not self._valid_evidence(
                instrument.evidence, at, at,
                "instrument", reasons,
            ):
                return None

            if not self._valid_evidence(
                cost_evidence, at, at,
                "estimated costs", reasons,
            ):
                return None

            gross_loss = abs(entry - stop_loss) * multiplier

            converted = self._convert(
                gross_loss,
                _currency(instrument.profit_currency),
                _currency(instrument.account_currency),
                at,
                conversions if conversions is not None else {},
                "estimated stop loss",
                {},
                reasons,
            )

            if converted is None:
                return None

            total = converted + estimated_cost_per_lot

            return total if total.is_finite() and total > 0 else None

        except (ArithmeticError, TypeError, ValueError, AttributeError):
            return None

    def evaluate(
        self,
        trade: EconomicTrade,
        instrument: InstrumentTerms | None = None,
        costs: TradeCosts | None = None,
        conversions: Mapping[tuple[str, str, datetime], CurrencyConversion] | None = None,
    ) -> EconomicEvaluation:
        try:
            return self._evaluate(trade, instrument, costs, conversions)
        except (ArithmeticError, AttributeError, TypeError, ValueError):
            # Malformed caller data must never escape as a partially computed
            # monetary result or be silently replaced with zero.
            return self._not_validated(["economic input could not be safely evaluated"])

    def _evaluate(
        self,
        trade: EconomicTrade,
        instrument: InstrumentTerms | None,
        costs: TradeCosts | None,
        conversions: Mapping[tuple[str, str, datetime], CurrencyConversion] | None,
    ) -> EconomicEvaluation:
        reasons: list[str] = []
        provenance: dict[str, Any] = {}
        if conversions is None:
            conversions = {}
        elif not isinstance(conversions, Mapping):
            reasons.append("currency conversions must be an explicit mapping")
            conversions = {}

        if not isinstance(trade, EconomicTrade):
            return self._not_validated(["trade input is missing or invalid"])

        symbol = trade.symbol.strip().upper() if isinstance(trade.symbol, str) else ""
        side = trade.side.strip().upper() if isinstance(trade.side, str) else ""
        entry = _as_decimal(trade.entry_price)
        exit_price = _as_decimal(trade.exit_price)
        quantity = _as_decimal(trade.quantity)
        opened_at = _as_utc(trade.opened_at)
        closed_at = _as_utc(trade.closed_at)
        quantity_unit = (
            trade.quantity_unit.strip()
            if isinstance(trade.quantity_unit, str) else ""
        )

        if not symbol:
            reasons.append("trade symbol is missing")
        if side not in {"BUY", "SELL"}:
            reasons.append("side must be BUY or SELL")
        if entry is None or entry <= 0:
            reasons.append("entry price must be finite and positive")
        if exit_price is None or exit_price <= 0:
            reasons.append("exit price must be finite and positive")
        if quantity is None or quantity <= 0:
            reasons.append("quantity must be finite and positive")
        if not quantity_unit:
            reasons.append("quantity unit is missing")
        if opened_at is None or closed_at is None:
            reasons.append("trade timestamps must be timezone-aware")
        elif closed_at < opened_at:
            reasons.append("closed_at precedes opened_at")

        arithmetic = None
        arithmetic_unit = None
        if side in {"BUY", "SELL"} and entry is not None and exit_price is not None \
                and quantity is not None and quantity > 0:
            direction = Decimal(1) if side == "BUY" else Decimal(-1)
            arithmetic = (exit_price - entry) * quantity * direction
            if quantity_unit:
                arithmetic_unit = f"price_unit*{quantity_unit}"

        price_basis = (
            trade.price_basis.strip().upper()
            if isinstance(trade.price_basis, str) else ""
        )
        if price_basis != "MID":
            reasons.append("price_basis must be MID for spread accounting in V1")

        profit_currency = None
        account_currency = None
        multiplier = None
        terms_valid = False
        if not isinstance(instrument, InstrumentTerms):
            reasons.append("historical instrument terms are missing")
        else:
            terms_symbol = (
                instrument.symbol.strip().upper()
                if isinstance(instrument.symbol, str) else ""
            )
            terms_unit = (
                instrument.quantity_unit.strip()
                if isinstance(instrument.quantity_unit, str) else ""
            )
            profit_currency = _currency(instrument.profit_currency)
            account_currency = _currency(instrument.account_currency)
            multiplier = _as_decimal(instrument.price_value_per_quantity)
            if terms_symbol != symbol:
                reasons.append("instrument terms symbol does not match trade")
            if terms_unit != quantity_unit:
                reasons.append("instrument quantity unit does not match trade")
            if profit_currency is None:
                reasons.append("instrument profit currency is invalid")
            if account_currency is None:
                reasons.append("account currency is invalid")
            if multiplier is None or multiplier <= 0:
                reasons.append("price value multiplier must be finite and positive")
            evidence_ok = self._valid_evidence(
                instrument.evidence,
                opened_at,
                closed_at,
                "instrument terms",
                reasons,
            )
            terms_valid = bool(
                terms_symbol == symbol
                and terms_unit == quantity_unit
                and profit_currency
                and account_currency
                and multiplier is not None
                and multiplier > 0
                and evidence_ok
                and opened_at is not None
                and closed_at is not None
                and closed_at >= opened_at
            )
            provenance["instrument_terms"] = _evidence_payload(instrument.evidence)
            if not terms_valid:
                # Do not expose currency labels from unverified or mismatched
                # instrument terms as trusted economic metadata.
                profit_currency = None
                account_currency = None

        gross_profit_currency = None
        gross_account_currency = None
        gross_verified = False
        if terms_valid and arithmetic is not None and multiplier is not None:
            gross_profit_currency = arithmetic * multiplier
            gross_verified = True
            gross_account_currency = self._convert(
                gross_profit_currency,
                profit_currency,
                account_currency,
                closed_at,
                conversions,
                "gross PnL",
                provenance,
                reasons,
            )
        else:
            reasons.append("verified monetary gross PnL is unavailable")

        spread_cost = self._price_cost(
            "spread",
            costs.spread_entry if isinstance(costs, TradeCosts) else None,
            costs.spread_exit if isinstance(costs, TradeCosts) else None,
            trade,
            opened_at,
            closed_at,
            quantity,
            multiplier if terms_valid else None,
            profit_currency if terms_valid else None,
            account_currency,
            conversions,
            scale=Decimal("0.5"),
            provenance=provenance,
            reasons=reasons,
        )
        slippage_cost = self._price_cost(
            "slippage",
            costs.slippage_entry if isinstance(costs, TradeCosts) else None,
            costs.slippage_exit if isinstance(costs, TradeCosts) else None,
            trade,
            opened_at,
            closed_at,
            quantity,
            multiplier if terms_valid else None,
            profit_currency if terms_valid else None,
            account_currency,
            conversions,
            scale=Decimal(1),
            provenance=provenance,
            reasons=reasons,
        )
        commission_cost = self._money_cost(
            "commission",
            (
                costs.commission_entry,
                costs.commission_exit,
            ) if isinstance(costs, TradeCosts) else None,
            opened_at,
            closed_at,
            account_currency,
            conversions,
            allow_credit=False,
            provenance=provenance,
            reasons=reasons,
        )
        financing_cost = self._money_cost(
            "financing",
            costs.financing if isinstance(costs, TradeCosts) else None,
            opened_at,
            closed_at,
            account_currency,
            conversions,
            allow_credit=True,
            provenance=provenance,
            reasons=reasons,
        )

        costs_verified = all(
            value is not None
            for value in (spread_cost, commission_cost, slippage_cost, financing_cost)
        )
        net = None
        if gross_account_currency is not None and costs_verified and not reasons:
            # Financing is signed; subtracting a negative value adds the credit.
            net = (
                gross_account_currency
                - spread_cost
                - commission_cost
                - slippage_cost
                - financing_cost
            )

        components = provenance.get("financing_components", {})
        financing_debits = None
        financing_credits = None
        if financing_cost is not None and components:
            financing_debits = Decimal(components["debits"])
            financing_credits = Decimal(components["credits"])
            if financing_debits - financing_credits != financing_cost:
                financing_debits = None
                financing_credits = None

        validation_status = "VALIDATED" if net is not None else "NOT_VALIDATED"
        return EconomicEvaluation(
            model_version=MODEL_VERSION,
            validation_status=validation_status,
            arithmetic_price_pnl=arithmetic,
            arithmetic_pnl_unit=arithmetic_unit,
            profit_currency=profit_currency,
            account_currency=account_currency,
            gross_pnl_profit_currency=gross_profit_currency,
            gross_pnl_account_currency=gross_account_currency,
            spread_cost_account_currency=spread_cost,
            commission_cost_account_currency=commission_cost,
            slippage_cost_account_currency=slippage_cost,
            financing_cost_account_currency=financing_cost,
            financing_debits_account_currency=financing_debits,
            financing_credits_account_currency=financing_credits,
            net_pnl_account_currency=net,
            gross_pnl_verified=gross_verified,
            costs_verified=costs_verified,
            net_pnl_verified=net is not None,
            reasons=tuple(dict.fromkeys(reasons)),
            provenance=provenance,
        )

    @staticmethod
    def _not_validated(reasons: list[str]) -> EconomicEvaluation:
        return EconomicEvaluation(
            model_version=MODEL_VERSION,
            validation_status="NOT_VALIDATED",
            arithmetic_price_pnl=None,
            arithmetic_pnl_unit=None,
            profit_currency=None,
            account_currency=None,
            gross_pnl_profit_currency=None,
            gross_pnl_account_currency=None,
            spread_cost_account_currency=None,
            commission_cost_account_currency=None,
            slippage_cost_account_currency=None,
            financing_cost_account_currency=None,
            net_pnl_account_currency=None,
            gross_pnl_verified=False,
            costs_verified=False,
            net_pnl_verified=False,
            reasons=tuple(reasons),
        )

    @staticmethod
    def _valid_evidence(
        evidence: Any,
        start: datetime | None,
        end: datetime | None,
        label: str,
        reasons: list[str],
    ) -> bool:
        if not isinstance(evidence, Evidence):
            reasons.append(f"{label} evidence is missing")
            return False
        valid_from = _as_utc(evidence.valid_from)
        valid_until = _as_utc(evidence.valid_until)
        if evidence.verified is not True:
            reasons.append(f"{label} evidence is not verified")
            return False
        if (
            not isinstance(evidence.source, str)
            or not evidence.source.strip()
            or not isinstance(evidence.reference, str)
            or not evidence.reference.strip()
        ):
            reasons.append(f"{label} provenance source/reference is missing")
            return False
        if valid_from is None or valid_until is None or valid_until < valid_from:
            reasons.append(f"{label} evidence validity interval is invalid")
            return False
        if start is None or end is None or valid_from > start or valid_until < end:
            reasons.append(f"{label} evidence does not cover the required time")
            return False
        return True

    def _convert(
        self,
        amount: Decimal,
        source_currency: str | None,
        target_currency: str | None,
        at: datetime | None,
        conversions: Mapping[tuple[str, str, datetime], CurrencyConversion],
        label: str,
        provenance: dict[str, Any],
        reasons: list[str],
    ) -> Decimal | None:
        if source_currency is None or target_currency is None:
            reasons.append(f"{label} currency conversion is unavailable")
            return None
        if source_currency == target_currency:
            provenance.setdefault("currency_conversions", {})[
                f"{source_currency}->{target_currency}@identity"
            ] = {"rate": "1", "source": "identity"}
            return amount
        conversion = conversions.get((source_currency, target_currency, at))
        if not isinstance(conversion, CurrencyConversion):
            reasons.append(
                f"{label} requires explicit {source_currency}->{target_currency} rate"
            )
            return None
        rate = _as_decimal(conversion.target_per_source)
        if (
            _currency(conversion.from_currency) != source_currency
            or _currency(conversion.to_currency) != target_currency
            or rate is None
            or rate <= 0
        ):
            reasons.append(f"{label} conversion terms are invalid")
            return None
        if not self._valid_evidence(
            conversion.evidence, at, at, f"{label} currency conversion", reasons
        ):
            return None
        key = f"{source_currency}->{target_currency}@{at.isoformat() if at else 'unknown'}"
        provenance.setdefault("currency_conversions", {})[key] = {
            "rate": format(rate, "f"),
            "source": conversion.evidence.source,
            "reference": conversion.evidence.reference,
            "valid_from": conversion.evidence.valid_from.isoformat(),
            "valid_until": conversion.evidence.valid_until.isoformat(),
        }
        converted = amount * rate
        return converted if converted.is_finite() else None

    def _price_cost(
        self,
        label: str,
        entry_observation: PriceObservation | None,
        exit_observation: PriceObservation | None,
        trade: EconomicTrade,
        opened_at: datetime | None,
        closed_at: datetime | None,
        quantity: Decimal | None,
        multiplier: Decimal | None,
        profit_currency: str | None,
        account_currency: str | None,
        conversions: Mapping[tuple[str, str, datetime], CurrencyConversion],
        *,
        scale: Decimal,
        provenance: dict[str, Any],
        reasons: list[str],
    ) -> Decimal | None:
        if not isinstance(trade.price_basis, str) or trade.price_basis.strip().upper() != "MID":
            return None
        if entry_observation is None or exit_observation is None:
            reasons.append(f"{label} entry/exit observations are incomplete")
            return None
        if quantity is None or multiplier is None or profit_currency is None:
            reasons.append(f"{label} cannot be valued without verified instrument terms")
            return None
        observations = (("entry", entry_observation, opened_at), ("exit", exit_observation, closed_at))
        converted_values: list[Decimal] = []
        for phase, observation, expected_at in observations:
            value = _as_decimal(observation.value)
            observed_at = _as_utc(observation.observed_at)
            if value is None or value < 0:
                reasons.append(f"{label} {phase} value must be finite and non-negative")
                return None
            if observed_at is None or expected_at is None or observed_at != expected_at:
                reasons.append(f"{label} {phase} timestamp does not match trade timestamp")
                return None
            if not self._valid_evidence(
                observation.evidence, observed_at, observed_at,
                f"{label} {phase}", reasons
            ):
                return None
            provenance[f"{label}_{phase}"] = _evidence_payload(observation.evidence)
            native = value * scale * quantity * multiplier
            converted = self._convert(
                native,
                profit_currency,
                account_currency,
                observed_at,
                conversions,
                f"{label} {phase}",
                provenance,
                reasons,
            )
            if converted is None:
                return None
            converted_values.append(converted)
        result = sum(converted_values, Decimal(0))
        return result if result.is_finite() else None

    def _money_cost(
        self,
        label: str,
        observations: tuple[MoneyObservation | None, ...] | tuple[MoneyObservation, ...] | None,
        opened_at: datetime | None,
        closed_at: datetime | None,
        account_currency: str | None,
        conversions: Mapping[tuple[str, str, datetime], CurrencyConversion],
        *,
        allow_credit: bool,
        provenance: dict[str, Any],
        reasons: list[str],
    ) -> Decimal | None:
        if observations is None:
            reasons.append(f"{label} observations are missing")
            return None
        if not isinstance(observations, tuple) or not observations:
            reasons.append(f"{label} observations must be a non-empty tuple")
            return None
        if label in {"commission", "financing"}:
            evidence_refs = [
                (item.evidence.source, item.evidence.reference)
                for item in observations
                if isinstance(item, MoneyObservation)
                and isinstance(item.evidence, Evidence)
                and isinstance(item.evidence.source, str)
                and isinstance(item.evidence.reference, str)
            ]
            if len(evidence_refs) != len(set(evidence_refs)):
                reasons.append(f"{label} contains duplicate evidence references")
                return None
        converted_values: list[Decimal] = []
        for index, observation in enumerate(observations):
            if not isinstance(observation, MoneyObservation):
                reasons.append(f"{label} observation {index} is missing or invalid")
                return None
            amount = _as_decimal(observation.amount)
            currency = _currency(observation.currency)
            observed_at = _as_utc(observation.observed_at)
            if amount is None or (not allow_credit and amount < 0):
                qualifier = "finite" if allow_credit else "finite and non-negative"
                reasons.append(f"{label} amount must be {qualifier}")
                return None
            if currency is None:
                reasons.append(f"{label} currency is invalid")
                return None
            if observed_at is None or opened_at is None or closed_at is None:
                reasons.append(f"{label} timestamp is unavailable")
                return None
            if not opened_at <= observed_at <= closed_at:
                reasons.append(f"{label} timestamp falls outside the trade")
                return None
            if label == "commission":
                expected_at = opened_at if index == 0 else closed_at
                if observed_at != expected_at:
                    reasons.append(f"commission posting timestamp does not match trade side")
                    return None
            if not self._valid_evidence(
                observation.evidence, observed_at, observed_at,
                f"{label} observation {index}", reasons
            ):
                return None
            provenance[f"{label}_{index}"] = _evidence_payload(observation.evidence)
            converted = self._convert(
                amount,
                currency,
                account_currency,
                observed_at,
                conversions,
                f"{label} observation {index}",
                provenance,
                reasons,
            )
            if converted is None:
                return None
            if label == "financing":
                provenance[f"financing_{index}"].update({
                    "native_amount": format(amount, "f"),
                    "native_currency": currency,
                    "account_currency": account_currency,
                    "account_amount": format(converted, "f"),
                    "observed_at": observed_at.isoformat(),
                })
            converted_values.append(converted)
        if label == "financing":
            debits = sum(
                (v for v in converted_values if v > 0),
                Decimal(0),
            )
            credits = sum(
                (-v for v in converted_values if v < 0),
                Decimal(0),
            )
            provenance["financing_components"] = {
                "debits": format(debits, "f"),
                "credits": format(credits, "f"),
            }
        result = sum(converted_values, Decimal(0))
        return result if result.is_finite() else None
