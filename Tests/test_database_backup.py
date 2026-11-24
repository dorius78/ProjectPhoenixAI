import sqlite3
from contextlib import closing

import pytest

from Database.database_backup import (
    DatabaseBackupError,
    backup_database,
    restore_database,
)


def _create_database(path):
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute("CREATE TABLE trades (trade_id TEXT UNIQUE, pnl REAL)")
            connection.execute("INSERT INTO trades VALUES ('trade-1', 12.5)")


def _trade_rows(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("SELECT trade_id, pnl FROM trades").fetchall()


def test_backup_and_restore_preserve_database_rows(tmp_path):
    source = tmp_path / "source.sqlite"
    backup = tmp_path / "backup.sqlite"
    restored = tmp_path / "restored.sqlite"
    _create_database(source)

    assert backup_database(source, backup) == backup.resolve()
    assert restore_database(backup, restored) == restored.resolve()
    assert _trade_rows(restored) == [("trade-1", 12.5)]


def test_backup_refuses_to_overwrite_existing_destination(tmp_path):
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "existing.sqlite"
    _create_database(source)
    _create_database(destination)

    with pytest.raises(DatabaseBackupError, match="already exists"):
        backup_database(source, destination)

    assert _trade_rows(destination) == [("trade-1", 12.5)]


def test_backup_rejects_corrupt_source(tmp_path):
    source = tmp_path / "corrupt.sqlite"
    destination = tmp_path / "backup.sqlite"
    source.write_bytes(b"not a sqlite database")

    with pytest.raises(DatabaseBackupError):
        backup_database(source, destination)

    assert not destination.exists()
