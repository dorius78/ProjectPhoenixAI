import sqlite3
from decimal import Decimal

import pytest

from Database.mt5_close_journal import (
    JournalConflictError,
    JournalError,
    JournalStateError,
    MT5CloseJournal,
    UnsafeJournalDatabaseError,
)


SCOPE_A = "91f183ca-71e8-4fb2-9eec-8774ca10e1bd"
SCOPE_B = "e4085923-ec23-46be-84f4-324a47fe79b8"
SERVER = "Synthetic-Demo-Server"
NOW = "2026-11-20T10:20:30Z"
HASH = "a" * 64


def open_journal(tmp_path, name="journal.sqlite"):
    return MT5CloseJournal(tmp_path / name)


def build_v9_fixture(database, monkeypatch, *, workflow_state="ACCOUNTED", accounting_state="ACCOUNTED"):
    original_migration = MT5CloseJournal._migrate_v9_to_v10

    def stop_after_v9_creation(_self):
        raise RuntimeError("fixture captured at V9")

    monkeypatch.setattr(MT5CloseJournal, "_migrate_v9_to_v10", stop_after_v9_creation)
    try:
        with pytest.raises(RuntimeError, match="fixture captured"):
            MT5CloseJournal(database)
    finally:
        monkeypatch.setattr(MT5CloseJournal, "_migrate_v9_to_v10", original_migration)
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute(
        """INSERT INTO mt5_close_workflows(
           close_id,schema_version,account_scope_id,server_id,position_identifier,symbol,broker_symbol,
           magic,position_ticket,opening_order_ticket,opening_deal_ticket,initial_volume,closed_volume,
           remaining_volume,workflow_state,accounting_state,created_at_utc,updated_at_utc
           ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("legacy-close", 9, SCOPE_A, SERVER, "70001", "EURUSD", "EURUSD", 12345,
         "80001", "60001", "60002", "0.1", "0.1", "0", workflow_state,
         accounting_state, NOW, NOW),
    )
    connection.execute(
        """INSERT INTO mt5_close_events(
           event_id,close_id,account_scope_id,server_id,event_seq,idempotency_key,event_type,
           from_state,to_state,occurred_at_utc,recorded_at_utc,reason_code,payload_json,
           event_hash,evidence_status,schema_version
           ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("legacy-event", "legacy-close", SCOPE_A, SERVER, 1, "legacy-key", "ACCOUNTED",
         "ACCOUNTING_READY", "ACCOUNTED", NOW, NOW, "LEGACY", "{}", HASH,
         "SYNTHETIC_UNVERIFIED", 9),
    )
    connection.commit()
    connection.close()


def create_workflow(journal, *, scope=SCOPE_A, server=SERVER, position_id=70001, symbol="EURUSD"):
    return journal.create_workflow(
        account_scope_id=scope,
        server_id=server,
        position_identifier=position_id,
        symbol=symbol,
        broker_symbol=symbol,
        initial_volume="0.1",
        created_at_utc=NOW,
        position_ticket=80001,
        opening_order_ticket=60001,
        opening_deal_ticket=60002,
        magic=12345,
    )


def append_intent(journal, close_id, *, scope=SCOPE_A, server=SERVER):
    return journal.append_event(
        close_id=close_id,
        account_scope_id=scope,
        server_id=server,
        event_type="INTENT_DURABLE",
        idempotency_key="request-1-intent",
        occurred_at_utc=NOW,
        reason_code="STOP_LOSS",
    )


def test_initializes_v10_schema_and_reopens(tmp_path):
    database = tmp_path / "journal.sqlite"
    with MT5CloseJournal(database) as journal:
        assert journal.connection.execute("PRAGMA user_version").fetchone()[0] == 10
        workflow_columns = {row[1] for row in journal.connection.execute("PRAGMA table_info(mt5_close_workflows)")}
        assert {"accounting_status", "economic_validation", "revision"} <= workflow_columns
        tables = {row[0] for row in journal.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )}
        assert {
            "mt5_close_workflows", "mt5_close_events", "mt5_close_deals", "accounting_events"
        } <= tables
    with MT5CloseJournal(database) as reopened:
        assert reopened.connection.execute("PRAGMA user_version").fetchone()[0] == 10
        assert reopened.connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_v8_fixture_is_additive_and_preserves_legacy_rows(tmp_path):
    database = tmp_path / "v8.sqlite"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, trade_id TEXT)")
    connection.execute("INSERT INTO trades VALUES (1, 'EURUSD', NULL)")
    connection.execute("INSERT INTO trades VALUES (2, 'GBPUSD', 'legacy-ticket-42')")
    connection.execute("CREATE UNIQUE INDEX idx_trades_trade_id ON trades(trade_id) WHERE trade_id IS NOT NULL")
    connection.execute("PRAGMA user_version=8")
    before_columns = [row[1] for row in connection.execute("PRAGMA table_info(trades)")]
    before_rows = tuple(tuple(row) for row in connection.execute("SELECT * FROM trades ORDER BY id"))
    connection.commit()
    connection.close()

    with MT5CloseJournal(database) as journal:
        assert [row[1] for row in journal.connection.execute("PRAGMA table_info(trades)")] == before_columns
        after_rows = tuple(tuple(row) for row in journal.connection.execute("SELECT * FROM trades ORDER BY id"))
        assert after_rows == before_rows
        assert journal.connection.execute("PRAGMA user_version").fetchone()[0] == 10


def test_v9_migration_preserves_legacy_rows_events_and_hashes(tmp_path, monkeypatch):
    database = tmp_path / "v9.sqlite"
    build_v9_fixture(database, monkeypatch)
    with MT5CloseJournal(database) as journal:
        workflow = journal.get_workflow("legacy-close")
        event = journal.get_events("legacy-close")[0]
        assert journal.connection.execute("PRAGMA user_version").fetchone()[0] == 10
        assert workflow["legacy_workflow_state"] == "ACCOUNTED"
        assert workflow["legacy_accounting_state"] == "ACCOUNTED"
        assert workflow["workflow_state"] == "MANUAL_REVIEW_REQUIRED"
        assert workflow["accounting_status"] == "NOT_READY"
        assert workflow["economic_validation"] == "NOT_VALIDATED"
        assert event["event_hash"] == HASH
        assert event["state_axis"] == "WORKFLOW"
        assert event["transition_version"] == 9
        assert event["previous_event_hash"] is None
        assert event["expected_revision"] == 0
        assert event["resulting_revision"] == 0
    with MT5CloseJournal(database) as reopened:
        assert reopened.connection.execute("PRAGMA user_version").fetchone()[0] == 10
        assert reopened.get_events("legacy-close")[0]["event_hash"] == HASH


def test_v9_migration_failure_rolls_back_all_schema_changes(tmp_path, monkeypatch):
    database = tmp_path / "v9-rollback.sqlite"
    build_v9_fixture(database, monkeypatch, workflow_state="OPEN", accounting_state="PENDING")
    connection = sqlite3.connect(database)
    workflow_columns_before = {row[1] for row in connection.execute("PRAGMA table_info(mt5_close_workflows)")}
    event_columns_before = {row[1] for row in connection.execute("PRAGMA table_info(mt5_close_events)")}
    connection.execute(
        """CREATE TRIGGER fail_v10_projection BEFORE UPDATE ON mt5_close_workflows
           BEGIN SELECT RAISE(ABORT, 'forced migration rollback'); END"""
    )
    connection.commit()
    connection.close()
    with pytest.raises(sqlite3.IntegrityError, match="forced migration rollback"):
        MT5CloseJournal(database)
    with sqlite3.connect(database) as verify:
        assert verify.execute("PRAGMA user_version").fetchone()[0] == 9
        assert {row[1] for row in verify.execute("PRAGMA table_info(mt5_close_workflows)")} == workflow_columns_before
        assert {row[1] for row in verify.execute("PRAGMA table_info(mt5_close_events)")} == event_columns_before
        assert verify.execute("SELECT workflow_state FROM mt5_close_workflows").fetchone()[0] == "OPEN"
        assert verify.execute("SELECT event_hash FROM mt5_close_events").fetchone()[0] == HASH


def test_workflow_identity_is_scoped_and_duplicate_is_idempotent(tmp_path):
    with open_journal(tmp_path) as journal:
        first = create_workflow(journal)
        assert create_workflow(journal) == first
        append_intent(journal, first)
        assert create_workflow(journal) == first
        other_scope = create_workflow(journal, scope=SCOPE_B)
        other_position = create_workflow(journal, position_id=70002)
        assert len({first, other_scope, other_position}) == 3
        assert journal.get_workflow(first)["account_scope_id"] == SCOPE_A


def test_workflow_reused_position_with_divergent_symbol_is_rejected(tmp_path):
    with open_journal(tmp_path) as journal:
        create_workflow(journal)
        with pytest.raises(JournalConflictError):
            create_workflow(journal, symbol="GBPUSD")


def test_scope_mismatch_event_is_rejected(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalStateError, match="scope or broker server"):
            append_intent(journal, close_id, scope=SCOPE_B)
        assert journal.get_workflow(close_id)["workflow_state"] == "OPEN"


def test_scope_server_and_position_mismatch_deal_rejected(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalStateError, match="scope, server, position identifier"):
            journal.add_deal_evidence(
                close_id=close_id, account_scope_id=SCOPE_B, server_id=SERVER,
                deal_ticket=99001, position_identifier=70001, symbol="EURUSD",
                entry_type="OUT", volume="0.1", price="1.0825",
                deal_time_utc=NOW, acquired_at_utc=NOW, source_hash=HASH,
            )


def test_event_duplicate_is_idempotent_and_divergent_duplicate_rejected(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        event = dict(
            close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
            event_type="INTENT_DURABLE", idempotency_key="intent-a",
            occurred_at_utc=NOW, reason_code="STOP_LOSS",
            event_id="event-intent-a",
        )
        assert journal.append_event(**event) is True
        assert journal.append_event(**event) is False
        with pytest.raises(JournalConflictError):
            journal.append_event(**{**event, "reason_code": "MANUAL"})
        assert journal.get_workflow(close_id)["workflow_state"] == "INTENT_DURABLE"
        assert len(journal.get_events(close_id)) == 2


def test_illegal_state_transition_is_rejected(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalStateError, match="unavailable"):
            journal.append_event(
                close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                event_type="ACCOUNTED", idempotency_key="too-soon",
                occurred_at_utc=NOW, reason_code="TEST",
            )


def test_synthetic_deal_duplicate_and_conflict_detection(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        deal = dict(
            close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
            deal_ticket=99001, position_identifier=70001, symbol="EURUSD",
            entry_type="OUT", volume="0.1", price=Decimal("1.0825"),
            profit="12.5", commission="-1", swap="0", fee=None,
            amount_currency="USD", deal_time_utc=NOW, acquired_at_utc=NOW,
            source_hash=HASH, payload={"evidence_type": "SYNTHETIC_FIXTURE"},
        )
        assert journal.add_deal_evidence(**deal) is True
        assert journal.add_deal_evidence(**deal) is False
        with pytest.raises(JournalConflictError):
            journal.add_deal_evidence(**{**deal, "profit": "13"})
        row = journal.get_deals(close_id)[0]
        assert row["evidence_status"] == "SYNTHETIC_UNVERIFIED"
        assert row["profit"] == "12.5"


def test_deal_ticket_cannot_be_reused_across_position_workflows(tmp_path):
    with open_journal(tmp_path) as journal:
        first = create_workflow(journal)
        second = create_workflow(journal, position_id=70002)
        evidence = dict(
            account_scope_id=SCOPE_A, server_id=SERVER, deal_ticket=99001,
            position_identifier=70001, symbol="EURUSD", entry_type="OUT",
                volume="0.1", price="1.08", deal_time_utc=NOW,
            acquired_at_utc=NOW, source_hash=HASH,
        )
        journal.add_deal_evidence(close_id=first, **evidence)
        with pytest.raises(JournalStateError, match="position identifier"):
            journal.add_deal_evidence(close_id=second, **evidence)


def test_synthetic_accounting_event_is_idempotent_and_never_verified(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        event = dict(
            accounting_event_id="acct-event-1", close_id=close_id,
            account_scope_id=SCOPE_A, server_id=SERVER, event_type="TRADE_OUTCOME",
            source_key="synthetic-trade-1", occurred_at_utc=NOW, source_hash=HASH,
            gross_pnl="10", commission="1", swap="0", fee="0", net_pnl="9",
            amount_currency="USD", guard_timezone="UTC", guard_day="2026-11-20",
        )
        assert journal.add_accounting_event(**event) is True
        assert journal.add_accounting_event(**event) is False
        with pytest.raises(JournalConflictError):
            journal.add_accounting_event(**{**event, "net_pnl": "8"})
        stored = journal.get_accounting_events(close_id)[0]
        assert stored["evidence_status"] == "SYNTHETIC_UNVERIFIED"
        assert journal.get_workflow(close_id)["accounting_state"] == "PENDING"


def test_append_only_triggers_block_update_delete_and_replace(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        append_intent(journal, close_id)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute("UPDATE mt5_close_events SET reason_code='changed' WHERE close_id=?", (close_id,))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute("DELETE FROM mt5_close_events WHERE close_id=?", (close_id,))
        event = journal.get_events(close_id)[-1]
        with pytest.raises(sqlite3.IntegrityError, match="replace forbidden"):
            journal.connection.execute(
                """INSERT OR REPLACE INTO mt5_close_events(
                   event_id,close_id,account_scope_id,server_id,event_seq,idempotency_key,event_type,
                   from_state,to_state,occurred_at_utc,recorded_at_utc,reason_code,payload_json,
                   event_hash,evidence_status,schema_version,state_axis,transition_version,
                   previous_event_hash,expected_revision,resulting_revision
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (event["event_id"], close_id, SCOPE_A, SERVER, event["event_seq"],
                 event["idempotency_key"], event["event_type"], event["from_state"],
                 event["to_state"], event["occurred_at_utc"], event["recorded_at_utc"],
                 event["reason_code"], event["payload_json"], event["event_hash"],
                 event["evidence_status"], 9, event["state_axis"], event["transition_version"],
                 event["previous_event_hash"], event["expected_revision"], event["resulting_revision"]),
            )


def test_deal_and_accounting_tables_are_append_only(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        journal.add_deal_evidence(
            close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
            deal_ticket=99101, position_identifier=70001, symbol="EURUSD",
            entry_type="OUT", volume="0.1", price="1.08", deal_time_utc=NOW,
            acquired_at_utc=NOW, source_hash=HASH,
        )
        journal.add_accounting_event(
            accounting_event_id="acct-append-only", close_id=close_id,
            account_scope_id=SCOPE_A, server_id=SERVER, event_type="TRADE_OUTCOME",
            source_key="synthetic-outcome", occurred_at_utc=NOW, source_hash=HASH,
            gross_pnl="1",
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute("UPDATE mt5_close_deals SET profit='99' WHERE deal_ticket='99101'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute("DELETE FROM mt5_close_deals WHERE deal_ticket='99101'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute("UPDATE accounting_events SET net_pnl='99' WHERE source_key='synthetic-outcome'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            journal.connection.execute("DELETE FROM accounting_events WHERE source_key='synthetic-outcome'")


def test_partial_or_unknown_schema_is_rejected_without_expansion(tmp_path):
    database = tmp_path / "unknown.sqlite"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE unrelated (value TEXT)")
    connection.commit()
    connection.close()
    with pytest.raises(UnsafeJournalDatabaseError):
        MT5CloseJournal(database)
    with sqlite3.connect(database) as verify:
        tables = {row[0] for row in verify.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )}
    assert tables == {"unrelated"}


def test_workflow_creation_rolls_back_if_initial_event_insert_fails(tmp_path):
    with open_journal(tmp_path) as journal:
        journal.connection.execute(
            """CREATE TRIGGER reject_initial_event BEFORE INSERT ON mt5_close_events
               WHEN NEW.event_type='WORKFLOW_CREATED'
               BEGIN SELECT RAISE(ABORT, 'injected initial event failure'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="injected initial event failure"):
            create_workflow(journal)
        assert journal.connection.execute("SELECT COUNT(*) FROM mt5_close_workflows").fetchone()[0] == 0
        assert journal.connection.execute("SELECT COUNT(*) FROM mt5_close_events").fetchone()[0] == 0


def test_foreign_keys_and_unique_constraints_are_active(tmp_path):
    with open_journal(tmp_path) as journal:
        assert journal.connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            journal.connection.execute(
                """INSERT INTO mt5_close_events(
                   event_id,close_id,account_scope_id,server_id,event_seq,idempotency_key,event_type,
                   from_state,to_state,occurred_at_utc,recorded_at_utc,reason_code,payload_json,
                   event_hash,evidence_status,schema_version,state_axis,transition_version,
                   previous_event_hash,expected_revision,resulting_revision
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("bad", "missing", SCOPE_A, SERVER, 1, "bad-key", "INTENT_DURABLE",
                 "OPEN", "INTENT_DURABLE", NOW, NOW, "TEST", "{}", HASH,
                 "SYNTHETIC_UNVERIFIED", 9, "WORKFLOW", 10, None, 0, 1),
            )


@pytest.mark.parametrize("value", ["01", "+1", "1.0", "1e2", "NaN", "Infinity", "-0", 1.25, float("nan")])
def test_noncanonical_or_nonfinite_decimals_are_rejected(tmp_path, value):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalError):
            journal.add_deal_evidence(
                close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                deal_ticket=99001, position_identifier=70001, symbol="EURUSD",
                entry_type="OUT", volume=value, price="1.08", deal_time_utc=NOW,
                acquired_at_utc=NOW, source_hash=HASH,
            )


@pytest.mark.parametrize("timestamp", ["2026-11-20T10:20:30", "2026-11-20T10:20:30+01:00", "not-a-time"])
def test_non_utc_or_invalid_timestamps_are_rejected(tmp_path, timestamp):
    with open_journal(tmp_path) as journal:
        with pytest.raises(JournalError):
            journal.create_workflow(
                account_scope_id=SCOPE_A, server_id=SERVER,
                position_identifier=70003, symbol="EURUSD", broker_symbol="EURUSD",
                initial_volume="0.1", created_at_utc=timestamp,
            )


def test_transaction_rolls_back_event_when_projection_update_fails(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        before = journal.get_events(close_id)
        journal.connection.execute(
            """CREATE TRIGGER force_workflow_update_failure BEFORE UPDATE ON mt5_close_workflows
               BEGIN SELECT RAISE(ABORT, 'injected failure'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
            append_intent(journal, close_id)
        assert journal.get_workflow(close_id)["workflow_state"] == "OPEN"
        assert journal.get_events(close_id) == before


def test_connection_ownership_and_reopen_persistence(tmp_path):
    database = tmp_path / "journal.sqlite"
    supplied = sqlite3.connect(":memory:")
    journal = MT5CloseJournal(connection=supplied)
    close_id = create_workflow(journal)
    journal.close()
    assert supplied.execute("SELECT workflow_state FROM mt5_close_workflows").fetchone()[0] == "OPEN"
    supplied.close()

    with MT5CloseJournal(database) as first:
        persisted = create_workflow(first, position_id=71234)
    with MT5CloseJournal(database) as second:
        assert second.get_workflow(persisted)["workflow_state"] == "OPEN"
        assert second.get_workflow(persisted)["accounting_status"] == "NOT_READY"
        assert second.get_workflow(persisted)["economic_validation"] == "NOT_VALIDATED"


def test_v10_transition_is_atomic_revisioned_and_hash_chained(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        initial = journal.get_events(close_id)[0]
        assert initial["resulting_revision"] == 1
        assert initial["state_axis"] == "WORKFLOW"
        assert journal.append_event(
            close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
            event_type="INTENT_DURABLE", idempotency_key="v10-intent",
            occurred_at_utc=NOW, reason_code="USER_REQUEST",
        ) is True
        workflow = journal.get_workflow(close_id)
        events = journal.get_events(close_id)
        assert workflow["workflow_state"] == "INTENT_DURABLE"
        assert workflow["revision"] == 2
        assert events[-1]["expected_revision"] == 1
        assert events[-1]["resulting_revision"] == 2
        assert events[-1]["previous_event_hash"] == events[-2]["event_hash"]


def test_v10_duplicate_retry_and_stale_revision_behavior(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        assert append_intent(journal, close_id) is True
        assert append_intent(journal, close_id) is False
        with pytest.raises(JournalConflictError, match="stale"):
            journal.append_transition(
                close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                state_axis="WORKFLOW", target_state="INTENT_DURABLE", expected_revision=0,
                idempotency_key="different-key", occurred_at_utc=NOW, reason_code="RETRY",
            )
        assert journal.get_workflow(close_id)["revision"] == 2


@pytest.mark.parametrize("target", ["BROKER_CLOSED_VERIFIED", "PARTIALLY_CLOSED", "ACCOUNTED", "ACCOUNTING_READY"])
def test_synthetic_or_legacy_evidence_cannot_verify_broker_close(tmp_path, target):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalStateError):
            journal.append_transition(
                close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                state_axis="WORKFLOW", target_state=target, expected_revision=1,
                idempotency_key="unsafe-transition", occurred_at_utc=NOW, reason_code="TEST",
            )
        assert journal.get_workflow(close_id)["workflow_state"] == "OPEN"
        assert len(journal.get_events(close_id)) == 1


@pytest.mark.parametrize("axis,target", [("ACCOUNTING", "READY"), ("ACCOUNTING", "COMMITTED"),
                                           ("ECONOMIC", "VALIDATED")])
def test_accounting_and_economic_promotions_are_unavailable(tmp_path, axis, target):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalStateError, match="unavailable"):
            journal.append_transition(
                close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                state_axis=axis, target_state=target, expected_revision=1,
                idempotency_key="unsafe-promotion", occurred_at_utc=NOW, reason_code="TEST",
            )
        workflow = journal.get_workflow(close_id)
        assert workflow["accounting_status"] == "NOT_READY"
        assert workflow["economic_validation"] == "NOT_VALIDATED"


def test_v9_legacy_append_api_cannot_bypass_v10_safety(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        for unsafe in ("BROKER_CLOSED_VERIFIED", "ACCOUNTING_READY", "PARTIALLY_CLOSED"):
            with pytest.raises(JournalStateError):
                journal.append_event(
                    close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                    event_type=unsafe, idempotency_key=f"legacy-{unsafe}",
                    occurred_at_utc=NOW, reason_code="TEST",
                )


def test_v10_projection_update_failure_rolls_back_event_and_revision(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        before_events = journal.get_events(close_id)
        journal.connection.execute(
            """CREATE TRIGGER force_v10_update_failure BEFORE UPDATE ON mt5_close_workflows
               BEGIN SELECT RAISE(ABORT, 'v10 update failure'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="v10 update failure"):
            append_intent(journal, close_id)
        assert journal.get_events(close_id) == before_events
        workflow = journal.get_workflow(close_id)
        assert workflow["workflow_state"] == "OPEN"
        assert workflow["revision"] == 1


def test_live_database_targets_are_rejected_before_opening(tmp_path):
    with pytest.raises(UnsafeJournalDatabaseError):
        MT5CloseJournal(tmp_path / "phoenix_live.db")
    project_live_path = __import__("pathlib").Path(__file__).resolve().parents[1] / "phoenix_live.db"
    with pytest.raises(UnsafeJournalDatabaseError):
        MT5CloseJournal(project_live_path)


def test_payload_is_allowlisted_and_does_not_accept_arbitrary_fields(tmp_path):
    with open_journal(tmp_path) as journal:
        close_id = create_workflow(journal)
        with pytest.raises(JournalError, match="unsupported fields"):
            journal.append_event(
                close_id=close_id, account_scope_id=SCOPE_A, server_id=SERVER,
                event_type="INTENT_DURABLE", idempotency_key="intent-secret-test",
                occurred_at_utc=NOW, reason_code="TEST", payload={"account_number": "123"},
            )
