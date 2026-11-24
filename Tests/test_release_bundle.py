import hashlib
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

from Scripts.build_release_bundle import build_release_bundle


def _write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _minimal_project(root):
    for relative in (
        "AI/main.py",
        "Config/__init__.py",
        "Dashboard/app.py",
        "Core/core.py",
        "Database/database_manager.py",
        "Execution/execution_engine.py",
        "Data/mt5_provider.py",
        "Logs/logger.py",
        "MT5_Bridge/mt5_bridge.py",
        "Position_Manager/__init__.py",
        "run_dashboard.py",
        "run_phoenix_live_demo.py",
        "requirements-release.txt",
        "requirements-dashboard.txt",
        "requirements-mt5.txt",
        "README.md",
    ):
        _write(root, relative, "source\n")
    _write(root, "Config/settings.py", 'VERSION = "0.0.1"\n')
    _write(root, "Config/mt5_credentials.example.py", "example only\n")
    _write(root, "Config/mt5_credentials.py", "must never be included\n")
    _write(root, "Database/phoenix_live.db", "local database\n")
    _write(root, "Logs/phoenix_live.jsonl", "local log\n")
    _write(root, "Execution/mt5_broker.py.old.bak", "backup\n")
    _write(root, "Archive/old.py", "archived source\n")


def test_release_bundle_contains_runtime_and_excludes_local_state(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    _minimal_project(project)
    output = tmp_path / "out" / "phoenix.zip"

    result = build_release_bundle(project, output)

    assert result["version"] == "0.0.1"
    assert result["file_count"] > 0
    assert len(result["archive_sha256"]) == 64
    with zipfile.ZipFile(output) as bundle:
        names = set(bundle.namelist())
        assert "Dashboard/app.py" in names
        assert "Config/settings.py" in names
        assert "Config/mt5_credentials.example.py" in names
        assert "MANIFEST.sha256" in names
        assert not any("mt5_credentials.py" == Path(name).name for name in names)
        assert not any(name.endswith((".db", ".jsonl", ".bak")) for name in names)
        assert "Archive/old.py" not in names

        content = bundle.read("Config/settings.py")
        manifest = bundle.read("MANIFEST.sha256").decode("utf-8")
        expected_hash = hashlib.sha256(content).hexdigest()
        assert f"{expected_hash}  Config/settings.py" in manifest


def test_release_bundle_refuses_overwrite(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    _minimal_project(project)
    output = tmp_path / "phoenix.zip"
    output.write_bytes(b"preserve existing file")

    with pytest.raises(FileExistsError):
        build_release_bundle(project, output)

    assert output.read_bytes() == b"preserve existing file"


def test_release_bundle_is_reproducible_for_unchanged_sources(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    _minimal_project(project)
    first = build_release_bundle(project, tmp_path / "first.zip")
    second = build_release_bundle(project, tmp_path / "second.zip")

    assert first["archive_sha256"] == second["archive_sha256"]


def test_release_bundle_requires_minimum_runtime_files(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    output = tmp_path / "phoenix.zip"
    _write(project, "Config/settings.py", 'VERSION = "0.0.1"\n')

    with pytest.raises(FileNotFoundError, match="Dashboard/app.py"):
        build_release_bundle(project, output)


@pytest.mark.skipif(os.name != "nt", reason="Smoke lifecycle Windows")
def test_real_release_bundle_runs_dashboard_from_extracted_copy(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    bundle_path = tmp_path / "candidate.zip"
    build_release_bundle(project_root, bundle_path)

    with zipfile.ZipFile(bundle_path) as bundle:
        names = set(bundle.namelist())
        assert "Dashboard/app.py" in names
        backtest = bundle.read("Core/backtest_engine.py").decode("utf-8")
        validator = bundle.read("Core/strategy_validator.py").decode("utf-8")
        core = bundle.read("Core/core_system.py").decode("utf-8")
        market_provider = bundle.read("Data/market_provider.py").decode("utf-8")
        assert '"status": "VALIDATED" if all_validated else "NOT_VALIDATED"' in backtest
        assert '"net_pnl": net_pnl' in backtest
        assert "Registro costi non valido o non riconciliato" in validator
        assert "start_utc=None" in core and "use_mt5=False" in core
        assert "start_utc=start_utc" in market_provider
        assert "Config/mt5_credentials.example.py" in names
        settings = bundle.read("Config/settings.py").decode("utf-8")
        assert re.search(r'^MODE\s*=\s*[\"\']DEMO[\"\']', settings, re.MULTILINE)
        assert re.search(
            r"^MT5_DEMO_TRADING_ENABLED\s*=\s*False\b", settings, re.MULTILINE
        )
        expert = bundle.read("MT5/Experts/PhoenixAI_v3_21.mq5").decode("utf-8")
        assert re.search(
            r"^input\s+bool\s+InpEnableTrading\s*=\s*false\s*;",
            expert,
            re.MULTILINE | re.IGNORECASE,
        )
        assert not any(
            Path(name).name.casefold() == "mt5_credentials.py"
            for name in names
        )
        assert not any(
            Path(name).suffix.casefold()
            in {".db", ".sqlite", ".sqlite3", ".bak", ".backup", ".jsonl"}
            for name in names
        )
        bundle.extractall(tmp_path / "extracted")

    for database_name, trades in (
        (
            "phoenix_backtest_h4.db",
            [("EURUSD", "BUY", 12.5, "CLOSED", "2026-01-01", "2026-01-02")],
        ),
        ("phoenix_paper.db", []),
        ("phoenix_live.db", []),
    ):
        with sqlite3.connect(tmp_path / database_name) as connection:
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
    launcher = tmp_path / "extracted" / "run_dashboard.py"
    process = subprocess.Popen(
        [sys.executable, str(launcher), "--port", str(port)],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        deadline = time.monotonic() + 30
        status = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail("Bundle launcher exited before its HTTP health check")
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
        assert "Stopping..." in process.stdout.read()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
