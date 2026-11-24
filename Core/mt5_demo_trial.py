"""Offline state transitions for a bounded MT5 DEMO trial."""

from dataclasses import dataclass, replace
from enum import Enum, auto
from contextlib import closing
from pathlib import Path
import sqlite3


class DemoTrialState(Enum):
    READY = auto()
    OPENING_PENDING = auto()
    POSITION_OPEN = auto()
    BLOCKED = auto()
    FINISHED = auto()


@dataclass(frozen=True, slots=True)
class DemoTrial:
    state: DemoTrialState = DemoTrialState.READY
    attempts: int = 0

    def reserve_opening(self, *, demo_confirmed: bool, signal_valid: bool) -> "DemoTrial":
        if self.state is not DemoTrialState.READY:
            return self
        if demo_confirmed is not True:
            return replace(self, state=DemoTrialState.BLOCKED)
        if self.attempts >= 3:
            return replace(self, state=DemoTrialState.FINISHED)
        if signal_valid is not True:
            return self
        return DemoTrial(DemoTrialState.OPENING_PENDING, self.attempts + 1)

    def record_opening(self, *, confirmed: bool) -> "DemoTrial":
        if self.state is not DemoTrialState.OPENING_PENDING:
            return self
        state = DemoTrialState.POSITION_OPEN if confirmed is True else DemoTrialState.BLOCKED
        return replace(self, state=state)

    def record_closure(self, *, confirmed: bool) -> "DemoTrial":
        if self.state is not DemoTrialState.POSITION_OPEN:
            return self
        if confirmed is not True:
            return replace(self, state=DemoTrialState.BLOCKED)
        state = DemoTrialState.FINISHED if self.attempts >= 3 else DemoTrialState.READY
        return replace(self, state=state)


class DemoTrialStore:
    """SQLite state for a single trial, provisioned explicitly once."""

    def __init__(self, path: Path):
        self.path = Path(path).resolve()

    @classmethod
    def provision(cls, path: Path) -> "DemoTrialStore":
        store = cls(path)
        store.path.touch(exist_ok=False)
        with closing(store._connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE demo_trial (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    state TEXT NOT NULL,
                    attempts INTEGER NOT NULL CHECK (attempts BETWEEN 0 AND 3)
                )
            """)
            connection.execute("INSERT INTO demo_trial VALUES (1, 'READY', 0)")
        return store

    def _connect(self):
        return sqlite3.connect(f"{self.path.as_uri()}?mode=rw", uri=True)

    def load(self) -> DemoTrial:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT state, attempts FROM demo_trial WHERE id = 1").fetchone()
        if (row is None or row[0] not in DemoTrialState.__members__
                or type(row[1]) is not int or not 0 <= row[1] <= 3):
            raise ValueError("Invalid DEMO trial state")
        return DemoTrial(state=DemoTrialState[row[0]], attempts=row[1])

    def reserve_opening(self, *, demo_confirmed: bool, signal_valid: bool) -> DemoTrial | None:
        current = self.load()
        updated = current.reserve_opening(demo_confirmed=demo_confirmed, signal_valid=signal_valid)
        saved = self._save_transition(current, updated)
        return saved if updated.state is DemoTrialState.OPENING_PENDING else None

    def record_opening(self, reservation: DemoTrial, *, confirmed: bool) -> DemoTrial | None:
        return self._save_transition(reservation, reservation.record_opening(confirmed=confirmed))

    def record_closure(self, opened: DemoTrial, *, confirmed: bool) -> DemoTrial | None:
        return self._save_transition(opened, opened.record_closure(confirmed=confirmed))

    def _save_transition(self, current: DemoTrial, updated: DemoTrial) -> DemoTrial | None:
        if updated is current:
            return None
        with closing(self._connect()) as connection, connection:
            changed = connection.execute("""
                UPDATE demo_trial SET state = ?, attempts = ?
                WHERE id = 1 AND state = ? AND attempts = ?
            """, (updated.state.name, updated.attempts, current.state.name, current.attempts))
            return updated if changed.rowcount == 1 else None
