from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from Core.paper_position_identity import PaperPositionIdentity
from Core.trading_guard_state import TradingGuardState
from Database.trading_guard_state_store import (
    TradingGuardStateStore,
    TradingGuardStoreError,
)

D = Decimal
NOW = datetime(2026, 11, 30, 10, tzinfo=timezone.utc)


@pytest.fixture(params=["BUY", "SELL"])
def lifecycle(request, tmp_path):
    side = request.param

    identity = PaperPositionIdentity(
        account_scope_id=str(uuid4()),
        server_id="PAPER-TEST",
        position_id=str(uuid4()),
        account_currency="USD",
    )

    archive = str(uuid4())
    path = tmp_path / "protection.trading-guard.sqlite"

    store = TradingGuardStateStore.provision(
        path,
        archive_id=archive,
        schema_version=5,
    )

    state = TradingGuardState(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
        account_currency="USD",
        balance_day=NOW.date(),
        day_start_balance=D("10000"),
        daily_pnl=D("0"),
        consecutive_losses=0,
        observed_at=NOW,
        revision=1,
    )

    store.append(state)

    payload = {
        "symbol": "EURUSD",
        "side": side,
        "entry": "1.1000",
        "stop_loss": "1.0900" if side == "BUY" else "1.1100",
        "take_profit": "1.1200" if side == "BUY" else "1.0800",
        "volume": "0.10",
        "quantity_unit": "lots",
        "account_currency": "USD",
    }

    store.register_paper_opening(
        identity=identity,
        opening_revision=1,
        opened_at=NOW,
        payload=payload,
    )

    return store, identity, side, path, archive


def update(store, identity, stop, be=True, minutes=1):
    previous = store.load_paper_protection(identity=identity)

    return store.register_paper_protection(
        identity=identity,
        expected_sequence=previous["sequence"],
        expected_digest=previous["payload_digest"],
        evaluated_at=NOW + timedelta(minutes=minutes),
        stop_loss=D(stop),
        break_even=be,
    )


def test_initial_protection(lifecycle):
    store, identity, side, _, _ = lifecycle

    result = store.load_paper_protection(identity=identity)

    assert result["sequence"] == 0
    assert result["break_even"] is False

    expected = "1.0900" if side == "BUY" else "1.1100"

    assert result["stop_loss"] == D(expected)


def test_break_even(lifecycle):
    store, identity, _, _, _ = lifecycle

    saved = update(store, identity, "1.1000")

    assert saved["sequence"] == 1
    assert saved["break_even"] is True
    assert saved["stop_loss"] == D("1.1000")

    assert store.load_paper_protection(
        identity=identity
    ) == saved


def test_trailing_progression(lifecycle):
    store, identity, side, _, _ = lifecycle

    update(store, identity, "1.1000")

    stop = "1.1050" if side == "BUY" else "1.0950"

    saved = update(store, identity, stop, minutes=2)

    assert saved["sequence"] == 2
    assert saved["stop_loss"] == D(stop)


def test_restart_recovery(lifecycle):
    store, identity, side, path, archive = lifecycle

    update(store, identity, "1.1000")

    stop = "1.1050" if side == "BUY" else "1.0950"

    saved = update(store, identity, stop, minutes=2)

    reopened = TradingGuardStateStore(
        path, archive_id=archive
    )

    assert reopened.load_paper_protection(
        identity=identity
    ) == saved

    active = reopened.load_active_paper_position(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
    )

    assert active["dynamic_protection"] == saved


def test_stop_regression_blocked(lifecycle):
    store, identity, side, _, _ = lifecycle

    update(store, identity, "1.1000")

    stop = "1.0990" if side == "BUY" else "1.1010"

    with pytest.raises(TradingGuardStoreError):
        update(store, identity, stop, minutes=2)


def test_break_even_regression_blocked(lifecycle):
    store, identity, _, _, _ = lifecycle

    update(store, identity, "1.1000")

    with pytest.raises(TradingGuardStoreError):
        update(
            store, identity, "1.1000",
            be=False, minutes=2,
        )


def test_stale_sequence_blocked(lifecycle):
    store, identity, _, _, _ = lifecycle

    previous = store.load_paper_protection(identity=identity)

    update(store, identity, "1.1000")

    with pytest.raises(TradingGuardStoreError):
        store.register_paper_protection(
            identity=identity,
            expected_sequence=previous["sequence"],
            expected_digest=previous["payload_digest"],
            evaluated_at=NOW + timedelta(minutes=2),
            stop_loss=D("1.1000"),
            break_even=True,
        )


def test_invalid_digest_blocked(lifecycle):
    store, identity, _, _, _ = lifecycle

    with pytest.raises(TradingGuardStoreError):
        store.register_paper_protection(
            identity=identity,
            expected_sequence=0,
            expected_digest="invalid",
            evaluated_at=NOW + timedelta(minutes=1),
            stop_loss=D("1.1000"),
            break_even=True,
        )


def test_time_regression_blocked(lifecycle):
    store, identity, _, _, _ = lifecycle

    update(store, identity, "1.1000", minutes=2)

    with pytest.raises(TradingGuardStoreError):
        update(store, identity, "1.1000", minutes=1)


def test_target_crossing_blocked(lifecycle):
    store, identity, side, _, _ = lifecycle

    stop = "1.1300" if side == "BUY" else "1.0700"

    with pytest.raises(TradingGuardStoreError):
        update(store, identity, stop)


@pytest.mark.parametrize("stop", ["NaN", "Infinity", "0", "-1"])
def test_invalid_stop_blocked(lifecycle, stop):
    store, identity, _, _, _ = lifecycle

    with pytest.raises(TradingGuardStoreError):
        update(store, identity, stop)


def test_unchanged_protection_blocked(lifecycle):
    store, identity, _, _, _ = lifecycle

    saved = update(store, identity, "1.1000")

    with pytest.raises(TradingGuardStoreError):
        update(store, identity, "1.1000", minutes=2)

    assert store.load_paper_protection(
        identity=identity
    ) == saved


def test_immutable_protection(lifecycle):
    store, identity, _, _, _ = lifecycle

    saved = update(store, identity, "1.1000")

    for statement in (
        "UPDATE paper_position_protections SET payload='invalid'",
        "DELETE FROM paper_position_protections",
        "INSERT OR REPLACE INTO paper_position_protections "
        "SELECT * FROM paper_position_protections",
    ):
        with pytest.raises(TradingGuardStoreError):
            with store._transaction(write=True) as db:
                db.execute(statement)

    assert store.load_paper_protection(
        identity=identity
    ) == saved

from Core.trading_guard_accounting import ClosedTradeRiskEvent


def close_event(identity, minutes=5, pnl="-50"):
    return ClosedTradeRiskEvent(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
        account_currency=identity.account_currency,
        trade_id=identity.trade_id,
        net_pnl=D(pnl),
        closed_at=NOW + timedelta(minutes=minutes),
    )


def latest_state(store, identity):
    return store.load_latest(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
    )


@pytest.mark.parametrize("pnl", ["-50", "50", "0"])
def test_v5_atomic_close(lifecycle, pnl):
    store, identity, _, _, _ = lifecycle

    protection = update(store, identity, "1.1000")
    event = close_event(identity, pnl=pnl)

    result = store.register_paper_close(
        identity=identity,
        event=event,
        expected_protection_digest=protection["payload_digest"],
    )

    assert result.revision == 2
    assert result.daily_pnl == D(pnl)
    assert result.consecutive_losses == int(D(pnl) < 0)

    assert store.load_active_paper_position(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
    ) is None

    assert latest_state(store, identity) == result


def test_v5_missing_protection_digest(lifecycle):
    store, identity, _, _, _ = lifecycle

    before = latest_state(store, identity)

    with pytest.raises(TradingGuardStoreError):
        store.register_paper_close(
            identity=identity,
            event=close_event(identity),
        )

    assert latest_state(store, identity) == before


def test_v5_stale_close_digest(lifecycle):
    store, identity, _, _, _ = lifecycle

    previous = store.load_paper_protection(identity=identity)

    update(store, identity, "1.1000")

    before = latest_state(store, identity)

    with pytest.raises(TradingGuardStoreError):
        store.register_paper_close(
            identity=identity,
            event=close_event(identity),
            expected_protection_digest=previous["payload_digest"],
        )

    assert latest_state(store, identity) == before


@pytest.mark.parametrize("minutes", [1, 2])
def test_v5_close_time_conflict(lifecycle, minutes):
    store, identity, _, _, _ = lifecycle

    protection = update(
        store, identity, "1.1000", minutes=2
    )

    before = latest_state(store, identity)

    with pytest.raises(TradingGuardStoreError):
        store.register_paper_close(
            identity=identity,
            event=close_event(identity, minutes=minutes),
            expected_protection_digest=protection["payload_digest"],
        )

    assert latest_state(store, identity) == before


def test_v5_close_exact_replay(lifecycle):
    store, identity, _, _, _ = lifecycle

    protection = update(store, identity, "1.1000")

    args = {
        "identity": identity,
        "event": close_event(identity),
        "expected_protection_digest": protection["payload_digest"],
    }

    first = store.register_paper_close(**args)
    second = store.register_paper_close(**args)

    assert first == second
    assert latest_state(store, identity).revision == 2
    assert latest_state(store, identity).daily_pnl == D("-50")


def test_v5_protection_after_close_blocked(lifecycle):
    store, identity, side, _, _ = lifecycle

    protection = update(store, identity, "1.1000")

    store.register_paper_close(
        identity=identity,
        event=close_event(identity),
        expected_protection_digest=protection["payload_digest"],
    )

    stop = "1.1050" if side == "BUY" else "1.0950"

    with pytest.raises(TradingGuardStoreError):
        update(store, identity, stop, minutes=6)


def test_v5_close_restart(lifecycle):
    store, identity, _, path, archive = lifecycle

    protection = update(store, identity, "1.1000")

    result = store.register_paper_close(
        identity=identity,
        event=close_event(identity),
        expected_protection_digest=protection["payload_digest"],
    )

    reopened = TradingGuardStateStore(
        path, archive_id=archive
    )

    assert latest_state(reopened, identity) == result

    assert reopened.load_paper_protection(
        identity=identity
    ) == protection

    assert reopened.load_active_paper_position(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
    ) is None

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


def verified_history(store, identity):
    return store.verify_paper_history(
        account_scope_id=identity.account_scope_id,
        server_id=identity.server_id,
    )


def test_v5_complete_active_history(lifecycle):
    store, identity, _, _, _ = lifecycle

    saved = update(store, identity, "1.1000")
    history = verified_history(store, identity)

    assert history["status"] == "PAPER_HISTORY_VERIFIED"
    assert history["opening_count"] == 1
    assert history["closure_count"] == 0
    assert history["active_identity"] == identity

    assert history["protection_snapshot"] == (
        (identity.position_id, 1, saved["payload_digest"]),
    )


def test_v5_complete_closed_history(lifecycle):
    store, identity, _, path, archive = lifecycle

    saved = update(store, identity, "1.1000")

    store.register_paper_close(
        identity=identity,
        event=close_event(identity),
        expected_protection_digest=saved["payload_digest"],
    )

    reopened = TradingGuardStateStore(
        path, archive_id=archive
    )

    history = verified_history(reopened, identity)

    assert history["opening_count"] == 1
    assert history["closure_count"] == 1
    assert history["active_identity"] is None

    assert history["protection_snapshot"] == (
        (identity.position_id, 1, saved["payload_digest"]),
    )


def test_v5_snapshot_changes(lifecycle):
    store, identity, _, _, _ = lifecycle

    before = verified_history(store, identity)

    update(store, identity, "1.1000")

    after = verified_history(store, identity)

    assert before != after

    assert before["accounting_state"] == after["accounting_state"]


def test_v5_concurrent_protection(lifecycle):
    store, identity, side, path, archive = lifecycle

    previous = store.load_paper_protection(
        identity=identity
    )

    barrier = Barrier(2)

    def worker(stop):
        connection = TradingGuardStateStore(
            path, archive_id=archive
        )

        barrier.wait(timeout=10)

        try:
            connection.register_paper_protection(
                identity=identity,
                expected_sequence=previous["sequence"],
                expected_digest=previous["payload_digest"],
                evaluated_at=NOW + timedelta(minutes=1),
                stop_loss=D(stop),
                break_even=True,
            )
            return "PASS"
        except TradingGuardStoreError:
            return "BLOCKED"

    stops = (
        ["1.1000", "1.1050"]
        if side == "BUY"
        else ["1.1000", "1.0950"]
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, stops))

    assert sorted(results) == ["BLOCKED", "PASS"]

    saved = store.load_paper_protection(identity=identity)

    assert saved["sequence"] == 1

    history = verified_history(store, identity)

    assert history["protection_snapshot"] == (
        (identity.position_id, 1, saved["payload_digest"]),
    )


def test_v5_concurrent_close_and_protection(lifecycle):
    store, identity, _, path, archive = lifecycle

    previous = store.load_paper_protection(
        identity=identity
    )

    barrier = Barrier(2)

    def worker(action):
        connection = TradingGuardStateStore(
            path, archive_id=archive
        )

        barrier.wait(timeout=10)

        try:
            if action == "CLOSE":
                connection.register_paper_close(
                    identity=identity,
                    event=close_event(identity),
                    expected_protection_digest=previous["payload_digest"],
                )
            else:
                connection.register_paper_protection(
                    identity=identity,
                    expected_sequence=previous["sequence"],
                    expected_digest=previous["payload_digest"],
                    evaluated_at=NOW + timedelta(minutes=1),
                    stop_loss=D("1.1000"),
                    break_even=True,
                )

            return action
        except TradingGuardStoreError:
            return "BLOCKED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ["CLOSE", "UPDATE"]))

    assert results.count("BLOCKED") == 1

    history = verified_history(store, identity)

    if "CLOSE" in results:
        assert history["closure_count"] == 1
        assert history["accounting_state"].daily_pnl == D("-50")
    else:
        assert history["closure_count"] == 0
        assert history["accounting_state"].daily_pnl == D("0")
        assert history["protection_snapshot"][0][1] == 1
