from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3

import pytest

from Core.economic_model import (
    EconomicModelV1,
    Evidence,
    EconomicTrade,
    InstrumentTerms,
    MoneyObservation,
    PriceObservation,
    TradeCosts,
)
from Database.economic_evidence_store import (
    DuplicateEconomicEvidenceError,
    EconomicEvidenceError,
    EconomicEvidenceStore,
    STORE_SCHEMA_VERSION,
)


UTC = timezone.utc
OPEN = datetime(2026, 1, 2, 9, tzinfo=UTC)
CLOSE = datetime(2026, 1, 3, 9, tzinfo=UTC)
ACQUIRED = datetime(2026, 1, 4, 9, tzinfo=UTC)


def _append_terms(store, *, value="1", acquired=ACQUIRED, verification="HISTORICAL_VERIFIED"):
    return store.append(
        canonical_symbol="EURUSD",
        broker_symbol="EURUSD.ecn",
        evidence_scope="HISTORICAL",
        evidence_type="price_value_per_quantity",
        value=value,
        unit="profit_currency_per_price_unit_per_quantity",
        currency="USD",
        source="SYNTHETIC_TEST",
        source_reference="fixture-contract-v1",
        acquired_at_utc=acquired,
        valid_from_utc=OPEN,
        valid_until_utc=CLOSE,
        verification_status=verification,
        verified_at_utc=acquired if verification == "HISTORICAL_VERIFIED" else None,
        verified_by="test-review" if verification == "HISTORICAL_VERIFIED" else None,
    )


def test_append_and_read_survive_reopen_with_utc_and_schema_version(tmp_path):
    path = tmp_path / "economic-evidence.sqlite3"
    offset = timezone(timedelta(hours=2))
    acquired = datetime(2026, 1, 4, 11, tzinfo=offset)
    valid_from = datetime(2026, 1, 2, 11, tzinfo=offset)
    valid_until = datetime(2026, 1, 3, 11, tzinfo=offset)

    with EconomicEvidenceStore(path) as store:
        record = store.append(
            canonical_symbol="eurusd",
            broker_symbol="EURUSD.ecn",
            evidence_scope="HISTORICAL",
            evidence_type="price_value_per_quantity",
            value=Decimal("100000.0000"),
            unit="profit_currency_per_price_unit_per_quantity",
            currency="USD",
            source="SYNTHETIC_TEST",
            source_reference="contract-doc-revision-a",
            acquired_at_utc=acquired,
            valid_from_utc=valid_from,
            valid_until_utc=valid_until,
        )
        assert record.value == "100000.0000"
        assert record.schema_version == STORE_SCHEMA_VERSION
        assert record.canonical_symbol == "EURUSD"
        assert record.acquired_at_utc == datetime(2026, 1, 4, 9, tzinfo=UTC)
        assert record.valid_from_utc == datetime(2026, 1, 2, 9, tzinfo=UTC)
        assert record.verification_status == "UNVERIFIED"
        evidence_id = record.evidence_id

    with EconomicEvidenceStore(path) as reopened:
        recovered = reopened.get_record(evidence_id)
        assert recovered == record
        assert reopened.list_records(canonical_symbol="EURUSD") == [record]


def test_exact_duplicate_is_rejected_and_new_revision_is_appended(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        first = _append_terms(store)
        with pytest.raises(DuplicateEconomicEvidenceError):
            _append_terms(store)

        second = store.append(
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_scope="HISTORICAL",
            evidence_type="price_value_per_quantity",
            value="2",
            unit="profit_currency_per_price_unit_per_quantity",
            currency="USD",
            source="SYNTHETIC_TEST",
            source_reference="fixture-contract-v2",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=OPEN,
            valid_until_utc=CLOSE,
        )
        records = store.list_records(canonical_symbol="EURUSD")
        assert len(records) == 2
        assert [item.value for item in records] == ["1", "2"]
        assert first.record_sha256 != second.record_sha256


@pytest.mark.parametrize("operation", ["update", "delete"])
def test_sqlite_append_only_triggers_block_update_and_delete(tmp_path, operation):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _append_terms(store)
        sql = (
            "UPDATE economic_evidence SET value = '9' WHERE evidence_id = ?"
            if operation == "update"
            else "DELETE FROM economic_evidence WHERE evidence_id = ?"
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.connection.execute(sql, (record.evidence_id,))
        if operation == "update":
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                store.connection.execute(
                    "INSERT OR REPLACE INTO economic_evidence "
                    "SELECT * FROM economic_evidence WHERE evidence_id = ?",
                    (record.evidence_id,),
                )
        assert store.get_record(record.evidence_id) == record


def test_historical_lookup_obeys_validity_and_excludes_snapshots_and_unverified(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        historical = _append_terms(store)
        unverified = _append_terms(
            store,
            value="3",
            acquired=ACQUIRED + timedelta(seconds=1),
            verification="UNVERIFIED",
        )
        snapshot = store.append(
            canonical_symbol="EURUSD",
            broker_symbol="EURUSD.ecn",
            evidence_scope="CURRENT_SNAPSHOT",
            evidence_type="tick_size",
            value="0.00001",
            unit="price_unit",
            source="MT5_SYMBOL_INFO",
            source_reference="capture-2026-01-04",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=ACQUIRED,
            valid_until_utc=ACQUIRED,
            verification_status="SOURCE_VERIFIED",
        )

        assert store.find_historical_evidence(
            canonical_symbol="EURUSD", evidence_type="price_value_per_quantity", at_utc=OPEN
        ) == [historical]
        assert store.find_historical_evidence(
            canonical_symbol="EURUSD",
            evidence_type="price_value_per_quantity",
            at_utc=CLOSE + timedelta(seconds=1),
        ) == []
        assert store.find_historical_evidence(
            canonical_symbol="EURUSD", evidence_type="tick_size", at_utc=ACQUIRED
        ) == []
        assert unverified.to_model_evidence().verified is False
        assert snapshot.evidence_scope == "CURRENT_SNAPSHOT"
        assert snapshot.to_model_evidence().verified is False


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"unit": "mystery_unit"}, "unit is unknown"),
        ({"value": None}, "value must be"),
        ({"value": "NaN"}, "finite"),
        ({"valid_from_utc": datetime(2026, 1, 2)}, "timezone-aware"),
        ({"valid_from_utc": CLOSE, "valid_until_utc": OPEN}, "must not follow"),
        ({"currency": "US"}, "three-letter"),
        ({"source_reference": None}, "source_reference or"),
        ({"timeframe": "2h"}, "timeframe is not supported"),
    ],
)
def test_malformed_or_incomplete_records_are_rejected(tmp_path, changes, message):
    values = {
        "canonical_symbol": "EURUSD",
        "broker_symbol": "EURUSD",
        "evidence_scope": "HISTORICAL",
        "evidence_type": "price_value_per_quantity",
        "value": "1",
        "unit": "profit_currency_per_price_unit_per_quantity",
        "currency": "USD",
        "source": "SYNTHETIC_TEST",
        "source_reference": "fixture-reference",
        "acquired_at_utc": ACQUIRED,
        "valid_from_utc": OPEN,
        "valid_until_utc": CLOSE,
    }
    values.update(changes)
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        with pytest.raises(EconomicEvidenceError, match=message):
            store.append(**values)
        assert store.list_records() == []


def test_verification_metadata_and_scope_combinations_are_enforced(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        with pytest.raises(EconomicEvidenceError, match="requires verified_at"):
            store.append(
                canonical_symbol="EURUSD",
                broker_symbol="EURUSD",
                evidence_scope="HISTORICAL",
                evidence_type="tick_size",
                value="0.00001",
                unit="price_unit",
                source="SYNTHETIC_TEST",
                source_reference="fixture-tick",
                acquired_at_utc=ACQUIRED,
                valid_from_utc=OPEN,
                valid_until_utc=CLOSE,
                verification_status="HISTORICAL_VERIFIED",
                verified_by="reviewer",
            )
        with pytest.raises(EconomicEvidenceError, match="cannot be historical verified"):
            store.append(
                canonical_symbol="EURUSD",
                broker_symbol="EURUSD",
                evidence_scope="CURRENT_SNAPSHOT",
                evidence_type="tick_size",
                value="0.00001",
                unit="price_unit",
                source="MT5_SYMBOL_INFO",
                source_reference="fixture-snapshot",
                acquired_at_utc=ACQUIRED,
                valid_from_utc=ACQUIRED,
                valid_until_utc=ACQUIRED,
                verification_status="HISTORICAL_VERIFIED",
                verified_at_utc=ACQUIRED,
                verified_by="reviewer",
            )


def test_currency_units_and_fx_direction_are_explicit(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        conversion = store.append(
            canonical_symbol="JPYUSD",
            broker_symbol="JPYUSD",
            evidence_scope="HISTORICAL",
            evidence_type="currency_conversion",
            value="0.0067",
            unit="target_currency_per_source_currency",
            currency="USD",
            from_currency="JPY",
            to_currency="USD",
            source="SYNTHETIC_TEST",
            source_reference="fixture-fx-direct",
            acquired_at_utc=ACQUIRED,
            valid_from_utc=OPEN,
            valid_until_utc=CLOSE,
        )
        assert conversion.from_currency == "JPY"
        assert conversion.to_currency == "USD"
        with pytest.raises(EconomicEvidenceError, match="currency must match"):
            store.append(
                canonical_symbol="JPYUSD",
                broker_symbol="JPYUSD",
                evidence_scope="HISTORICAL",
                evidence_type="currency_conversion",
                value="0.0067",
                unit="target_currency_per_source_currency",
                currency="JPY",
                from_currency="JPY",
                to_currency="USD",
                source="SYNTHETIC_TEST",
                source_reference="fixture-fx-wrong-currency",
                acquired_at_utc=ACQUIRED,
                valid_from_utc=OPEN,
                valid_until_utc=CLOSE,
            )


def test_store_schema_and_safe_labels_do_not_accept_credentials(tmp_path):
    path = tmp_path / "evidence.db"
    with EconomicEvidenceStore(path) as store:
        columns = {
            row[1] for row in store.connection.execute("PRAGMA table_info(economic_evidence)")
        }
        assert not columns.intersection(
            {"login", "password", "token", "account_number", "credentials"}
        )
        with pytest.raises(EconomicEvidenceError, match="sensitive data"):
            _append_terms_with_reference(store, "login-123456")
        assert store.list_records() == []


def test_store_refuses_to_initialize_inside_an_existing_operational_database(tmp_path):
    path = tmp_path / "phoenix-live.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY, pnl REAL)")
    with pytest.raises(EconomicEvidenceError, match="not isolated"):
        EconomicEvidenceStore(path)
    with sqlite3.connect(path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    assert tables == {"trades"}


def _append_terms_with_reference(store, reference):
    return store.append(
        canonical_symbol="EURUSD",
        broker_symbol="EURUSD",
        evidence_scope="HISTORICAL",
        evidence_type="tick_size",
        value="0.00001",
        unit="price_unit",
        source="SYNTHETIC_TEST",
        source_reference=reference,
        acquired_at_utc=ACQUIRED,
        valid_from_utc=OPEN,
        valid_until_utc=CLOSE,
    )


def test_store_status_does_not_promote_model_evidence(tmp_path):
    with EconomicEvidenceStore(tmp_path / "evidence.db") as store:
        record = _append_terms(store)
        model_evidence = record.to_model_evidence()
        instrument = InstrumentTerms(
            symbol="EURUSD",
            quantity_unit="synthetic_unit",
            price_value_per_quantity=record.value,
            profit_currency="USD",
            account_currency="USD",
            evidence=model_evidence,
        )
        def cost_evidence(reference):
            return Evidence(
                source="SYNTHETIC_TEST",
                reference=reference,
                verified=True,
                valid_from=OPEN,
                valid_until=CLOSE,
            )

        zero_open = MoneyObservation("0", "USD", OPEN, cost_evidence("commission-open"))
        zero_close = MoneyObservation("0", "USD", CLOSE, cost_evidence("commission-close"))
        financing_zero = MoneyObservation(
            "0", "USD", CLOSE, cost_evidence("financing-close")
        )
        price_open = PriceObservation("0", OPEN, cost_evidence("spread-open"))
        price_close = PriceObservation("0", CLOSE, cost_evidence("spread-close"))
        slippage_open = PriceObservation("0", OPEN, cost_evidence("slippage-open"))
        slippage_close = PriceObservation("0", CLOSE, cost_evidence("slippage-close"))
        costs = TradeCosts(
            spread_entry=price_open,
            spread_exit=price_close,
            slippage_entry=slippage_open,
            slippage_exit=slippage_close,
            commission_entry=zero_open,
            commission_exit=zero_close,
            financing=(financing_zero,),
        )
        trade = EconomicTrade(
            symbol="EURUSD",
            side="BUY",
            entry_price="1.1",
            exit_price="1.2",
            quantity="1",
            quantity_unit="synthetic_unit",
            opened_at=OPEN,
            closed_at=CLOSE,
            price_basis="MID",
        )
        result = EconomicModelV1().evaluate(trade, instrument, costs)
        assert model_evidence.verified is False
        assert result.validation_status == "NOT_VALIDATED"
        assert result.net_pnl_account_currency is None
