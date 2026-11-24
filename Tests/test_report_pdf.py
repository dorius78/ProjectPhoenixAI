import re

import pytest

from Core.report_pdf import ReportPDF


def assert_pdf_cross_reference_is_valid(pdf_bytes):
    match = re.search(rb"startxref\n(\d+)\n%%EOF", pdf_bytes)
    assert match is not None
    xref_offset = int(match.group(1))
    assert pdf_bytes[xref_offset:xref_offset + 5] == b"xref\n"

    xref_header = re.match(rb"xref\n0 (\d+)\n", pdf_bytes[xref_offset:])
    assert xref_header is not None
    object_count = int(xref_header.group(1))
    entries_start = xref_offset + xref_header.end()
    entries = pdf_bytes[entries_start:].splitlines()[:object_count]
    assert len(entries) == object_count

    for object_number, entry in enumerate(entries[1:], start=1):
        offset = int(entry[:10])
        assert pdf_bytes[offset:].startswith(f"{object_number} 0 obj\n".encode())


def test_export_creates_valid_single_page_pdf(tmp_path):
    output = tmp_path / "performance.pdf"

    result = ReportPDF().export(
        output,
        {"Net profit": 12.5, "Esito": "Più"},
        {
            "mode": "PAPER",
            "period": "2026-Q1",
            "universe": ["EURUSD", "BTCUSD"],
            "limits": {"max_drawdown": 5},
        },
    )

    pdf_bytes = output.read_bytes()
    assert result == str(output)
    assert pdf_bytes.startswith(b"%PDF-1.4\n")
    assert b"/Count 1" in pdf_bytes
    assert b"<50524F4A4543542050484F454E4958204149> Tj" in pdf_bytes
    assert ReportPDF._pdf_text_line("Modalita: PAPER") in pdf_bytes
    assert ReportPDF._pdf_text_line("Periodo: 2026-Q1") in pdf_bytes
    assert ReportPDF._pdf_text_line("Universo: ['EURUSD', 'BTCUSD']") in pdf_bytes
    assert_pdf_cross_reference_is_valid(pdf_bytes)


def test_export_splits_long_reports_across_pages(tmp_path):
    output = tmp_path / "long-report.pdf"
    statistics = {f"metric-{index}": "value " * 12 for index in range(100)}

    ReportPDF().export(output, statistics)

    pdf_bytes = output.read_bytes()
    assert b"/Count 1" not in pdf_bytes
    page_count = re.search(rb"/Count (\d+)", pdf_bytes)
    assert page_count is not None
    assert int(page_count.group(1)) > 1
    assert_pdf_cross_reference_is_valid(pdf_bytes)


def test_report_pagination_keeps_wrapped_metric_together(monkeypatch):
    monkeypatch.setattr(ReportPDF, "LINES_PER_PAGE", 10)
    statistics = {
        "first": "value",
        "boundary": "wrapped value " * 15,
    }

    groups = ReportPDF._report_line_groups(statistics, {})
    pages = ReportPDF._paginate_report(groups)

    assert pages[0][-1] == "first: value"
    assert pages[1] == groups[-1]
    assert pages[1][0].startswith("boundary:")


def test_export_rejects_non_dictionary_statistics(tmp_path):
    with pytest.raises(TypeError, match="statistics deve essere un dizionario"):
        ReportPDF().export(tmp_path / "invalid.pdf", [])

    assert not (tmp_path / "invalid.pdf").exists()


def test_export_marks_unprovided_context_explicitly(tmp_path):
    output = tmp_path / "context.pdf"

    ReportPDF().export(output, {"net_profit": 0})

    pdf_bytes = output.read_bytes()
    assert ReportPDF._pdf_text_line("Modalita: non specificato") in pdf_bytes
    assert ReportPDF._pdf_text_line("Periodo: non specificato") in pdf_bytes
    assert ReportPDF._pdf_text_line("Universo: non specificato") in pdf_bytes
    assert ReportPDF._pdf_text_line("Limiti: non specificato") in pdf_bytes
