from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import timedelta
import multiprocessing
import os
import shutil
import sqlite3

import pytest

from Database.mt5_session_attestation_store import ArchiveContinuity, ArchiveReplacementError, MT5SessionAttestationStore
from Database.mt5_session_event_intent_store import EventIntentError, MT5SessionEventIntentStore
from test_mt5_session_attestation_store import (
    BINDING, CLAIM, ID, NOW, OTHER, _assert_exit, _spawn_writer,
)


TIMEOUT = 30
CRASH_EXIT = 46
EVENT = replace(CLAIM, disposition="REPLACED")


def _open(paths):
    event_path, intent_path = paths
    archive = MT5SessionAttestationStore(event_path, BINDING)
    return archive, MT5SessionEventIntentStore(intent_path, archive)


@pytest.fixture
def paths(tmp_path):
    event_path = tmp_path / "session.synthetic-attestations.sqlite"
    intent_path = tmp_path / "session.synthetic-intents.sqlite"
    archive = MT5SessionAttestationStore(event_path, BINDING, create=True)
    MT5SessionEventIntentStore(intent_path, archive, create=True)
    return event_path, intent_path


def _caller(paths, stage, record, channel):
    archive, intents = _open(paths)
    channel.send("ready")
    if not channel.poll(TIMEOUT) or channel.recv() != "go":
        raise RuntimeError("test caller did not receive release")

    if stage.startswith("reconcile:"):
        _reconcile_worker(archive, intents, record.attestation_id, stage.split(":")[1], channel)
        return

    if stage == "intent_rollback":
        transaction = intents._transaction

        @contextmanager
        def interrupted_intent(**kwargs):
            with transaction(**kwargs) as db:
                yield db
                os._exit(CRASH_EXIT)

        intents._transaction = interrupted_intent

    try:
        intent = intents.prepare(record, successor_session_id=OTHER)
    except EventIntentError as error:
        channel.send(str(error))
        return
    if stage == "prepare":
        channel.send(intent.canonical_payload)
        return
    if stage == "intent_saved":
        os._exit(CRASH_EXIT)

    append = archive.append

    def interrupted_append(*args, **kwargs):
        if stage == "before_append":
            os._exit(CRASH_EXIT)
        append(*args, **kwargs)
        os._exit(CRASH_EXIT)

    if stage == "event_rollback":
        transaction = archive._transaction

        @contextmanager
        def interrupted_event(**kwargs):
            with transaction(**kwargs) as db:
                yield db
                os._exit(CRASH_EXIT)

        archive._transaction = interrupted_event
    archive.append = interrupted_append
    intents.submit_prepared(record.attestation_id)


def _reconcile_worker(archive, intents, event_id, checkpoint, channel):
    require = intents._require
    observe = archive.reconcile_observation
    set_state = intents._set_state

    def read(db, event_id):
        if checkpoint == "before_read":
            os._exit(CRASH_EXIT)
        intent = require(db, event_id)
        if checkpoint == "after_read":
            os._exit(CRASH_EXIT)
        return intent

    def observed(*args, **kwargs):
        result = observe(*args, **kwargs)
        if checkpoint == "after_observation":
            os._exit(CRASH_EXIT)
        if checkpoint == "hold":
            channel.send("observed")
            if not channel.poll(TIMEOUT) or channel.recv() != "continue":
                raise RuntimeError("test caller did not receive release")
        return result

    def update(db, intent, state):
        if checkpoint == "during_update":
            # SQLite calls this trigger inside the UPDATE in the test transaction.
            db.create_function("test_crash", 0, lambda: os._exit(CRASH_EXIT))
            db.execute("""CREATE TEMP TRIGGER crash_during_update
                AFTER UPDATE OF state ON main.event_intents
                BEGIN SELECT test_crash(); END""")
        set_state(db, intent, state)
        if checkpoint == "after_update":
            os._exit(CRASH_EXIT)

    intents._require = read
    archive.reconcile_observation = observed
    intents._set_state = update
    channel.send("reconciling")
    try:
        result = intents.reconcile(event_id)
    except sqlite3.OperationalError as error:
        channel.send(("sqlite_error", error.sqlite_errorcode))
    else:
        if checkpoint == "after_commit":
            os._exit(CRASH_EXIT)
        channel.send(result.value)


@contextmanager
def _spawn(paths, stage, record=EVENT):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_caller, args=(paths, stage, record, child))
    with parent, child:
        process.start()
        child.close()
        try:
            assert _receive(parent) == "ready"
            yield process, parent
        finally:
            if process.is_alive():
                process.terminate()
            process.join(TIMEOUT)
            assert not process.is_alive(), "test caller failed to stop"
            process.close()


def _receive(channel):
    assert channel.poll(TIMEOUT), "test caller did not respond"
    return channel.recv()


def _join(process, exitcode):
    process.join(TIMEOUT)
    assert process.exitcode == exitcode


@pytest.mark.parametrize("stage,stored_state,expected", [
    ("intent_rollback", None, None),
    ("intent_saved", "PREPARED", "NOT_REGISTERED"),
    ("before_append", "SUBMISSION_UNKNOWN", "NOT_REGISTERED"),
    ("event_rollback", "SUBMISSION_UNKNOWN", "NOT_REGISTERED"),
    ("after_commit", "SUBMISSION_UNKNOWN", "VERIFIED_REGISTERED"),
])
def test_restart_recovers_original_intent_and_never_appends(paths, stage, stored_state, expected):
    with _spawn(paths, stage) as (process, pipe):
        pipe.send("go")
        _join(process, CRASH_EXIT)
        with pytest.raises((EOFError, BrokenPipeError)):
            _receive(pipe)
    archive, intents = _open(paths)
    if stored_state is None:
        with pytest.raises(EventIntentError, match="not found"):
            intents.submit_prepared(ID)
        assert archive.replay(evaluated_at=NOW).value == "MISSING"
        return
    intent = intents.load(ID)
    assert intent.state == stored_state
    assert intent.event_id == ID
    assert intent.record == EVENT
    assert intent.successor_session_id == OTHER
    assert intent.canonical_payload == archive._event_payload(EVENT, OTHER)
    assert intents.reconcile(ID).value == expected
    assert _open(paths)[1].load(ID).state == expected
    with pytest.raises(EventIntentError, match="requires reconciliation"):
        intents.submit_prepared(ID)
    with archive._transaction() as db:
        records, _ = archive._read(db)
    assert records == ((EVENT,) if stage == "after_commit" else ())


@pytest.mark.parametrize("conflicting", [False, True])
def test_concurrent_prepare_preserves_one_immutable_intent(paths, conflicting):
    other = replace(EVENT, valid_until=EVENT.valid_until + timedelta(days=1)) if conflicting else EVENT
    with _spawn(paths, "prepare") as (first, one), _spawn(paths, "prepare", other) as (second, two):
        one.send("go")
        two.send("go")
        results = [_receive(one), _receive(two)]
        _join(first, 0)
        _join(second, 0)
    archive, intents = _open(paths)
    stored = intents.load(ID)
    assert stored.canonical_payload in results
    if conflicting:
        assert "same intent ID with different payload" in results
    else:
        assert results == [stored.canonical_payload] * 2
    with closing(sqlite3.connect(paths[1])) as db:
        assert db.execute("SELECT count(*) FROM event_intents").fetchone() == (1,)
    assert archive.replay(evaluated_at=NOW).value == "MISSING"


@pytest.mark.parametrize("outcome", ["PAYLOAD_CONFLICT", "HISTORY_UNVERIFIABLE"])
def test_recovery_records_blocking_observations(paths, outcome):
    archive, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    archive.append(CLAIM)
    if outcome == "HISTORY_UNVERIFIABLE":
        with closing(sqlite3.connect(paths[0])) as db, db:
            db.execute("UPDATE history_head SET event_count=0")
    assert intents.reconcile(ID).value == outcome
    assert _open(paths)[1].load(ID).state == outcome
    with pytest.raises(EventIntentError, match="requires reconciliation"):
        intents.submit_prepared(ID)


@pytest.mark.parametrize("sql", [
    "UPDATE event_intents SET payload='{}'",
    "DELETE FROM event_intents",
    "INSERT OR REPLACE INTO event_intents SELECT * FROM event_intents",
])
def test_original_intent_is_append_only(paths, sql):
    _, intents = _open(paths)
    expected = intents.prepare(EVENT, successor_session_id=OTHER)
    with closing(sqlite3.connect(paths[1])) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(sql)
    assert intents.load(ID) == expected


@pytest.mark.parametrize("state", ["VERIFIED_REGISTERED", "BOGUS"])
def test_incoherent_intent_blocks_submission_and_recovery(paths, state):
    archive, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    with closing(sqlite3.connect(paths[1])) as db, db:
        db.execute("UPDATE event_intents SET state=?", (state,))
    for operation in (intents.load, intents.reconcile, intents.submit_prepared):
        with pytest.raises(EventIntentError, match="state or digest"):
            operation(ID)
    assert archive.replay(evaluated_at=NOW).value == "MISSING"


def test_archive_binding_includes_target_path(paths):
    _, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    other_path = paths[0].with_name("other.synthetic-attestations.sqlite")
    other_archive = MT5SessionAttestationStore(other_path, BINDING, create=True)
    with pytest.raises(EventIntentError, match="target missing or mismatched"):
        MT5SessionEventIntentStore(paths[1], other_archive).reconcile(ID)


def test_first_explicit_submission_consumes_the_prepared_intent(paths):
    archive, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    intents.submit_prepared(ID)
    same = intents.prepare(EVENT, successor_session_id=OTHER)
    assert same.state == "SUBMISSION_UNKNOWN"
    with pytest.raises(EventIntentError, match="requires reconciliation"):
        intents.submit_prepared(ID)
    assert intents.reconcile(ID).value == "VERIFIED_REGISTERED"
    assert archive.replay(evaluated_at=NOW).value == "REPLACED"


def _event_snapshot(archive):
    with archive._transaction() as db:
        records, digest = archive._read(db)
        return records, digest


@pytest.mark.parametrize("checkpoint,outcome", [
    ("before_read", "VERIFIED_REGISTERED"),
    ("after_read", "VERIFIED_REGISTERED"),
    ("after_observation", "VERIFIED_REGISTERED"),
    ("during_update", "VERIFIED_REGISTERED"),
    ("after_update", "VERIFIED_REGISTERED"),
    ("after_commit", "VERIFIED_REGISTERED"),
    ("after_update", "NOT_REGISTERED"),
    ("after_update", "PAYLOAD_CONFLICT"),
    ("after_update", "HISTORY_UNVERIFIABLE"),
])
def test_reconcile_result_is_recoverable_after_process_exit(paths, checkpoint, outcome):
    archive, intents = _open(paths)
    before = intents.prepare(EVENT, successor_session_id=OTHER)
    if outcome == "VERIFIED_REGISTERED":
        intents.submit_prepared(ID)
    elif outcome in {"PAYLOAD_CONFLICT", "HISTORY_UNVERIFIABLE"}:
        archive.append(CLAIM)
    if outcome == "HISTORY_UNVERIFIABLE":
        with closing(sqlite3.connect(paths[0])) as db, db:
            db.execute("UPDATE history_head SET event_count=0")
        snapshot = None
    else:
        snapshot = _event_snapshot(archive)
    old_state = intents.load(ID).state

    with _spawn(paths, f"reconcile:{checkpoint}") as (process, pipe):
        pipe.send("go")
        assert _receive(pipe) == "reconciling"
        _join(process, CRASH_EXIT)
        with pytest.raises((EOFError, BrokenPipeError)):
            _receive(pipe)

    archive, reopened = _open(paths)
    after = reopened.load(ID)
    assert after == replace(before, state=outcome if checkpoint == "after_commit" else old_state)
    assert reopened.reconcile(ID).value == outcome
    assert reopened.reconcile(ID).value == outcome
    assert _open(paths)[1].load(ID) == replace(before, state=outcome)
    with pytest.raises(EventIntentError, match="requires reconciliation"):
        reopened.submit_prepared(ID)
    if snapshot is not None:
        assert _event_snapshot(archive) == snapshot
    else:
        assert archive.replay(evaluated_at=NOW).value == "INCONSISTENT"
    if outcome == "VERIFIED_REGISTERED":
        assert archive.replay(evaluated_at=NOW).value == "REPLACED"


def test_two_reconcilers_agree_without_touching_revoked_event(paths):
    archive, intents = _open(paths)
    revoked = replace(EVENT, disposition="REVOKED")
    intents.prepare(revoked)
    intents.submit_prepared(ID)
    snapshot = _event_snapshot(archive)
    with _spawn(paths, "reconcile:hold", revoked) as (first, one):
        one.send("go")
        assert _receive(one) == "reconciling"
        assert _receive(one) == "observed"
        with _spawn(paths, "reconcile:read", revoked) as (second, two):
            two.send("go")
            assert _receive(two) == "reconciling"
            one.send("continue")
            assert _receive(one) == "VERIFIED_REGISTERED"
            assert _receive(two) == "VERIFIED_REGISTERED"
            _join(first, 0)
            _join(second, 0)
    assert _event_snapshot(archive) == snapshot
    assert archive.replay(evaluated_at=NOW).value == "REVOKED"


def test_uncommitted_event_is_absent_then_verified_after_writer_commit(paths):
    archive, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    with _spawn_writer(paths[0], EVENT, checkpoint="after_head", successor=OTHER) as (writer, pipe):
        assert _receive(pipe) == "checkpoint"
        assert intents.reconcile(ID).value == "NOT_REGISTERED"
        pipe.send("continue")
        assert _receive(pipe) == "committed"
        _assert_exit(writer)
    assert _open(paths)[1].reconcile(ID).value == "VERIFIED_REGISTERED"
    assert _event_snapshot(archive)[0] == (EVENT,)


def test_intent_database_timeout_never_publishes_success(paths):
    archive, intents = _open(paths)
    before = intents.prepare(EVENT, successor_session_id=OTHER)
    with closing(sqlite3.connect(paths[1])) as db, db:
        db.execute("BEGIN IMMEDIATE")
        with _spawn(paths, "reconcile:read") as (process, pipe):
            pipe.send("go")
            assert _receive(pipe) == "reconciling"
            assert _receive(pipe) == ("sqlite_error", sqlite3.SQLITE_BUSY)
            _join(process, 0)
    assert intents.load(ID) == before
    assert _event_snapshot(archive)[0] == ()


@pytest.mark.parametrize("commit_original", [False, True])
def test_changed_conclusive_observation_blocks_and_preserves_historical_result(paths, commit_original):
    archive, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    if commit_original:
        intents.submit_prepared(ID)
    else:
        archive.append(CLAIM)
    previous = intents.reconcile(ID).value
    assert previous == ("VERIFIED_REGISTERED" if commit_original else "PAYLOAD_CONFLICT")
    with closing(sqlite3.connect(paths[0])) as db, db:
        db.execute("UPDATE history_head SET event_count=0")
    with pytest.raises(EventIntentError, match=f"changed from {previous} to HISTORY_UNVERIFIABLE"):
        _open(paths)[1].reconcile(ID)
    assert intents.load(ID).state == previous
    with pytest.raises(EventIntentError, match="requires reconciliation"):
        intents.submit_prepared(ID)


def _replace_fixture(path, source):
    # Retain both originals and only rename files created by this test.
    path.rename(path.with_name("original-" + path.name))
    shutil.copyfile(source, path)


def test_normal_reopen_and_append_preserve_prefix(paths):
    archive, intents = _open(paths)
    initial = archive.checkpoint()
    intents.prepare(EVENT, successor_session_id=OTHER)
    intents.submit_prepared(ID)
    reopened, recovered = _open(paths)
    assert reopened.checkpoint().archive_id == initial.archive_id
    assert reopened.verify_continuity(initial) == ArchiveContinuity.SAME_ARCHIVE_VERIFIED
    assert recovered.verify_continuity() == ArchiveContinuity.SAME_ARCHIVE_VERIFIED
    assert recovered.reconcile(ID).value == "VERIFIED_REGISTERED"


@pytest.mark.parametrize("populated", [False, True])
def test_consistent_new_database_at_same_path_is_detected(paths, populated):
    archive, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    original = archive.checkpoint()
    alternate_path = paths[0].with_name("alternate.synthetic-attestations.sqlite")
    alternate = MT5SessionAttestationStore(alternate_path, BINDING, create=True)
    if populated:
        alternate.append(EVENT, successor_session_id=OTHER)
    assert alternate.checkpoint().archive_id != original.archive_id
    _replace_fixture(paths[0], alternate_path)
    reopened, recovered = _open(paths)
    assert reopened.verify_continuity(original) == ArchiveContinuity.REPLACEMENT_DETECTED
    assert recovered.verify_continuity() == ArchiveContinuity.REPLACEMENT_DETECTED
    assert recovered.reconcile(ID).value == "HISTORY_UNVERIFIABLE"
    assert reopened.replay(evaluated_at=NOW, expected=original).value == "INCONSISTENT"


def test_submission_cannot_write_to_replaced_archive(paths):
    _, intents = _open(paths)
    intents.prepare(EVENT, successor_session_id=OTHER)
    alternate = paths[0].with_name("alternate.synthetic-attestations.sqlite")
    MT5SessionAttestationStore(alternate, BINDING, create=True)
    _replace_fixture(paths[0], alternate)
    with pytest.raises(ArchiveReplacementError):
        _open(paths)[1].submit_prepared(ID)
    assert _open(paths)[0].checkpoint().event_count == 0


@pytest.mark.parametrize("disposition", ["REVOKED", "REPLACED"])
def test_rollback_before_known_terminal_event_is_detected(paths, disposition):
    archive, intents = _open(paths)
    backup = paths[0].with_name("earlier.synthetic-attestations.sqlite")
    shutil.copyfile(paths[0], backup)
    record = replace(EVENT, disposition=disposition)
    successor = OTHER if disposition == "REPLACED" else None
    intents.prepare(record, successor_session_id=successor)
    intents.submit_prepared(ID)
    known = archive.checkpoint()
    assert archive.replay(evaluated_at=NOW, expected=known).value == disposition
    _replace_fixture(paths[0], backup)
    restored, recovered = _open(paths)
    assert restored.checkpoint().archive_id == known.archive_id
    assert recovered.verify_continuity() == ArchiveContinuity.REPLACEMENT_DETECTED
    assert recovered.reconcile(ID).value == "HISTORY_UNVERIFIABLE"
    assert restored.replay(evaluated_at=NOW, expected=known).value == "INCONSISTENT"


def test_same_id_and_length_with_different_prefix_is_detected(paths):
    archive, intents = _open(paths)
    fork_path = paths[0].with_name("fork.synthetic-attestations.sqlite")
    shutil.copyfile(paths[0], fork_path)
    fork = MT5SessionAttestationStore(fork_path, BINDING)
    fork.append(CLAIM)
    intents.prepare(EVENT, successor_session_id=OTHER)
    intents.submit_prepared(ID)
    known = archive.checkpoint()
    assert fork.checkpoint().archive_id == known.archive_id
    assert fork.checkpoint().event_count == known.event_count
    _replace_fixture(paths[0], fork_path)
    assert _open(paths)[1].verify_continuity() == ArchiveContinuity.REPLACEMENT_DETECTED


@pytest.mark.parametrize("failure", ["missing", "corrupt", "binding"])
def test_unverifiable_archive_blocks_without_creating_new_file(paths, failure):
    archive, intents = _open(paths)
    known = archive.checkpoint()
    intents.prepare(EVENT, successor_session_id=OTHER)
    paths[0].rename(paths[0].with_name("original-" + paths[0].name))
    if failure == "corrupt":
        paths[0].write_bytes(b"not sqlite")
    elif failure == "binding":
        binding = replace(BINDING, expected_session_id=OTHER)
        MT5SessionAttestationStore(paths[0], binding, create=True)
    reopened, recovered = _open(paths)
    assert reopened.verify_continuity(known) == ArchiveContinuity.CONTINUITY_UNVERIFIABLE
    assert recovered.verify_continuity() == ArchiveContinuity.CONTINUITY_UNVERIFIABLE
    assert recovered.reconcile(ID).value == "HISTORY_UNVERIFIABLE"
    if failure == "missing":
        assert not paths[0].exists()


def test_missing_reference_is_not_continuity(paths):
    archive, _ = _open(paths)
    paths[1].rename(paths[1].with_name("original-" + paths[1].name))
    assert _open(paths)[1].verify_continuity() == ArchiveContinuity.CONTINUITY_UNVERIFIABLE
    assert archive.verify_continuity(None) == ArchiveContinuity.CONTINUITY_UNVERIFIABLE
    assert not paths[1].exists()


def test_joint_rollback_requires_reference_outside_both_archives(paths):
    archive, intents = _open(paths)
    event_backup = paths[0].with_name("old-" + paths[0].name)
    intent_backup = paths[1].with_name("old-" + paths[1].name)
    for source, backup in zip(paths, (event_backup, intent_backup)):
        shutil.copyfile(source, backup)
    intents.prepare(EVENT, successor_session_id=OTHER)
    intents.submit_prepared(ID)
    independent = archive.checkpoint()
    _replace_fixture(paths[0], event_backup)
    _replace_fixture(paths[1], intent_backup)
    restored, restored_intents = _open(paths)
    assert restored_intents.verify_continuity() == ArchiveContinuity.SAME_ARCHIVE_VERIFIED
    assert restored.verify_continuity(None) == ArchiveContinuity.CONTINUITY_UNVERIFIABLE
    assert restored.verify_continuity(independent) == ArchiveContinuity.REPLACEMENT_DETECTED


def test_two_new_archives_only_agree_with_their_own_reference(paths):
    archive, _ = _open(paths)
    independent = archive.checkpoint()
    for path in paths:
        path.rename(path.with_name("original-" + path.name))
    replacement = MT5SessionAttestationStore(paths[0], BINDING, create=True)
    new_intents = MT5SessionEventIntentStore(paths[1], replacement, create=True)
    assert new_intents.verify_continuity() == ArchiveContinuity.SAME_ARCHIVE_VERIFIED
    assert replacement.verify_continuity(independent) == ArchiveContinuity.REPLACEMENT_DETECTED
