import sqlite3
from contextlib import closing

import pytest

from Dashboard import data_service
from Dashboard.report_service import render_dashboard_report
from Core.report_pdf import ReportPDF


def _create_archive(path):
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                "CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, side TEXT, "
                "pnl REAL, status TEXT, open_time TEXT, close_time TEXT)"
            )
            connection.execute(
                "INSERT INTO trades (symbol, side, pnl, status, open_time, close_time) "
                "VALUES ('EURUSD', 'BUY', 12.5, 'CLOSED', '2026-01-01', '2026-01-02')"
            )


def test_dashboard_report_exports_fixture_archive_context(tmp_path, monkeypatch):
    database = tmp_path / "backtest.sqlite"
    _create_archive(database)
    monkeypatch.setattr(data_service, "DATABASES", {"BACKTEST": database})
    data = data_service.load_dashboard_data("BACKTEST", initial_capital=1000)

    pdf_bytes = render_dashboard_report("BACKTEST", data)

    assert pdf_bytes.startswith(b"%PDF-1.4\n")
    assert ReportPDF._pdf_text_line("Modalita: BACKTEST") in pdf_bytes
    assert ReportPDF._pdf_text_line("Periodo: 2026-01-02 - 2026-01-02") in pdf_bytes
    assert ReportPDF._pdf_text_line("Universo: ['EURUSD']") in pdf_bytes
    assert ReportPDF._pdf_text_line(
        "Limiti: non disponibili nel database storico"
    ) in pdf_bytes
    assert ReportPDF._pdf_text_line(
        "PnL registrato (costi non verificati): 12.5"
    ) in pdf_bytes


@pytest.mark.parametrize("mode", ["LIVE", "DEMO", "UNKNOWN"])
def test_dashboard_report_rejects_non_historical_modes(mode):
    with pytest.raises(ValueError, match="solo gli archivi BACKTEST e PAPER"):
        render_dashboard_report(mode, {"mode": mode})


def test_dashboard_report_rejects_mode_mismatch():
    with pytest.raises(ValueError, match="non coincide"):
        render_dashboard_report("BACKTEST", {"mode": "PAPER"})
