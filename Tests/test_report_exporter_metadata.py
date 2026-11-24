from Core.report_exporter import ReportExporter


class RecordingPDF:
    def __init__(self):
        self.calls = []

    def export(self, filename, statistics, metadata=None):
        self.calls.append((filename, statistics, metadata))


def test_export_pdf_forwards_optional_metadata():
    exporter = ReportExporter()
    exporter.pdf = RecordingPDF()
    statistics = {"Net profit": 12.5}
    metadata = {"mode": "DEMO", "limits": "read-only"}

    exporter.export_pdf("report.pdf", statistics, metadata)

    assert exporter.pdf.calls == [("report.pdf", statistics, metadata)]


def test_export_all_forwards_optional_metadata_to_pdf(monkeypatch):
    exporter = ReportExporter()
    exporter.pdf = RecordingPDF()
    monkeypatch.setattr(exporter, "export_txt", lambda *args: None)
    monkeypatch.setattr(exporter, "export_csv", lambda *args: None)
    monkeypatch.setattr(exporter, "export_json", lambda *args: None)
    monkeypatch.setattr(exporter, "export_html", lambda *args: None)
    statistics = {"Net profit": 12.5}
    metadata = {"mode": "DEMO", "limits": "read-only"}

    exporter.export_all("report", statistics, [], metadata)

    assert exporter.pdf.calls == [("report.pdf", statistics, metadata)]


def test_export_pdf_remains_compatible_without_metadata():
    exporter = ReportExporter()
    exporter.pdf = RecordingPDF()
    statistics = {"Net profit": 12.5}

    exporter.export_pdf("report.pdf", statistics)

    assert exporter.pdf.calls == [("report.pdf", statistics, None)]
