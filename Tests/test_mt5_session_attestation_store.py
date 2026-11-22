import ast
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import multiprocessing
import os
from pathlib import Path
import sqlite3

import pytest

from Core.mt5_account_context import MT5AccountContext
from Core.mt5_account_scope_binding import MT5AccountScopeBinding, SyntheticBrokerSession
from Core.mt5_session_attestation import SyntheticAttestation, evaluate_attestations
from Database import mt5_session_attestation_store as module
from Database.mt5_session_attestation_store import AttestationHistoryError, MT5SessionAttestationStore


SCOPE, SESSION, ID, OTHER = (
    f"00000000-0000-4000-8000-{i:012d}" for i in range(1, 5)
)
NOW = datetime(2026, 11, 21, tzinfo=timezone.utc)
CONTEXT = MT5AccountContext(account_scope_id=SCOPE, server_id="Demo", magic=1,
                            phoenix_symbol="EURUSD", broker_symbol="EURUSD.demo")
BINDING = MT5AccountScopeBinding(context=CONTEXT, expected_session_id=SESSION)
CLAIM = SyntheticAttestation(
    attestation_id=ID, origin="SYNTHETIC_FIXTURE",
    session=SyntheticBrokerSession(account_scope_id=SCOPE, session_id=SESSION, server_id="Demo"),
    acquired_at=NOW, valid_from=NOW, valid_until=NOW + timedelta(days=1),
)


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "session.synthetic-attestations.sqlite"
    return path, MT5SessionAttestationStore(path, BINDING, create=True)


def test_new_and_reopened_archive_matches_step11(archive):
    path, store = archive
    assert store.replay(evaluated_at=NOW).value == "MISSING"
    store.append(CLAIM)
    reopened = MT5SessionAttestationStore(path, BINDING)
    for instant in (NOW, CLAIM.valid_until):
        assert reopened.replay(evaluated_at=instant) == evaluate_attestations(
            BINDING, (CLAIM,), evaluated_at=instant
        )
    assert reopened.replay(evaluated_at=NOW.replace(tzinfo=None)).value == "INCONSISTENT"
    with pytest.raises(FileExistsError):
        MT5SessionAttestationStore(path, BINDING, create=True)


@pytest.mark.parametrize("disposition,successor", [("REVOKED", None), ("REPLACED", ID)])
def test_terminal_event_survives_reopen_and_later_claim(archive, disposition, successor):
    path, store = archive
    store.append(CLAIM)
    store.append(replace(CLAIM, attestation_id=OTHER, disposition=disposition),
                 successor_session_id=successor)
    reopened = MT5SessionAttestationStore(path, BINDING)
    assert reopened.replay(evaluated_at=NOW).value == disposition
    reopened.append(replace(CLAIM, attestation_id=SCOPE))
    assert MT5SessionAttestationStore(path, BINDING).replay(evaluated_at=NOW).value == disposition
    with closing(sqlite3.connect(path)) as db:
        payload = db.execute("SELECT payload FROM session_events WHERE sequence=2").fetchone()[0]
    assert '"broker_session_verification":"NOT_VERIFIED"' in payload
    if successor:
        assert f'"successor_session_id":"{successor}"' in payload


def test_duplicate_rejected_and_distinct_conflicting_claims_block(archive):
    _, store = archive
    store.append(CLAIM)
    for duplicate in (CLAIM, replace(CLAIM, valid_until=NOW + timedelta(days=2))):
        with pytest.raises(AttestationHistoryError, match="duplicate"):
            store.append(duplicate)
    store.append(replace(CLAIM, attestation_id=OTHER))
    assert store.replay(evaluated_at=NOW).value == "CONFLICT"


@pytest.mark.parametrize("field,value", [
    ("account_scope_id", OTHER), ("server_id", "demo"), ("session_id", OTHER),
])
def test_mismatched_event_and_archive_binding_block(archive, field, value):
    path, store = archive
    store.append(CLAIM)
    with pytest.raises(AttestationHistoryError, match="identity mismatch"):
        store.append(replace(CLAIM, session=replace(CLAIM.session, **{field: value})))
    binding = (replace(BINDING, expected_session_id=value) if field == "session_id"
               else replace(BINDING, context=replace(CONTEXT, **{field: value})))
    assert MT5SessionAttestationStore(path, binding).replay(evaluated_at=NOW).value == "INCONSISTENT"


@pytest.mark.parametrize("sql", [
    "UPDATE session_events SET payload='{}'",
    "DELETE FROM session_events",
    "INSERT OR REPLACE INTO session_events SELECT * FROM session_events",
])
def test_sqlite_protects_event_rows(archive, sql):
    path, store = archive
    store.append(CLAIM)
    with closing(sqlite3.connect(path)) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(sql)
    assert store.replay(evaluated_at=NOW).value == "SYNTHETIC_MATCH"


@pytest.mark.parametrize("trigger,sql", [
    ("events_no_delete", "DELETE FROM session_events WHERE sequence=2"),
    ("events_no_delete", "DELETE FROM session_events WHERE sequence=1"),
    ("events_no_update", "UPDATE session_events SET sequence=10 WHERE sequence=2"),
    ("events_no_update", "UPDATE session_events SET payload='{}' WHERE sequence=2"),
])
def test_replay_blocks_tampering_even_after_trigger_is_restored(archive, trigger, sql):
    path, store = archive
    store.append(CLAIM)
    store.append(replace(CLAIM, attestation_id=OTHER, disposition="REVOKED"))
    with closing(sqlite3.connect(path)) as db, db:
        definition = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (trigger,)).fetchone()[0]
        db.execute(f"DROP TRIGGER {trigger}")
        db.execute(sql)
        db.execute(definition)
    assert MT5SessionAttestationStore(path, BINDING).replay(evaluated_at=NOW).value == "INCONSISTENT"


def test_missing_file_or_invalid_database_blocks_without_creation(tmp_path):
    path = tmp_path / "missing.synthetic-attestations.sqlite"
    store = MT5SessionAttestationStore(path, BINDING)
    assert store.replay(evaluated_at=NOW).value == "INCONSISTENT"
    assert not path.exists()
    path.write_bytes(b"invalid SQLite")
    assert store.replay(evaluated_at=NOW).value == "INCONSISTENT"


def test_naive_event_timestamp_is_rejected():
    with pytest.raises(ValueError, match="UTC"):
        replace(CLAIM, acquired_at=NOW.replace(tzinfo=None))


def test_storage_dependencies_stay_offline():
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module in {
                "contextlib", "dataclasses", "datetime", "enum", "hashlib", "pathlib", "tempfile", "uuid",
                "Core.mt5_account_scope_binding", "Core.mt5_position_identity",
                "Core.mt5_session_attestation",
            }
        elif isinstance(node, ast.Import):
            assert all(alias.name in {"json", "sqlite3"} for alias in node.names)


_PROCESS_TIMEOUT = 30
_CRASH_EXIT = 41


def _writer(path, event, successor, checkpoint, action, channel):
    """Instrument the real append transaction in this spawned process only."""
    connect = sqlite3.connect

    def pause():
        channel.send("checkpoint")
        if action == "crash":
            os._exit(_CRASH_EXIT)
        if not channel.poll(_PROCESS_TIMEOUT) or channel.recv() != "continue":
            raise RuntimeError("test writer did not receive release")

    class InstrumentedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if checkpoint == "begin" and sql == "BEGIN IMMEDIATE":
                channel.send("begin")
            if checkpoint == "before_insert" and sql.startswith("INSERT INTO session_events"):
                pause()
            cursor = super().execute(sql, parameters)
            if (
                checkpoint == "after_insert" and sql.startswith("INSERT INTO session_events")
                or checkpoint == "after_head" and sql.startswith("UPDATE history_head")
            ):
                pause()
            return cursor

    def instrumented_connect(*args, **kwargs):
        return connect(*args, factory=InstrumentedConnection, **kwargs)

    sqlite3.connect = instrumented_connect
    try:
        MT5SessionAttestationStore(path, BINDING).append(event, successor_session_id=successor)
    except sqlite3.OperationalError as error:
        channel.send(("sqlite_error", error.sqlite_errorcode))
    except AttestationHistoryError as error:
        channel.send(("history_error", str(error)))
    else:
        if checkpoint == "after_commit":
            os._exit(_CRASH_EXIT)
        channel.send("committed")
    finally:
        sqlite3.connect = connect
        channel.close()


@contextmanager
def _spawn_writer(path, event, *, checkpoint, action="pause", successor=None):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(
        target=_writer, args=(path, event, successor, checkpoint, action, child)
    )
    with parent, child:
        process.start()
        child.close()
        try:
            yield process, parent
        finally:
            if process.is_alive():
                process.terminate()
            process.join(_PROCESS_TIMEOUT)
            if process.is_alive():
                process.kill()
                process.join(_PROCESS_TIMEOUT)
            assert not process.is_alive(), "spawned writer failed to stop"
            process.close()


def _receive(channel):
    assert channel.poll(_PROCESS_TIMEOUT), "spawned writer did not report its outcome"
    return channel.recv()


def _assert_exit(process, code=0):
    process.join(_PROCESS_TIMEOUT)
    assert process.exitcode == code


def _snapshot(path, expected_ids, expected_status):
    reopened = MT5SessionAttestationStore(path, BINDING)
    # _read validates schema, canonical payload, binding, sequence, head and all hashes.
    with reopened._transaction() as db:
        records, digest = reopened._read(db)
        assert tuple(record.attestation_id for record in records) == expected_ids
        assert db.execute("SELECT event_count,digest FROM history_head").fetchone() == (
            len(expected_ids), digest,
        )
    assert reopened.replay(evaluated_at=NOW).value == expected_status


@pytest.mark.parametrize("checkpoint", ["before_insert", "after_insert", "after_head"])
def test_spawned_process_crash_rolls_back_at_each_append_boundary(archive, checkpoint):
    path, store = archive
    store.append(CLAIM)
    revoke = replace(CLAIM, attestation_id=OTHER, disposition="REVOKED")
    with _spawn_writer(path, revoke, checkpoint=checkpoint, action="crash") as (process, pipe):
        assert _receive(pipe) == "checkpoint"
        _assert_exit(process, _CRASH_EXIT)
    _snapshot(path, (ID,), "SYNTHETIC_MATCH")
    store.append(revoke)
    _snapshot(path, (ID, OTHER), "REVOKED")


@pytest.mark.parametrize("disposition,successor", [("REVOKED", None), ("REPLACED", ID)])
def test_concurrent_replay_observes_only_committed_snapshot(archive, disposition, successor):
    path, store = archive
    store.append(CLAIM)
    event = replace(CLAIM, attestation_id=OTHER, disposition=disposition)
    with _spawn_writer(path, event, checkpoint="after_head", successor=successor) as (process, pipe):
        assert _receive(pipe) == "checkpoint"
        _snapshot(path, (ID,), "SYNTHETIC_MATCH")
        pipe.send("continue")
        assert _receive(pipe) == "committed"
        _assert_exit(process)
    _snapshot(path, (ID, OTHER), disposition)


def test_concurrent_writers_serialize_and_rebuild_sequence_from_committed_head(archive):
    path, store = archive
    store.append(CLAIM)
    first = replace(CLAIM, attestation_id=OTHER, disposition="REPLACED")
    second = replace(CLAIM, attestation_id=SCOPE, disposition="REVOKED")
    with _spawn_writer(path, first, checkpoint="after_head") as (writer, holder):
        assert _receive(holder) == "checkpoint"
        with _spawn_writer(path, second, checkpoint="begin") as (contender, waiting):
            assert _receive(waiting) == "begin"
            _snapshot(path, (ID,), "SYNTHETIC_MATCH")
            holder.send("continue")
            assert _receive(holder) == "committed"
            assert _receive(waiting) == "committed"
            _assert_exit(writer)
            _assert_exit(contender)
    _snapshot(path, (ID, OTHER, SCOPE), "REVOKED")


def test_sqlite_lock_timeout_blocks_writer_and_exclusive_lock_blocks_replay(archive):
    path, store = archive
    store.append(CLAIM)
    with store._transaction() as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert db.execute("PRAGMA busy_timeout").fetchone() == (5000,)

    revoke = replace(CLAIM, attestation_id=OTHER, disposition="REVOKED")
    with closing(sqlite3.connect(path)) as lock, lock:
        lock.execute("BEGIN EXCLUSIVE")
        with _spawn_writer(path, revoke, checkpoint="begin") as (process, pipe):
            assert _receive(pipe) == "begin"
            assert _receive(pipe) == ("sqlite_error", sqlite3.SQLITE_BUSY)
            _assert_exit(process)
        assert store.replay(evaluated_at=NOW).value == "INCONSISTENT"
        assert store.reconcile_event(revoke).value == "HISTORY_UNVERIFIABLE"
        lock.rollback()
    _snapshot(path, (ID,), "SYNTHETIC_MATCH")


@pytest.mark.parametrize("disposition,successor", [("REVOKED", None), ("REPLACED", ID)])
def test_reconcile_after_commit_without_reply(archive, disposition, successor):
    path, store = archive
    store.append(CLAIM)
    event = replace(CLAIM, attestation_id=OTHER, disposition=disposition)
    with _spawn_writer(path, event, checkpoint="after_commit", successor=successor) as (process, pipe):
        _assert_exit(process, _CRASH_EXIT)
        # Windows may report the closed pipe at poll() rather than recv().
        with pytest.raises((EOFError, BrokenPipeError)):
            _receive(pipe)

    reopened = MT5SessionAttestationStore(path, BINDING)
    assert reopened.reconcile_event(event, successor_session_id=successor).value == "VERIFIED_REGISTERED"
    changed = replace(event, valid_until=event.valid_until + timedelta(days=1))
    assert reopened.reconcile_event(changed, successor_session_id=successor).value == "PAYLOAD_CONFLICT"
    if successor is not None:
        assert reopened.reconcile_event(event).value == "PAYLOAD_CONFLICT"
    with pytest.raises(AttestationHistoryError, match="duplicate event id"):
        reopened.append(event, successor_session_id=successor)
    _snapshot(path, (ID, OTHER), disposition)


def test_verified_absence_after_rollback_allows_same_id_to_be_submitted(archive):
    path, store = archive
    with _spawn_writer(path, CLAIM, checkpoint="after_head", action="crash") as (process, pipe):
        assert _receive(pipe) == "checkpoint"
        _assert_exit(process, _CRASH_EXIT)
    reopened = MT5SessionAttestationStore(path, BINDING)
    assert reopened.reconcile_event(CLAIM).value == "NOT_REGISTERED"
    with _spawn_writer(path, CLAIM, checkpoint="begin") as (process, pipe):
        assert _receive(pipe) == "begin"
        assert _receive(pipe) == "committed"
        _assert_exit(process)
    assert store.reconcile_event(CLAIM).value == "VERIFIED_REGISTERED"
    with pytest.raises(AttestationHistoryError, match="duplicate event id"):
        store.append(CLAIM)
    _snapshot(path, (ID,), "SYNTHETIC_MATCH")


def test_different_id_is_not_a_match_and_unverified_history_cannot_prove_absence(archive):
    path, store = archive
    store.append(CLAIM)
    other = replace(CLAIM, attestation_id=OTHER)
    assert store.reconcile_event(other).value == "NOT_REGISTERED"
    store.append(other)
    assert store.reconcile_event(other).value == "VERIFIED_REGISTERED"
    _snapshot(path, (ID, OTHER), "CONFLICT")
    missing = replace(CLAIM, attestation_id=SCOPE)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE history_head SET event_count=0")
    reopened = MT5SessionAttestationStore(path, BINDING)
    assert reopened.reconcile_event(missing).value == "HISTORY_UNVERIFIABLE"
    assert reopened.reconcile_event(CLAIM).value == "HISTORY_UNVERIFIABLE"


def test_concurrent_submissions_of_same_id_commit_once(archive):
    path, store = archive
    with _spawn_writer(path, CLAIM, checkpoint="after_head") as (first, holding):
        assert _receive(holding) == "checkpoint"
        with _spawn_writer(path, CLAIM, checkpoint="begin") as (second, waiting):
            assert _receive(waiting) == "begin"
            assert store.reconcile_event(CLAIM).value == "NOT_REGISTERED"
            holding.send("continue")
            assert _receive(holding) == "committed"
            assert _receive(waiting) == ("history_error", "duplicate event id")
            _assert_exit(first)
            _assert_exit(second)
    assert store.reconcile_event(CLAIM).value == "VERIFIED_REGISTERED"
    _snapshot(path, (ID,), "SYNTHETIC_MATCH")
