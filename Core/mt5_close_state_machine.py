"""Offline durable state machine for the isolated MT5 close journal.

This module records workflow intent and uncertainty only. It has no broker,
LiveTradingEngine, CoreSystem, portfolio, or trading-guard integration.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from typing import Any

from Database.mt5_close_journal import (
    JournalConflictError,
    JournalError,
    JournalStateError,
    MT5CloseJournal,
)


WORKFLOW_STATES = frozenset({
    "OPEN",
    "INTENT_DURABLE",
    "DISPATCHING",
    "SUBMISSION_UNKNOWN",
    "BROKER_ACKNOWLEDGED",
    "RECONCILIATION_REQUIRED",
    "PARTIALLY_CLOSED",
    "BROKER_CLOSED_VERIFIED",
    "MANUAL_REVIEW_REQUIRED",
})
ACCOUNTING_STATES = frozenset({"NOT_READY", "READY", "COMMITTED"})
ECONOMIC_STATES = frozenset({"NOT_VALIDATED", "VALIDATED"})

# Exact conservative subset supported by the V10 journal. It intentionally
# has no path into PARTIALLY_CLOSED or BROKER_CLOSED_VERIFIED.
WORKFLOW_TRANSITIONS = {
    "OPEN": frozenset({"INTENT_DURABLE", "MANUAL_REVIEW_REQUIRED"}),
    "INTENT_DURABLE": frozenset({"DISPATCHING", "MANUAL_REVIEW_REQUIRED"}),
    "DISPATCHING": frozenset({
        "SUBMISSION_UNKNOWN", "BROKER_ACKNOWLEDGED", "MANUAL_REVIEW_REQUIRED",
    }),
    "SUBMISSION_UNKNOWN": frozenset({"RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"}),
    "BROKER_ACKNOWLEDGED": frozenset({"RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"}),
    "RECONCILIATION_REQUIRED": frozenset({"MANUAL_REVIEW_REQUIRED"}),
    "PARTIALLY_CLOSED": frozenset({"MANUAL_REVIEW_REQUIRED"}),
    "BROKER_CLOSED_VERIFIED": frozenset({"MANUAL_REVIEW_REQUIRED"}),
    "MANUAL_REVIEW_REQUIRED": frozenset(),
}


@dataclass(frozen=True)
class CloseWorkflowSnapshot:
    close_id: str
    workflow_state: str
    accounting_status: str
    economic_validation: str
    revision: int


class MT5CloseStateMachine:
    """Durable, offline coordinator over the SQLite V10 journal API."""

    def __init__(self, journal: MT5CloseJournal):
        if not isinstance(journal, MT5CloseJournal):
            raise JournalError("state machine requires an isolated MT5CloseJournal instance")
        self._journal = journal

    def create_workflow(self, **identity: Any) -> str:
        """Create or idempotently retrieve an OPEN workflow via the repository."""
        return self._journal.create_workflow(**identity)

    def read(self, close_id: str) -> CloseWorkflowSnapshot:
        workflow = self._journal.get_workflow(close_id)
        if workflow is None:
            raise JournalStateError("workflow does not exist")
        return CloseWorkflowSnapshot(
            close_id=workflow["close_id"],
            workflow_state=workflow["workflow_state"],
            accounting_status=workflow["accounting_status"],
            economic_validation=workflow["economic_validation"],
            revision=workflow["revision"],
        )

    def transition_workflow(
        self,
        *,
        close_id: str,
        account_scope_id: str,
        server_id: str,
        target_state: str,
        expected_revision: int,
        idempotency_key: str,
        occurred_at_utc: str,
        reason_code: str,
        payload: dict | None = None,
        event_id: str | None = None,
    ) -> bool:
        """Persist one allowed transition; return False for an exact replay.

        The journal repeats state, scope, revision, and idempotency checks under
        its SQLite transaction. This layer rejects protected targets first.
        """
        all_targets = set().union(*WORKFLOW_TRANSITIONS.values())
        if target_state not in all_targets:
            raise JournalStateError(
                "target state requires an unavailable broker verifier or finalizer"
            )
        workflow = self._journal.get_workflow(close_id)
        if workflow is None:
            raise JournalStateError("workflow does not exist")
        if workflow["account_scope_id"] != account_scope_id or workflow["server_id"] != server_id:
            self._lock_for_conflict(close_id, idempotency_key, "IDENTITY_SCOPE_CONFLICT")
            raise JournalStateError("account scope or broker server does not match workflow")

        # Let the repository recognize exact idempotent replays before it
        # rejects their now-stale revision. New events are checked against the
        # current state here and again atomically by append_transition().
        prior_events = self._journal.get_events(close_id)
        prior = next((event for event in prior_events
                      if event["state_axis"] == "WORKFLOW"
                      and event["idempotency_key"] == idempotency_key), None)
        if prior is None and target_state not in WORKFLOW_TRANSITIONS.get(workflow["workflow_state"], ()):
            raise JournalStateError(
                f"invalid or unsafe transition {workflow['workflow_state']} -> {target_state}"
            )
        try:
            return self._journal.append_transition(
                close_id=close_id,
                account_scope_id=account_scope_id,
                server_id=server_id,
                state_axis="WORKFLOW",
                target_state=target_state,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                occurred_at_utc=occurred_at_utc,
                reason_code=reason_code,
                payload=payload,
                event_id=event_id,
            )
        except JournalConflictError:
            self._lock_for_conflict(close_id, idempotency_key, "STATE_REVISION_CONFLICT")
            raise

    def request_close(self, **transition: Any) -> bool:
        return self._transition_to("INTENT_DURABLE", transition)

    def mark_dispatching(self, **transition: Any) -> bool:
        return self._transition_to("DISPATCHING", transition)

    def mark_submission_unknown(self, **transition: Any) -> bool:
        return self._transition_to("SUBMISSION_UNKNOWN", transition)

    def record_broker_acknowledgement(self, **transition: Any) -> bool:
        """Record request acknowledgement only; it is not a close confirmation."""
        return self._transition_to("BROKER_ACKNOWLEDGED", transition)

    def require_reconciliation(self, **transition: Any) -> bool:
        return self._transition_to("RECONCILIATION_REQUIRED", transition)

    def require_manual_review(self, **transition: Any) -> bool:
        return self._transition_to("MANUAL_REVIEW_REQUIRED", transition)

    def transition_accounting(self, target_state: str, **_transition: Any) -> None:
        if target_state not in ACCOUNTING_STATES:
            raise JournalStateError("unknown accounting state")
        raise JournalStateError(
            "accounting transitions are unavailable until atomic accounting finalization exists"
        )

    def transition_economic(self, target_state: str, **_transition: Any) -> None:
        if target_state not in ECONOMIC_STATES:
            raise JournalStateError("unknown economic validation state")
        raise JournalStateError(
            "economic validation transitions are unavailable until verified economic evidence exists"
        )

    def _transition_to(self, target_state: str, transition: dict[str, Any]) -> bool:
        if "target_state" in transition:
            raise JournalError("target_state is fixed by the state-machine operation")
        return self.transition_workflow(target_state=target_state, **transition)

    def _lock_for_conflict(self, close_id: str, idempotency_key: Any, reason: str) -> None:
        """Persist manual review against the stored identity after a conflict."""
        workflow = self._journal.get_workflow(close_id)
        if workflow is None or workflow["workflow_state"] == "MANUAL_REVIEW_REQUIRED":
            return
        material = f"{close_id}|{reason}|{idempotency_key!r}".encode("utf-8")
        conflict_key = "conflict:" + hashlib.sha256(material).hexdigest()[:48]
        occurred = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        self._journal.append_transition(
            close_id=close_id,
            account_scope_id=workflow["account_scope_id"],
            server_id=workflow["server_id"],
            state_axis="WORKFLOW",
            target_state="MANUAL_REVIEW_REQUIRED",
            expected_revision=workflow["revision"],
            idempotency_key=conflict_key,
            occurred_at_utc=occurred,
            reason_code=reason,
            payload={"reconciliation_status": "MANUAL_REVIEW_REQUIRED"},
        )
