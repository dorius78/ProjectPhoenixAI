from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from decimal import Decimal

import pandas as pd

from Core.backtest_economic_adapter import (
    BacktestEconomicAdapter,
    BacktestEconomicInputs,
    EconomicEvidenceReviewBinding,
)
from Core.backtest_engine import BacktestEngine
from Core.core_system import CoreSystem
from Core.portfolio_manager import PortfolioManager
from Core.position_controller import PositionController
from Config.settings import START_BALANCE
from Database.database_manager import DatabaseManager
from Execution.execution_engine import ExecutionEngine
from Core.economic_model import (
    Evidence,
    InstrumentTerms,
    MoneyObservation,
    PriceObservation,
    TradeCosts,
)
from Core.economic_evidence_verifier import (
    EconomicEvidenceVerifier,
    VerificationChecklist,
)
from Database.economic_evidence_audit_journal import EconomicEvidenceAuditJournal
from Database.economic_evidence_store import EconomicEvidenceStore


def _evidence(at, reference):
    return Evidence(
        source="synthetic integration fixture",
        reference=reference,
        verified=True,
        valid_from=at,
        valid_until=at,
    )


def _synthetic_data():
    data = pd.DataFrame(
        {
            "Open": [100.0] * 102,
            "High": [101.0] * 102,
            "Low": [99.0] * 102,
            "Close": [100.0] * 102,
            "Volume": [1000] * 102,
        },
        index=pd.date_range(
            "2026-01-01", periods=102, freq="h", tz="UTC"
        ),
    )
    data.iloc[101, data.columns.get_loc("High")] = 111.0
    data.iloc[101, data.columns.get_loc("Low")] = 104.0
    data.iloc[101, data.columns.get_loc("Close")] = 105.0
    return data


class _OneTradeAnalysis:
    def __init__(self):
        self.calls = 0

    def analyze(self, window, price, symbol, account_balance):
        self.calls += 1
        if self.calls == 1:
            return {
                "signal": {"valid": True, "signal": "BUY"},
                "trade": {
                    "symbol": symbol,
                    "signal": "BUY",
                    "side": "BUY",
                    "entry": 100.0,
                    "stop_loss": 90.0,
                    "take_profit": 110.0,
                    "risk_reward": 1.0,
                    "size": 1.0,
                    "atr": 1.0,
                },
                "regime": {"regime": "SYNTHETIC"},
                "analysis": {},
                "indicators": {},
                "risk": {},
                "decision": {},
                "supervision": {},
            }
        return {
            "signal": {"valid": False, "signal": "HOLD"},
            "trade": None,
            "regime": {"regime": "SYNTHETIC"},
        }


def _make_core(adapter, data):
    core = CoreSystem.__new__(CoreSystem)
    database = DatabaseManager(":memory:")
    core.candles = SimpleNamespace(
        get_backtest_data=lambda symbol, period, interval: data
    )
    core.analysis = _OneTradeAnalysis()
    core.position_controller = PositionController()
    core.portfolio = PortfolioManager()
    core.backtest = BacktestEngine()
    core.backtest_economic_adapter = adapter
    core.execution = ExecutionEngine()
    core.backtest_database = database
    core.print_backtest = lambda: core.backtest.run()
    return core, database


def test_core_backtest_uses_complete_synthetic_economic_evidence():
    def inputs_for(trade):
        opened_at = trade["open_time"].to_pydatetime()
        closed_at = trade["close_time"].to_pydatetime()
        terms = InstrumentTerms(
            symbol=trade["symbol"],
            quantity_unit="synthetic_contract",
            price_value_per_quantity="2",
            profit_currency="USD",
            account_currency="USD",
            evidence=Evidence(
                source="synthetic integration fixture",
                reference="synthetic-terms",
                verified=True,
                valid_from=opened_at,
                valid_until=closed_at,
            ),
        )
        costs = TradeCosts(
            spread_entry=PriceObservation(
                "0.2", opened_at, _evidence(opened_at, "spread-open")
            ),
            spread_exit=PriceObservation(
                "0.2", closed_at, _evidence(closed_at, "spread-close")
            ),
            slippage_entry=PriceObservation(
                "0.05", opened_at, _evidence(opened_at, "slippage-open")
            ),
            slippage_exit=PriceObservation(
                "0.05", closed_at, _evidence(closed_at, "slippage-close")
            ),
            commission_entry=MoneyObservation(
                "1", "USD", opened_at, _evidence(opened_at, "commission-open")
            ),
            commission_exit=MoneyObservation(
                "1", "USD", closed_at, _evidence(closed_at, "commission-close")
            ),
            financing=(
                MoneyObservation(
                    "0", "USD", closed_at, _evidence(closed_at, "financing-zero")
                ),
            ),
        )
        return BacktestEconomicInputs(
            quantity_unit="synthetic_contract",
            price_basis="MID",
            instrument=terms,
            costs=costs,
            conversions={},
        )

    adapter = BacktestEconomicAdapter(inputs_provider=inputs_for)
    core, database = _make_core(adapter, _synthetic_data())
    try:
        stats = core.run_backtest(
            symbol="SYNTH",
            period="fixture",
            interval="1h",
        )

        assert database.count() == 1
        assert core.backtest.closed_trades == 1
        legacy_trade = core.backtest.history[0]
        assert legacy_trade["pnl"] == 10.0
        assert "net_pnl" not in legacy_trade
        assert stats["net_profit"] is None  # legacy/OOS gate stays closed
        assert stats["net_pnl"] == Decimal("17.4")
        assert stats["economic_validation"]["status"] == "VALIDATED"
        assert stats["economic_validation"]["account_currency"] == "USD"
        assert stats["economic_validation"]["gross_pnl_account_currency"] == Decimal("20")
        assert stats["economic_validation"]["spread_cost_account_currency"] == Decimal("0.4")
        assert stats["economic_validation"]["commission_cost_account_currency"] == Decimal("2")
        assert stats["economic_validation"]["slippage_cost_account_currency"] == Decimal("0.2")
        assert stats["economic_validation"]["financing_cost_account_currency"] == Decimal("0")
        assert stats["economic_validation"]["net_pnl_account_currency"] == Decimal("17.4")
        source_review = stats["economic_validation"]["cost_ledger"][0]["provenance"][
            "source_evidence_review"
        ]
        assert source_review["operational_gate"] == "BLOCKED"
        assert source_review["model_eligible"] is False

        # Backtest portfolio accounting remains on the historical legacy PnL;
        # the verified model result is not injected into PortfolioManager.
        assert core.portfolio.get_balance() == START_BALANCE + legacy_trade["pnl"]
    finally:
        database.connection.close()


def test_adapter_provider_failure_keeps_net_pnl_unavailable():
    def fail_provider(_trade):
        raise RuntimeError("synthetic evidence provider failure")

    adapter = BacktestEconomicAdapter(inputs_provider=fail_provider)
    engine = BacktestEngine()
    engine.add_trade(
        {
            "symbol": "SYNTH",
            "side": "BUY",
            "entry": 100,
            "exit": 110,
            "size": 1,
            "pnl": 10,
            "open_time": datetime(2026, 1, 1, tzinfo=timezone.utc),
            "close_time": datetime(2026, 1, 2, tzinfo=timezone.utc),
        }
    )
    result = adapter.evaluate_trade(engine.history[0])
    engine.record_economic_evaluation(0, result)

    report = engine.run()
    assert result.validation_status == "NOT_VALIDATED"
    assert result.net_pnl_account_currency is None
    assert report["net_pnl"] is None
    assert report["economic_validation"]["status"] == "NOT_VALIDATED"
    assert report["economic_validation"]["cost_ledger"][0]["net_pnl"] is None
    assert report["economic_validation"]["costs_applied"] is False


def _reviewed_binding(
    store,
    journal,
    *,
    role,
    evidence_type,
    value,
    unit,
    currency,
    opened_at,
    closed_at,
    symbol="SYNTH",
    broker_symbol="SYNTH",
    source_reference=None,
):
    at = (
        opened_at
        if role in {
            "price_entry", "spread_entry", "slippage_entry", "commission_entry"
        }
        else closed_at
    )
    period_roles = {
        "instrument_terms",
        "instrument_quantity_unit",
        "instrument_profit_currency",
        "instrument_account_currency",
        "price_basis",
    }
    valid_from, valid_until = (
        (opened_at, closed_at) if role in period_roles else (at, at)
    )
    reviewed_at = closed_at + timedelta(days=2)
    record = store.append(
        canonical_symbol=symbol,
        broker_symbol=broker_symbol,
        evidence_scope="HISTORICAL",
        evidence_type=evidence_type,
        value=value,
        unit=unit,
        currency=currency,
        source="SYNTHETIC_TEST",
        source_reference=source_reference or f"synthetic-binding-{role}",
        acquired_at_utc=closed_at + timedelta(days=1),
        valid_from_utc=valid_from,
        valid_until_utc=valid_until,
        verification_status="HISTORICAL_VERIFIED",
        verified_at_utc=reviewed_at,
        verified_by="reviewer-synthetic",
        original_content_sha256="a" * 64,
    )
    target_period = (opened_at, closed_at) if role in period_roles else (at, at)
    checklist = VerificationChecklist(
        source_authenticity_confirmed=True,
        source_reference_confirmed=True,
        content_hash_matches=True,
        symbol_mapping_confirmed=True,
        unit_confirmed=True,
        currency_confirmed=True,
        validity_period_confirmed=True,
        economic_method_confirmed=True,
        reviewed_by="reviewer-synthetic",
        reviewed_at_utc=reviewed_at,
        historical_approval=True,
        approved_by="reviewer-synthetic",
        approved_at_utc=reviewed_at,
        approval_reference=f"synthetic-approval-{role}",
    )
    report = EconomicEvidenceVerifier().validate(
        [record],
        reviewed_at_utc=reviewed_at,
        target_period=target_period,
        checklists={record.record_sha256: checklist},
    )
    assert report.results[0].workflow_state == "HISTORICAL_APPROVED"
    report_id = f"report-{role}"
    report_ref = journal.record_report(
        report_id, report, recorded_at_utc=reviewed_at
    )
    journal.append_event(
        evidence_id=record.evidence_id,
        evidence_sha256=record.record_sha256,
        report_id=report_id,
        report_sha256=report_ref["report_sha256"],
        formal_verification_result="HISTORICAL_APPROVED",
        decision_type="APPROVE",
        reviewer_id="reviewer-synthetic",
        document_reference=f"synthetic-document-{role}",
        decision_at_utc=reviewed_at + timedelta(minutes=1),
        reason="synthetic test review only",
    )
    return record, EconomicEvidenceReviewBinding(
        record=record,
        report=report,
        report_id=report_id,
        report_sha256=report_ref["report_sha256"],
        journal=journal,
    )


def test_complete_offline_bindings_are_reviewed_but_never_authorize_model(tmp_path):
    opened_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    closed_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    trade = {
        "symbol": "SYNTH",
        "side": "BUY",
        "entry": 100,
        "exit": 105,
        "size": 1,
        "open_time": opened_at,
        "close_time": closed_at,
    }
    reviews = {}
    with (
        EconomicEvidenceStore(tmp_path / "evidence.sqlite") as store,
        EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal,
    ):
        def bind(role, evidence_type, value, unit, currency, source_reference=None):
            record, review = _reviewed_binding(
                store,
                journal,
                role=role,
                evidence_type=evidence_type,
                value=value,
                unit=unit,
                currency=currency,
                opened_at=opened_at,
                closed_at=closed_at,
                source_reference=source_reference,
            )
            reviews[role] = review
            return record.to_model_evidence()

        instrument = InstrumentTerms(
            symbol="SYNTH",
            quantity_unit="synthetic_contract",
            price_value_per_quantity="2",
            profit_currency="USD",
            account_currency="USD",
            evidence=bind(
                "instrument_terms",
                "price_value_per_quantity",
                "2",
                "profit_currency_per_price_unit_per_quantity",
                "USD",
            ),
        )
        instrument_reference = "synthetic-binding-instrument_terms"
        for role, evidence_type, value, unit in (
            ("instrument_quantity_unit", "quantity_unit", "synthetic_contract", "enum"),
            ("instrument_profit_currency", "profit_currency", "USD", "ISO4217"),
            ("instrument_account_currency", "account_currency", "USD", "ISO4217"),
        ):
            bind(
                role,
                evidence_type,
                value,
                unit,
                None,
                source_reference=instrument_reference,
            )
        price_basis = bind(
            "price_basis",
            "chart_price_basis",
            "MID",
            "enum",
            None,
            source_reference="synthetic-binding-price_basis",
        )
        entry_price = bind(
            "price_entry", "historical_price", "100", "price_unit", None
        )
        exit_price = bind(
            "price_exit", "historical_price", "105", "price_unit", None
        )
        costs = TradeCosts(
            spread_entry=PriceObservation(
                "0.2",
                opened_at,
                bind("spread_entry", "spread", "0.2", "price_unit", None),
            ),
            spread_exit=PriceObservation(
                "0.2",
                closed_at,
                bind("spread_exit", "spread", "0.2", "price_unit", None),
            ),
            slippage_entry=PriceObservation(
                "0.05",
                opened_at,
                bind("slippage_entry", "slippage", "0.05", "price_unit", None),
            ),
            slippage_exit=PriceObservation(
                "0.05",
                closed_at,
                bind("slippage_exit", "slippage", "0.05", "price_unit", None),
            ),
            commission_entry=MoneyObservation(
                "1",
                "USD",
                opened_at,
                bind("commission_entry", "commission", "1", "money_posting", "USD"),
            ),
            commission_exit=MoneyObservation(
                "1",
                "USD",
                closed_at,
                bind("commission_exit", "commission", "1", "money_posting", "USD"),
            ),
            financing=(
                MoneyObservation(
                    "0",
                    "USD",
                    closed_at,
                    bind("financing_0", "financing", "0", "money_posting", "USD"),
                ),
            ),
        )
        inputs = BacktestEconomicInputs(
            quantity_unit="synthetic_contract",
            price_basis="MID",
            instrument=instrument,
            costs=costs,
            conversions={},
            broker_symbol="SYNTH",
            price_basis_evidence=price_basis,
            entry_price_evidence=entry_price,
            exit_price_evidence=exit_price,
            evidence_reviews=reviews,
        )
        result = BacktestEconomicAdapter(
            inputs_provider=lambda _trade: inputs
        ).evaluate_trade(trade)

    source_review = result.provenance["source_evidence_review"]
    assert source_review["status"] == "REVIEWED_OFFLINE_NOT_AUTHORIZED"
    assert source_review["operational_gate"] == "BLOCKED"
    assert source_review["model_eligible"] is False
    assert result.validation_status == "NOT_VALIDATED"
    assert result.net_pnl_account_currency is None
    assert "offline review artifacts do not authenticate the source authority" in source_review["issues"]


def test_binding_rejects_price_mismatch_even_with_approved_report(tmp_path):
    opened_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    closed_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    trade = {
        "symbol": "SYNTH",
        "side": "BUY",
        "entry": 100,
        "exit": 105,
        "size": 1,
        "open_time": opened_at,
        "close_time": closed_at,
    }
    reviews = {}
    with (
        EconomicEvidenceStore(tmp_path / "evidence.sqlite") as store,
        EconomicEvidenceAuditJournal(tmp_path / "audit.sqlite") as journal,
    ):
        def bind(role, evidence_type, value, unit, currency, source_reference=None):
            record, review = _reviewed_binding(
                store,
                journal,
                role=role,
                evidence_type=evidence_type,
                value=value,
                unit=unit,
                currency=currency,
                opened_at=opened_at,
                closed_at=closed_at,
                source_reference=source_reference,
            )
            reviews[role] = review
            return record.to_model_evidence()

        terms = InstrumentTerms(
            "SYNTH",
            "synthetic_contract",
            "2",
            "USD",
            "USD",
            bind(
                "instrument_terms",
                "price_value_per_quantity",
                "2",
                "profit_currency_per_price_unit_per_quantity",
                "USD",
            ),
        )
        instrument_reference = "synthetic-binding-instrument_terms"
        for role, evidence_type, value, unit in (
            ("instrument_quantity_unit", "quantity_unit", "synthetic_contract", "enum"),
            ("instrument_profit_currency", "profit_currency", "USD", "ISO4217"),
            ("instrument_account_currency", "account_currency", "USD", "ISO4217"),
        ):
            bind(
                role,
                evidence_type,
                value,
                unit,
                None,
                source_reference=instrument_reference,
            )
        price_basis = bind(
            "price_basis",
            "chart_price_basis",
            "MID",
            "enum",
            None,
            source_reference="synthetic-binding-price_basis",
        )
        entry_price = bind(
            "price_entry", "historical_price", "101", "price_unit", None
        )
        exit_price = bind(
            "price_exit", "historical_price", "105", "price_unit", None
        )
        inputs = BacktestEconomicInputs(
            "synthetic_contract",
            "MID",
            terms,
            None,
            {},
            broker_symbol="SYNTH",
            price_basis_evidence=price_basis,
            entry_price_evidence=entry_price,
            exit_price_evidence=exit_price,
            evidence_reviews=reviews,
        )
        result = BacktestEconomicAdapter(
            inputs_provider=lambda _trade: inputs
        ).evaluate_trade(trade)

    source_review = result.provenance["source_evidence_review"]
    assert source_review["status"] == "BLOCKED_BINDING_INCOMPLETE_OR_INVALID"
    assert source_review["operational_gate"] == "BLOCKED"
    assert any(
        "price_entry: record value does not match model input" in item
        for item in source_review["issues"]
    )
