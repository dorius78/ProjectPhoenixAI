from Core.report_service import ReportService


class RecordingReportFactory:
    def __init__(self):
        self.pdf_export = None

    def export_txt(self, filename, lines):
        pass

    def export_csv(self, filename, statistics):
        pass

    def export_json(self, filename, statistics):
        pass

    def export_html(self, filename, statistics):
        pass

    def export_pdf(self, filename, statistics, metadata=None):
        self.pdf_export = (filename, statistics, metadata)


def test_export_all_forwards_report_context_to_pdf(monkeypatch):
    from Core import report_service

    monkeypatch.setattr(report_service, "ReportFactory", RecordingReportFactory)
    service = ReportService()
    statistics = {"Net profit": 12.5}
    metadata = {
        "mode": "PAPER",
        "period": "2026-01-01 - 2026-01-31",
        "universe": ["EURUSD"],
        "limits": "read-only, risk unavailable",
    }

    service.export_all(statistics, prefix="phoenix", metadata=metadata)

    assert service.factory.pdf_export == ("phoenix.pdf", statistics, metadata)
