from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import sqlite3

import pytest

from Core.mt5_demo_trial import DemoTrial, DemoTrialState, DemoTrialStore


def reserve(trial):
    return trial.reserve_opening(demo_confirmed=True, signal_valid=True)


def test_three_sequential_openings_and_no_fourth():
    trial = DemoTrial()
    for count in range(1, 4):
        trial = reserve(trial)
        assert trial.attempts == count
        assert trial.state is DemoTrialState.OPENING_PENDING
        assert reserve(trial) is trial
        trial = trial.record_opening(confirmed=True)
        assert trial.state is DemoTrialState.POSITION_OPEN
        assert reserve(trial) is trial
        trial = trial.record_closure(confirmed=True)

    assert trial.state is DemoTrialState.FINISHED
    assert reserve(trial) is trial


def test_missing_signal_does_not_consume_attempt():
    trial = DemoTrial()
    assert trial.reserve_opening(demo_confirmed=True, signal_valid=False) is trial


@pytest.mark.parametrize("demo_confirmed", [None, False, 1])
def test_unconfirmed_demo_blocks_opening(demo_confirmed):
    trial = DemoTrial().reserve_opening(demo_confirmed=demo_confirmed, signal_valid=True)
    assert trial.state is DemoTrialState.BLOCKED
    assert trial.attempts == 0
    assert reserve(trial) is trial


def test_missing_opening_confirmation_halts_trial():
    trial = reserve(DemoTrial()).record_opening(confirmed=False)
    assert trial.state is DemoTrialState.BLOCKED
    assert trial.attempts == 1
    assert reserve(trial) is trial


def test_missing_closure_confirmation_halts_trial():
    opened = reserve(DemoTrial()).record_opening(confirmed=True)
    trial = opened.record_closure(confirmed=False)
    assert trial.state is DemoTrialState.BLOCKED
    assert reserve(trial) is trial


def test_store_keeps_limit_and_pending_state_after_restart(tmp_path):
    path = tmp_path / "trial.sqlite"
    store = DemoTrialStore.provision(path)
    for count in range(1, 4):
        reservation = reserve(store)
        assert reservation.attempts == count
        store = DemoTrialStore(path)
        assert store.load() == reservation
        assert reserve(store) is None
        opened = store.record_opening(reservation, confirmed=True)
        assert store.record_opening(reservation, confirmed=True) is None
        assert store.record_closure(opened, confirmed=True) is not None

    assert DemoTrialStore(path).load().state is DemoTrialState.FINISHED
    assert reserve(store) is None
    with pytest.raises(FileExistsError):
        DemoTrialStore.provision(path)


def test_concurrent_store_reservations_have_single_winner(tmp_path, monkeypatch):
    store = DemoTrialStore.provision(tmp_path / "trial.sqlite")
    gate = Barrier(2)
    load = store.load

    def synchronized_load():
        state = load()
        gate.wait(timeout=10)
        return state

    monkeypatch.setattr(store, "load", synchronized_load)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: reserve(store), range(2)))
    assert outcomes.count(None) == 1
    assert load() == DemoTrial(DemoTrialState.OPENING_PENDING, 1)


def test_store_refuses_unknown_account_and_missing_database(tmp_path):
    path = tmp_path / "trial.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        reserve(DemoTrialStore(path))
    assert not path.exists()
    store = DemoTrialStore.provision(path)
    assert store.reserve_opening(demo_confirmed=False, signal_valid=True) is None
    assert DemoTrialStore(path).load().state is DemoTrialState.BLOCKED
