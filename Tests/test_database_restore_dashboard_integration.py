import os
import signal
import shutil
import sqlite3
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import closing
from pathlib import Path

import pytest

from Dashboard import data_service
from Database.database_backup import backup_database, restore_database


def _copy_dashboard_candidate(source_root, candidate_root):
    ignored = shutil.ignore_patterns(
        "__pycache__", "*.pyc", "*.bak", "*.tmp", "*.db", "*.sqlite",
        "mt5_credentials.py*",
    )
    for package in (
        "Config", "Core", "Data", "Dashboard", "Database", "Execution", "Logs"
    ):
        shutil.copytree(
            source_root / package,
            candidate_root / package,
            ignore=ignored,
        )
    shutil.copy2(source_root / "run_dashboard.py", candidate_root / "run_dashboard.py")


def _create_installation_source(path):
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                "CREATE TABLE trades ("
                "id INTEGER PRIMARY KEY, trade_id TEXT UNIQUE, symbol TEXT, side TEXT, "
                "entry REAL, exit REAL, stop_loss REAL, initial_stop_loss REAL, "
                "take_profit REAL, size REAL, pnl REAL, status TEXT, reason TEXT, "
                "open_time TEXT, close_time TEXT, duration REAL, result TEXT, risk_reward REAL"
                ")"
            )
            connection.execute(
                "INSERT INTO trades (trade_id, symbol, side, entry, exit, size, pnl, "
                "status, open_time, close_time) "
                "VALUES ('restore-trade-1', 'EURUSD', 'BUY', 1.08, 1.09, 0.1, 18.75, "
                "'CLOSED', '2026-01-01T10:00:00', '2026-01-01T12:00:00')"
            )


def test_restored_database_in_clean_install_path_is_readable_by_dashboard(
    tmp_path, monkeypatch
):
    source_directory = tmp_path / "source"
    backup_directory = tmp_path / "backups"
    clean_install_data = tmp_path / "clean-install" / "data"
    source_directory.mkdir()
    backup_directory.mkdir()
    clean_install_data.mkdir(parents=True)

    source = source_directory / "phoenix_live.db"
    backup = backup_directory / "phoenix_live_verified.db"
    restored = clean_install_data / "phoenix_backtest_h4.db"
    _create_installation_source(source)

    assert backup_database(source, backup) == backup.resolve()
    assert restore_database(backup, restored) == restored.resolve()
    monkeypatch.setattr(data_service, "DATABASES", {"BACKTEST": restored})

    data = data_service.load_dashboard_data("BACKTEST", initial_capital=1000)

    assert data["total"] == 1
    assert data["net_profit"] == 18.75
    assert data["equity"] == 1018.75
    assert data["universe"] == ["EURUSD"]
    assert data["period"] == "2026-01-01T12:00:00 - 2026-01-01T12:00:00"
    with closing(sqlite3.connect(restored)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


@pytest.mark.skipif(os.name != "nt", reason="Lifecycle staging specifico Windows")
def test_backup_restore_then_dashboard_launcher_staging(tmp_path):
    target = tmp_path / "candidate"
    backups = tmp_path / "backups"
    target.mkdir()
    backups.mkdir()
    project_root = Path(__file__).resolve().parents[1]
    _copy_dashboard_candidate(project_root, target)
    assert not list(target.rglob("mt5_credentials.py*"))
    source = tmp_path / "source.sqlite"
    backup = backups / "source.sqlite.bak"
    restored = target / "phoenix_backtest_h4.db"
    _create_installation_source(source)

    assert backup_database(source, backup) == backup.resolve()
    assert restore_database(backup, restored) == restored.resolve()
    with closing(sqlite3.connect(restored)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    launcher = target / "run_dashboard.py"
    process = subprocess.Popen(
        [sys.executable, str(launcher), "--port", str(port)],
        cwd=target,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        deadline = time.monotonic() + 20
        status = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail("Launcher candidato terminato prima dell'health check")
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}", timeout=1
                ) as response:
                    status = response.status
                    break
            except OSError:
                time.sleep(0.2)
        assert status == 200

        process.send_signal(signal.CTRL_BREAK_EVENT)
        assert process.wait(timeout=15) == 0
        output = process.stdout.read()
        assert "Stopping..." in output
        assert "ModuleNotFoundError" not in output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
