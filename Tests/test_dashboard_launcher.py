import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest


def test_dashboard_launcher_adds_project_root_to_import_path(tmp_path, monkeypatch):
    from run_dashboard import ensure_project_importable

    project_root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if entry != str(project_root)])
    assert ensure_project_importable(project_root / "Dashboard" / "app.py") == str(project_root)
    assert sys.path[0] == str(project_root)


@pytest.mark.skipif(os.name != "nt", reason="Verifica lifecycle specifica Windows")
def test_dashboard_launcher_stops_cleanly_on_ctrl_break(tmp_path):
    for name, trades in (
        ("phoenix_backtest_h4.db", [("EURUSD", "BUY", 12.5, "CLOSED", "2026-01-01", "2026-01-02")]),
        ("phoenix_paper.db", []),
        ("phoenix_live.db", []),
    ):
        with sqlite3.connect(tmp_path / name) as connection:
            connection.execute(
                "CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, side TEXT, "
                "pnl REAL, status TEXT, open_time TEXT, close_time TEXT)"
            )
            connection.executemany(
                "INSERT INTO trades(symbol,side,pnl,status,open_time,close_time) "
                "VALUES(?,?,?,?,?,?)",
                trades,
            )

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    launcher = Path(__file__).resolve().parents[1] / "run_dashboard.py"
    process = subprocess.Popen(
        [sys.executable, str(launcher), "--port", str(port)],
        cwd=tmp_path,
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
                pytest.fail("Launcher terminato prima del controllo HTTP")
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
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
