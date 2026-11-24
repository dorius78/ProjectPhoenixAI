"""Create and restore verified SQLite database copies without overwriting files."""

import os
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path


class DatabaseBackupError(RuntimeError):
    """Raised when a database copy cannot be verified or safely published."""


def _integrity_check(connection):
    rows = connection.execute("PRAGMA integrity_check").fetchall()
    if rows != [("ok",)]:
        raise DatabaseBackupError(f"SQLite integrity_check failed: {rows!r}")


def _copy_database(source_path, destination_path):
    source = Path(source_path).expanduser().resolve(strict=True)
    destination = Path(destination_path).expanduser().resolve(strict=False)
    if source == destination:
        raise DatabaseBackupError("Source and destination must be different files.")
    if not source.is_file():
        raise DatabaseBackupError("Source database is not a regular file.")
    if not destination.parent.is_dir():
        raise DatabaseBackupError("Destination directory does not exist.")

    temporary_path = None
    try:
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
        )
        os.close(fd)
        temporary_path = Path(temporary_name)

        source_uri = source.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source_uri, uri=True)) as source_db:
            _integrity_check(source_db)
            with closing(sqlite3.connect(temporary_path)) as copy_db:
                source_db.backup(copy_db)
                _integrity_check(copy_db)
                copy_db.commit()

        # A hard link publishes the complete verified file atomically and fails
        # if the destination already exists, avoiding accidental overwrite.
        os.link(temporary_path, destination)
        return destination
    except FileExistsError as exc:
        raise DatabaseBackupError("Destination already exists; refusing to overwrite.") from exc
    except sqlite3.Error as exc:
        raise DatabaseBackupError(f"SQLite copy failed: {exc}") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def backup_database(database_path, backup_path):
    """Write a consistent, integrity-checked backup to a new path."""
    return _copy_database(database_path, backup_path)


def restore_database(backup_path, database_path):
    """Restore a verified backup to a new path without replacing an existing DB."""
    return _copy_database(backup_path, database_path)
