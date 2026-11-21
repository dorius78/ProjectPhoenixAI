import ast
import sqlite3

import pytest

from Core.mt5_close_state_machine import (
    ACCOUNTING_STATES,
    ECONOMIC_STATES,
    MT5CloseStateMachine,
    WORKFLOW_TRANSITIONS,
)
from Database.mt5_close_journal import (
    JournalConflictError,
    JournalError,
    JournalStateError,
    MT5CloseJournal,
)


SCOPE = "91f183ca-71e8-4fb2-9eec-8774ca10e1bd"
SERVER = "Synthetic-Demo-Server"
NOW = "2026-11-21T10:20:30Z"
HASH = "a" * 64


def make_workflow(journal, position_id=99001):
    return journal.create_workflow(
        account_scope_id=SCOPE,
        server_id=SERVER,
        position_identifier=position_id,
        symbol="EURUSD",
        broker_symbol="EURUSD",
        initial_volume="0.1",
        created_at_utc=NOW,
        position_ticket=position_id + 1000,
    )


def transition(machine, close_id, target, *, revision=None, key=None, reason="TEST", payload=None):
    snapshot = machine.read(close_id)
    return machine.transition_workflow(
        close_id=close_id,
        account_scope_id=SCOPE,
        server_id=SERVER,
        target_state=target,
        expected_revision=snapshot.revision if revision is None else revision,
        idempotency_key=key or f"event-{target.lower()}",
        occurred_at_utc=NOW,
        reason_code=reason,
        payload=payload,
    )


def test_machine_exposes_three_separate_state_axes(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        state = machine.read(close_id)
        assert state.workflow_state == "OPEN"
        assert state.accounting_status == "NOT_READY"
        assert state.economic_validation == "NOT_VALIDATED"
        assert state.revision == 1
        assert ACCOUNTING_STATES == {"NOT_READY", "READY", "COMMITTED"}
        assert ECONOMIC_STATES == {"NOT_VALIDATED", "VALIDATED"}


def test_permitted_workflow_transitions_are_persisted(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transitions = [
            "INTENT_DURABLE", "DISPATCHING", "SUBMISSION_UNKNOWN",
            "RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED",
        ]
        for target in transitions:
            assert transition(machine, close_id, target) is True
        state = machine.read(close_id)
        assert state.workflow_state == "MANUAL_REVIEW_REQUIRED"
        assert state.revision == 6
        assert len(journal.get_events(close_id)) == 6


def test_broker_ack_is_not_a_close_confirmation_or_accounting_event(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "INTENT_DURABLE")
        transition(machine, close_id, "DISPATCHING")
        assert transition(
            machine, close_id, "BROKER_ACKNOWLEDGED", key="positive-retcode",
            payload={"broker_retcode": 10009},
        )
        state = machine.read(close_id)
        assert state.workflow_state == "BROKER_ACKNOWLEDGED"
        assert state.accounting_status == "NOT_READY"
        assert state.economic_validation == "NOT_VALIDATED"


def test_ticket_absent_without_deal_only_records_reconciliation_required(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "INTENT_DURABLE")
        transition(machine, close_id, "DISPATCHING")
        transition(machine, close_id, "SUBMISSION_UNKNOWN")
        transition(
            machine, close_id, "RECONCILIATION_REQUIRED", key="missing-ticket",
            reason="TICKET_ABSENT_NO_DEAL",
            payload={"evidence_type": "POSITION_ABSENT", "reconciliation_status": "NO_DEAL_EVIDENCE"},
        )
        state = machine.read(close_id)
        assert state.workflow_state == "RECONCILIATION_REQUIRED"
        assert state.accounting_status == "NOT_READY"
        assert all(event["to_state"] != "BROKER_CLOSED_VERIFIED" for event in journal.get_events(close_id))


@pytest.mark.parametrize(
    "start_path,target",
    [
        ([], "DISPATCHING"),
        (["INTENT_DURABLE", "DISPATCHING"], "DISPATCHING"),
        (["INTENT_DURABLE", "DISPATCHING", "SUBMISSION_UNKNOWN"], "DISPATCHING"),
        (["INTENT_DURABLE", "DISPATCHING"], "INTENT_DURABLE"),
    ],
)
def test_invalid_or_retry_transitions_are_rejected(tmp_path, start_path, target):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        for state in start_path:
            transition(machine, close_id, state, key=f"step-{state}")
        before = machine.read(close_id)
        with pytest.raises(JournalStateError):
            transition(machine, close_id, target, key="retry-or-invalid")
        assert machine.read(close_id) == before


@pytest.mark.parametrize("protected", ["PARTIALLY_CLOSED", "BROKER_CLOSED_VERIFIED"])
def test_partial_and_verified_close_are_unreachable_without_verifier(tmp_path, protected):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        with pytest.raises(JournalStateError, match="verifier"):
            transition(machine, close_id, protected, payload={"broker_retcode": 10009})
        assert machine.read(close_id).workflow_state == "OPEN"
        assert len(journal.get_events(close_id)) == 1


def test_synthetic_deal_does_not_authorize_verified_or_partial_close(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        journal.add_deal_evidence(
            close_id=close_id, account_scope_id=SCOPE, server_id=SERVER,
            deal_ticket=44101, position_identifier=99001, symbol="EURUSD",
            entry_type="OUT", volume="0.05", price="1.08", deal_time_utc=NOW,
            acquired_at_utc=NOW, source_hash=HASH,
            payload={"evidence_type": "SYNTHETIC_FIXTURE"},
        )
        for target in ("PARTIALLY_CLOSED", "BROKER_CLOSED_VERIFIED"):
            with pytest.raises(JournalStateError):
                transition(machine, close_id, target, key=f"synthetic-{target}")
        assert machine.read(close_id).workflow_state == "OPEN"


def test_divergent_account_scope_is_rejected_without_projection_change(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        with pytest.raises(JournalStateError, match="scope or broker server"):
            machine.transition_workflow(
                close_id=close_id, account_scope_id="e4085923-ec23-46be-84f4-324a47fe79b8",
                server_id=SERVER, target_state="INTENT_DURABLE", expected_revision=1,
                idempotency_key="scope-conflict", occurred_at_utc=NOW, reason_code="TEST",
            )
        assert machine.read(close_id).workflow_state == "MANUAL_REVIEW_REQUIRED"
        assert len(journal.get_events(close_id)) == 2


def test_manual_review_is_persisted_and_terminal(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "MANUAL_REVIEW_REQUIRED", reason="IDENTITY_CONFLICT")
        with pytest.raises(JournalStateError):
            transition(machine, close_id, "RECONCILIATION_REQUIRED", key="after-review")
        assert machine.read(close_id).workflow_state == "MANUAL_REVIEW_REQUIRED"


def test_stale_revision_is_rejected(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "INTENT_DURABLE")
        with pytest.raises(JournalConflictError, match="stale"):
            transition(machine, close_id, "DISPATCHING", revision=1)
        assert machine.read(close_id).workflow_state == "MANUAL_REVIEW_REQUIRED"


def test_identical_event_replay_does_not_duplicate_event(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        kwargs = dict(
            close_id=close_id, account_scope_id=SCOPE, server_id=SERVER,
            target_state="INTENT_DURABLE", expected_revision=1,
            idempotency_key="same-intent", occurred_at_utc=NOW, reason_code="TEST",
            event_id="event-same-intent",
        )
        assert machine.transition_workflow(**kwargs) is True
        assert machine.transition_workflow(**kwargs) is False
        assert len(journal.get_events(close_id)) == 2


def test_divergent_duplicate_event_is_rejected(tmp_path):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "INTENT_DURABLE", key="duplicate-key")
        with pytest.raises(JournalConflictError, match="divergent"):
            machine.transition_workflow(
                close_id=close_id, account_scope_id=SCOPE, server_id=SERVER,
                target_state="INTENT_DURABLE", expected_revision=1,
                idempotency_key="duplicate-key", occurred_at_utc=NOW,
                reason_code="DIFFERENT_REASON",
            )
        assert machine.read(close_id).workflow_state == "MANUAL_REVIEW_REQUIRED"
        assert len(journal.get_events(close_id)) == 3


@pytest.mark.parametrize("target", ["COMMITTED", "VALIDATED"])
def test_accounting_commit_and_economic_validation_are_blocked(tmp_path, target):
    with MT5CloseJournal(tmp_path / "machine.sqlite") as journal:
        machine = MT5CloseStateMachine(journal)
        with pytest.raises(JournalStateError):
            if target == "COMMITTED":
                machine.transition_accounting(target)
            else:
                machine.transition_economic(target)


def test_projection_update_error_rolls_back_event_and_revision(tmp_path):
    database = tmp_path / "machine.sqlite"
    with MT5CloseJournal(database) as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        before_events = journal.get_events(close_id)
        journal.connection.execute(
            """CREATE TRIGGER machine_fail_update BEFORE UPDATE ON mt5_close_workflows
               BEGIN SELECT RAISE(ABORT, 'machine injected failure'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="machine injected failure"):
            transition(machine, close_id, "INTENT_DURABLE")
        assert machine.read(close_id).workflow_state == "OPEN"
        assert machine.read(close_id).revision == 1
        assert journal.get_events(close_id) == before_events
    with MT5CloseJournal(database) as reopened:
        assert reopened.get_workflow(close_id)["workflow_state"] == "OPEN"
        assert len(reopened.get_events(close_id)) == 1


def test_crash_after_commit_reopens_to_one_replayable_transition(tmp_path):
    database = tmp_path / "machine.sqlite"
    with MT5CloseJournal(database) as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "INTENT_DURABLE", key="durable-before-crash")
        # Simulate process termination immediately after durable API return.
    with MT5CloseJournal(database) as reopened:
        machine = MT5CloseStateMachine(reopened)
        assert machine.read(close_id).workflow_state == "INTENT_DURABLE"
        assert transition(machine, close_id, "INTENT_DURABLE", key="durable-before-crash") is False
        assert len(reopened.get_events(close_id)) == 2


def test_uncertain_state_persists_and_cannot_retry_after_reopen(tmp_path):
    database = tmp_path / "machine.sqlite"
    with MT5CloseJournal(database) as journal:
        machine = MT5CloseStateMachine(journal)
        close_id = make_workflow(journal)
        transition(machine, close_id, "INTENT_DURABLE")
        transition(machine, close_id, "DISPATCHING")
        transition(machine, close_id, "SUBMISSION_UNKNOWN")
    with MT5CloseJournal(database) as reopened:
        machine = MT5CloseStateMachine(reopened)
        state = machine.read(close_id)
        assert state.workflow_state == "SUBMISSION_UNKNOWN"
        with pytest.raises(JournalStateError):
            transition(machine, close_id, "DISPATCHING", key="auto-retry")
        assert machine.read(close_id) == state


def test_module_has_no_mt5_or_live_execution_imports():
    source = ast.parse(open("Core/mt5_close_state_machine.py", encoding="utf-8").read())
    imported = set()
    for node in ast.walk(source):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(
        name.startswith(("MetaTrader5", "Execution.mt5_broker", "Core.live_trading_engine", "Core.core_system"))
        for name in imported
    )


def test_transition_matrix_does_not_offer_protected_close_targets():
    all_targets = set().union(*WORKFLOW_TRANSITIONS.values())
    assert "BROKER_CLOSED_VERIFIED" not in all_targets
    assert "PARTIALLY_CLOSED" not in all_targets
