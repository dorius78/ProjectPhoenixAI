"""Backtest-only adapter from closed trade records to Economic Model V1.

The adapter is deliberately separate from the live/DEMO execution paths. It
does not infer quantity units, quote basis, contract terms, costs, or FX rates
from ``trade['pnl']`` or current broker metadata. An optional input provider
must return explicit, time-valid economic evidence; otherwise the model stays
NOT_VALIDATED.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import sqlite3
from typing import Callable, Mapping

from Core.economic_evidence_verifier import (
    EconomicEvidenceVerificationReport,
    EconomicEvidenceVerifier,
)
from Core.economic_model import Evidence
from Database.economic_evidence_audit_journal import (
    EconomicEvidenceAuditJournal,
    EconomicEvidenceAuditJournalError,
)
from Database.economic_evidence_store import EconomicEvidenceRecord

from Core.economic_model import (
    CurrencyConversion,
    EconomicEvaluation,
    EconomicModelV1,
    EconomicTrade,
    InstrumentTerms,
    MoneyObservation,
    PriceObservation,
    TradeCosts,
)


@dataclass(frozen=True)
class EconomicEvidenceReviewBinding:
    """Offline review artifacts for one immutable evidence record."""

    record: EconomicEvidenceRecord
    report: EconomicEvidenceVerificationReport
    report_id: str
    report_sha256: str
    journal: EconomicEvidenceAuditJournal


@dataclass(frozen=True)
class BacktestEconomicInputs:
    """Explicit per-run inputs; this is not populated from broker defaults."""

    quantity_unit: str
    price_basis: str
    instrument: InstrumentTerms | None
    costs: TradeCosts | None
    conversions: Mapping[tuple[str, str, datetime], CurrencyConversion]
    broker_symbol: str | None = None
    price_basis_evidence: Evidence | None = None
    entry_price_evidence: Evidence | None = None
    exit_price_evidence: Evidence | None = None
    evidence_reviews: Mapping[str, EconomicEvidenceReviewBinding] = field(
        default_factory=dict
    )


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
            result = replace(
                result,
                validation_status="NOT_VALIDATED",
                net_pnl_account_currency=None,
                net_pnl_verified=False,
                reasons=tuple(dict.fromkeys(
                    (*result.reasons, "backtest economic input provider failed")
                )),
            )
        provenance = dict(result.provenance)
        provenance["source_evidence_review"] = self._review_source_evidence(
            trade, inputs
        )
        result = replace(result, provenance=provenance)
        return result

    @classmethod
    def _review_source_evidence(cls, trade, inputs):
        blocked = {
            "status": "BLOCKED_NO_EVIDENCE_BINDINGS",
            "operational_gate": "BLOCKED",
            "model_eligible": False,
            "bound_roles": [],
            "issues": [],
        }
        if inputs is None:
            blocked["issues"] = ["economic inputs are unavailable"]
            return blocked
        if not isinstance(inputs.evidence_reviews, Mapping):
            blocked["status"] = "BLOCKED_INVALID_REVIEW_BINDINGS"
            blocked["issues"] = ["evidence_reviews must be a role-to-review mapping"]
            return blocked

        expected = cls._expected_evidence(trade, inputs)
        reviews = inputs.evidence_reviews
        if any(not isinstance(role, str) for role in reviews):
            blocked["status"] = "BLOCKED_INVALID_REVIEW_BINDINGS"
            blocked["issues"] = ["evidence review roles must be strings"]
            return blocked
        issues = []
        if inputs.conversions is not None and not isinstance(inputs.conversions, Mapping):
            issues.append("currency conversion mapping is invalid")
        if inputs.broker_symbol is None:
            issues.append("broker symbol binding is missing")
        if (
            isinstance(inputs.instrument, InstrumentTerms)
            and inputs.quantity_unit != inputs.instrument.quantity_unit
        ):
            issues.append("quantity unit does not match instrument terms")
        for role in sorted(set(expected) - set(reviews)):
            issues.append(f"review binding is missing: {role}")
        for role in sorted(set(reviews) - set(expected)):
            issues.append(f"unused review binding: {role}")

        valid_records = []
        for role in sorted(set(expected).intersection(reviews)):
            binding = reviews[role]
            expected_item = expected[role]
            if not isinstance(binding, EconomicEvidenceReviewBinding):
                issues.append(f"{role}: review binding has an invalid type")
                continue
            record = binding.record
            evidence, evidence_type, value, unit, currency, from_currency, to_currency, symbol, period = expected_item
            if not isinstance(record, EconomicEvidenceRecord):
                issues.append(f"{role}: evidence record has an invalid type")
                continue
            valid_records.append(record)
            if evidence is None:
                issues.append(f"{role}: model input evidence is missing")
            elif not cls._evidence_matches_record(evidence, record):
                issues.append(f"{role}: model evidence provenance differs from the record")

            expected_fields = (
                ("canonical_symbol", symbol),
                ("broker_symbol", inputs.broker_symbol),
                ("evidence_type", evidence_type),
                ("unit", unit),
                ("currency", currency),
                ("from_currency", from_currency),
                ("to_currency", to_currency),
            )
            for field_name, expected_value in expected_fields:
                if getattr(record, field_name) != expected_value:
                    issues.append(f"{role}: record {field_name} does not match model input")
            if not cls._values_match(evidence_type, record.value, value):
                issues.append(f"{role}: record value does not match model input")
            if record.evidence_scope != "HISTORICAL":
                issues.append(f"{role}: record is not historical evidence")
            if record.verification_status != "HISTORICAL_VERIFIED":
                issues.append(f"{role}: record is not marked historical verified")
            if not isinstance(record.original_content_sha256, str) or len(
                record.original_content_sha256
            ) != 64:
                issues.append(f"{role}: original source-content SHA-256 is missing")
            if not cls._record_covers(record, period):
                issues.append(f"{role}: record validity does not cover its model input time")
            issues.extend(
                f"{role}: {item}"
                for item in cls._review_artifact_issues(binding, period)
            )

        if valid_records:
            reviewed_times = [
                cls._utc(binding.report.reviewed_at_utc)
                for binding in reviews.values()
                if isinstance(binding, EconomicEvidenceReviewBinding)
                and isinstance(binding.report, EconomicEvidenceVerificationReport)
            ]
            if not reviewed_times or any(value is None for value in reviewed_times):
                issues.append("review timestamp is missing or invalid")
            else:
                cross_check = EconomicEvidenceVerifier().validate(
                    valid_records, reviewed_at_utc=max(reviewed_times)
                )
                if any(item.conflict_hashes for item in cross_check.results):
                    issues.append("overlapping evidence records conflict")
                if any(
                    item.workflow_state == "DUPLICATE_INPUT"
                    for item in cross_check.results
                ):
                    issues.append("duplicate evidence records are bound to multiple inputs")

        status = (
            "BLOCKED_NO_EVIDENCE_BINDINGS"
            if not reviews
            else "BLOCKED_BINDING_INCOMPLETE_OR_INVALID"
            if issues
            else "REVIEWED_OFFLINE_NOT_AUTHORIZED"
        )
        if not issues and reviews:
            issues.append(
                "offline review artifacts do not authenticate the source authority"
            )
        elif not reviews and not issues:
            issues.append("no evidence review artifacts were supplied")
        return {
            "status": status,
            "operational_gate": "BLOCKED",
            "model_eligible": False,
            "bound_roles": sorted(set(expected).intersection(reviews)),
            "issues": issues,
        }

    @classmethod
    def _expected_evidence(cls, trade, inputs):
        opened_at = cls._utc(trade.get("open_time"))
        closed_at = cls._utc(trade.get("close_time"))
        symbol = trade.get("symbol")
        symbol = symbol.strip().upper() if isinstance(symbol, str) else ""
        expected = {}

        def add(role, evidence, evidence_type, value, unit, currency, period,
                from_currency=None, to_currency=None):
            expected[role] = (
                evidence, evidence_type, value, unit, currency,
                from_currency, to_currency, symbol, period,
            )

        instrument = inputs.instrument
        add(
            "instrument_terms",
            instrument.evidence if isinstance(instrument, InstrumentTerms) else None,
            "price_value_per_quantity",
            instrument.price_value_per_quantity if isinstance(instrument, InstrumentTerms) else None,
            "profit_currency_per_price_unit_per_quantity",
            instrument.profit_currency if isinstance(instrument, InstrumentTerms) else None,
            (opened_at, closed_at),
        )
        add(
            "instrument_quantity_unit",
            instrument.evidence if isinstance(instrument, InstrumentTerms) else None,
            "quantity_unit",
            inputs.quantity_unit,
            "enum",
            None,
            (opened_at, closed_at),
        )
        add(
            "instrument_profit_currency",
            instrument.evidence if isinstance(instrument, InstrumentTerms) else None,
            "profit_currency",
            instrument.profit_currency if isinstance(instrument, InstrumentTerms) else None,
            "ISO4217",
            None,
            (opened_at, closed_at),
        )
        add(
            "instrument_account_currency",
            instrument.evidence if isinstance(instrument, InstrumentTerms) else None,
            "account_currency",
            instrument.account_currency if isinstance(instrument, InstrumentTerms) else None,
            "ISO4217",
            None,
            (opened_at, closed_at),
        )
        add(
            "price_basis",
            inputs.price_basis_evidence,
            "chart_price_basis",
            inputs.price_basis.strip().upper() if isinstance(inputs.price_basis, str) else None,
            "enum",
            None,
            (opened_at, closed_at),
        )
        add(
            "price_entry",
            inputs.entry_price_evidence,
            "historical_price",
            trade.get("entry"),
            "price_unit",
            None,
            (opened_at, opened_at),
        )
        add(
            "price_exit",
            inputs.exit_price_evidence,
            "historical_price",
            trade.get("exit"),
            "price_unit",
            None,
            (closed_at, closed_at),
        )

        costs = inputs.costs
        cost_roles = (
            ("spread_entry", "spread", "price_unit", "spread_entry"),
            ("spread_exit", "spread", "price_unit", "spread_exit"),
            ("slippage_entry", "slippage", "price_unit", "slippage_entry"),
            ("slippage_exit", "slippage", "price_unit", "slippage_exit"),
            ("commission_entry", "commission", "money_posting", "commission_entry"),
            ("commission_exit", "commission", "money_posting", "commission_exit"),
        )
        for role, evidence_type, unit, attribute in cost_roles:
            observation = getattr(costs, attribute, None) if isinstance(costs, TradeCosts) else None
            observed_at = cls._utc(getattr(observation, "observed_at", None))
            if isinstance(observation, PriceObservation):
                add(role, observation.evidence, evidence_type, observation.value, unit, None,
                    (observed_at, observed_at))
            elif isinstance(observation, MoneyObservation):
                add(role, observation.evidence, evidence_type, observation.amount, unit,
                    observation.currency, (observed_at, observed_at))
            else:
                add(role, None, evidence_type, None, unit, None, (None, None))

        financing = costs.financing if isinstance(costs, TradeCosts) else ()
        if not isinstance(financing, (tuple, list)):
            financing = ()
        if not financing:
            add("financing_0", None, "financing", None, "money_posting", None, (None, None))
        for index, observation in enumerate(financing):
            role = f"financing_{index}"
            if isinstance(observation, MoneyObservation):
                observed_at = cls._utc(observation.observed_at)
                add(role, observation.evidence, "financing", observation.amount,
                    "money_posting", observation.currency, (observed_at, observed_at))
            else:
                add(role, None, "financing", None, "money_posting", None, (None, None))

        conversions = inputs.conversions if isinstance(inputs.conversions, Mapping) else {}
        conversion_items = {}
        for key, conversion in conversions.items():
            if not isinstance(key, tuple) or len(key) != 3:
                conversion_items[f"fx:invalid:{len(conversion_items)}"] = (
                    None, ("", "", None)
                )
                continue
            from_currency, to_currency, at = key
            at = cls._utc(at)
            source = cls._normalized_currency(from_currency)
            target = cls._normalized_currency(to_currency)
            role = f"fx:{source}->{target}@{at.isoformat() if at else 'invalid'}"
            conversion_items[role] = (conversion, (source, target, at))

        required_fx = set()

        def require_fx(source, target, at):
            source = cls._normalized_currency(source)
            target = cls._normalized_currency(target)
            at = cls._utc(at)
            if source and target and source != target and at is not None:
                required_fx.add(
                    f"fx:{source}->{target}@{at.isoformat()}"
                )

        if isinstance(instrument, InstrumentTerms):
            profit_currency = cls._normalized_currency(instrument.profit_currency)
            account_currency = cls._normalized_currency(instrument.account_currency)
            require_fx(profit_currency, account_currency, closed_at)
            if isinstance(costs, TradeCosts):
                for attribute in (
                    "spread_entry", "spread_exit", "slippage_entry", "slippage_exit"
                ):
                    observation = getattr(costs, attribute)
                    require_fx(
                        profit_currency,
                        account_currency,
                        getattr(observation, "observed_at", None),
                    )
                money_observations = [
                    costs.commission_entry,
                    costs.commission_exit,
                ]
                if isinstance(costs.financing, (tuple, list)):
                    money_observations.extend(costs.financing)
                for observation in money_observations:
                    require_fx(
                        getattr(observation, "currency", None),
                        account_currency,
                        getattr(observation, "observed_at", None),
                    )

        for role in sorted(set(conversion_items) | required_fx):
            item = conversion_items.get(role)
            if item is None:
                source, target = role[3:].split("@", 1)[0].split("->", 1)
                at = datetime.fromisoformat(role.rsplit("@", 1)[1])
                add(
                    role, None, "currency_conversion", None,
                    "target_currency_per_source_currency", target,
                    (at, at), source, target,
                )
                continue
            conversion, currencies = item
            source, target, at = currencies
            if isinstance(conversion, CurrencyConversion):
                add(role, conversion.evidence, "currency_conversion",
                    conversion.target_per_source, "target_currency_per_source_currency",
                    conversion.to_currency, (at, at), conversion.from_currency,
                    conversion.to_currency)
            else:
                add(role, None, "currency_conversion", None,
                    "target_currency_per_source_currency", target, (at, at),
                    source, target)
        return expected

    @staticmethod
    def _normalized_currency(value):
        return value.strip().upper() if isinstance(value, str) else ""

    @classmethod
    def _review_artifact_issues(cls, binding, target_period):
        issues = []
        record = binding.record
        report = binding.report
        journal = binding.journal
        if not isinstance(journal, EconomicEvidenceAuditJournal):
            return ["audit journal is missing or invalid"]
        if not isinstance(report, EconomicEvidenceVerificationReport):
            return ["offline verification report is missing or invalid"]
        if (
            not isinstance(binding.report_id, str)
            or not binding.report_id
            or not isinstance(binding.report_sha256, str)
            or len(binding.report_sha256) != 64
            or any(character not in "0123456789abcdefABCDEF"
                   for character in binding.report_sha256)
        ):
            return ["audit journal report identifier or hash is invalid"]
        if report.to_dict().get("model_eligible") is not False:
            issues.append("verification report claims model eligibility")
        matches = [
            item for item in report.results
            if item.evidence_id == record.evidence_id
            and item.record_sha256 == record.record_sha256
        ]
        if len(matches) != 1:
            issues.append("verification report does not bind exactly one matching record")
        elif (
            matches[0].workflow_state != "HISTORICAL_APPROVED"
            or matches[0].target_period_coverage != "COVERED"
            or matches[0].model_eligible is not False
        ):
            issues.append("verification report is not historically approved for the target")
        report_period = report.target_period
        if (
            not isinstance(report_period, (tuple, list))
            or len(report_period) != 2
            or not cls._period_covers(report_period, target_period)
        ):
            issues.append("verification report target period does not cover this input")

        try:
            integrity = journal.verify_integrity()
            stored = [
                item for item in journal.list_reports()
                if item["report_id"] == binding.report_id
            ]
            if not integrity.get("valid") or len(stored) != 1:
                issues.append("audit journal integrity or report reference failed")
            else:
                row = stored[0]
                payload = json.loads(row["payload_json"])
                if (
                    row["report_sha256"] != binding.report_sha256
                    or row["report_sha256"] != binding.report_sha256.lower()
                    or payload != report.to_dict()
                    or row["protocol_version"] != "ECONOMIC_EVIDENCE_VERIFICATION_V1"
                ):
                    issues.append("audit journal report hash or payload does not match")
            audit = journal.audit_evidence(record.evidence_id, record.record_sha256)
            events = audit["events"]
            if (
                audit["consistency_issues"]
                or not events
                or events[-1]["decision_type"] != "APPROVE"
                or events[-1]["report_id"] != binding.report_id
                or events[-1]["report_sha256"] != binding.report_sha256.lower()
            ):
                issues.append("audit journal has no current, consistent approval")
        except (
            EconomicEvidenceAuditJournalError,
            sqlite3.Error,
            KeyError,
            TypeError,
            ValueError,
        ):
            issues.append("audit journal could not verify the review chain")

        reviewed_at = cls._utc(report.reviewed_at_utc)
        if reviewed_at is None:
            issues.append("verification report review timestamp is invalid")
            return issues
        structural = EconomicEvidenceVerifier().validate(
            [record], reviewed_at_utc=reviewed_at, target_period=target_period
        ).results[0]
        if structural.workflow_state == "STRUCTURALLY_INVALID":
            issues.extend(structural.reasons)
        return issues

    @staticmethod
    def _evidence_matches_record(evidence, record):
        if not isinstance(evidence, Evidence):
            return False
        reference = (
            record.source_reference
            or record.original_content_sha256
            or record.record_sha256
        )
        return (
            evidence.source == record.source
            and evidence.reference == reference
            and BacktestEconomicAdapter._utc(evidence.valid_from)
            == BacktestEconomicAdapter._utc(record.valid_from_utc)
            and BacktestEconomicAdapter._utc(evidence.valid_until)
            == BacktestEconomicAdapter._utc(record.valid_until_utc)
        )

    @classmethod
    def _values_match(cls, evidence_type, actual, expected):
        if evidence_type in {
            "quantity_unit", "chart_price_basis", "profit_currency", "account_currency"
        }:
            return actual == expected
        return cls._numeric_values_match(actual, expected)

    @staticmethod
    def _numeric_values_match(actual, expected):
        try:
            return (
                not isinstance(expected, bool)
                and Decimal(str(actual)) == Decimal(str(expected))
            )
        except (InvalidOperation, TypeError, ValueError):
            return False

    @staticmethod
    def _record_covers(record, period):
        if not isinstance(period, (tuple, list)) or len(period) != 2:
            return False
        start, end = (BacktestEconomicAdapter._utc(value) for value in period)
        valid_from = BacktestEconomicAdapter._utc(record.valid_from_utc)
        valid_until = BacktestEconomicAdapter._utc(record.valid_until_utc)
        return (
            start is not None
            and end is not None
            and valid_from is not None
            and valid_until is not None
            and start <= end
            and valid_from <= start
            and valid_until >= end
        )

    @staticmethod
    def _period_covers(outer, inner):
        if not isinstance(outer, (tuple, list)) or len(outer) != 2:
            return False
        outer_start, outer_end = (
            BacktestEconomicAdapter._utc(value) for value in outer
        )
        inner_start, inner_end = (
            BacktestEconomicAdapter._utc(value) for value in inner
        ) if isinstance(inner, (tuple, list)) and len(inner) == 2 else (None, None)
        return (
            outer_start is not None
            and outer_end is not None
            and inner_start is not None
            and inner_end is not None
            and outer_start <= inner_start
            and outer_end >= inner_end
        )

    @staticmethod
    def _utc(value):
        if not isinstance(value, datetime) or value.tzinfo is None:
            return None
        try:
            if value.utcoffset() is None:
                return None
            return value.astimezone(timezone.utc)
        except (OverflowError, ValueError):
            return None
