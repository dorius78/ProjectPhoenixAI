from Core.performance_analytics import PerformanceAnalytics
from Database.database_manager import DatabaseManager
from Core.report_pdf import ReportPDF


def _closed_trade(trade_id, symbol, opened, closed, pnl):
    return {
        "trade_id": trade_id,
        "symbol": symbol,
        "side": "BUY" if pnl >= 0 else "SELL",
        "entry": 1.1,
        "exit": 1.101 if pnl >= 0 else 1.099,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "pnl": pnl,
        "status": "CLOSED",
        "reason": "fixture",
        "open_time": opened,
        "close_time": closed,
        "duration": 60,
        "result": "WIN" if pnl > 0 else "LOSS",
        "risk_reward": 1.0,
    }


def test_performance_analytics_exports_pdf_with_observed_database_context(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda _prompt: "S")
    database = DatabaseManager(tmp_path / "analytics.sqlite")
    database.save_trade(
        _closed_trade(
            "trade-1", "GBPUSD", "2026-02-01T10:00:00",
            "2026-02-01T11:00:00", 25.0,
        )
    )
    database.save_trade(
        _closed_trade(
            "trade-2", "EURUSD", "2026-01-03T09:00:00",
            "2026-01-03T10:00:00", -10.0,
        )
    )

    analytics = PerformanceAnalytics(database)
    analytics.report()

    pdf_bytes = (tmp_path / "performance_report.pdf").read_bytes()
    assert pdf_bytes.startswith(b"%PDF-1.4\n")
    assert ReportPDF._pdf_text_line(
        "Periodo: 2026-01-03T09:00:00 - 2026-02-01T11:00:00"
    ) in pdf_bytes
    assert ReportPDF._pdf_text_line("Universo: ['EURUSD', 'GBPUSD']") in pdf_bytes
    assert ReportPDF._pdf_text_line(
        "Modalita: non specificato: non memorizzato nei record trade"
    ) in pdf_bytes
    assert ReportPDF._pdf_text_line(
        "Limiti: non disponibili nei record trade"
    ) in pdf_bytes
    assert ReportPDF._pdf_text_line("Gross Profit: 25.0") in pdf_bytes
    assert ReportPDF._pdf_text_line("Gross Loss: 10.0") in pdf_bytes
    assert ReportPDF._pdf_text_line("ROI: 0.15 %") in pdf_bytes
    assert ReportPDF._pdf_text_line("Equity: 10015.0") in pdf_bytes
    assert ReportPDF._pdf_text_line("Max Drawdown: 10.0") in pdf_bytes
    assert analytics.monthly.calculate(database) == {
        "2026-02": 25.0,
        "2026-01": -10.0,
    }

    database.connection.close()
