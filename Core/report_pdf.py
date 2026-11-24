"""Create a dependency-free, standards-compatible PDF performance report."""

from datetime import datetime
from pathlib import Path

from Logs.logger import Logger


class ReportPDF:
    """Export key/value performance statistics to a real PDF document."""

    PAGE_WIDTH = 595
    PAGE_HEIGHT = 842
    LEFT_MARGIN = 48
    TOP_POSITION = 790
    LINE_HEIGHT = 14
    LINES_PER_PAGE = 52
    WRAP_AT = 92

    def __init__(self):
        Logger.success("Report PDF V3 inizializzato.")

    @staticmethod
    def _wrap(text, width):
        words = str(text).split()
        if not words:
            return [""]

        lines = []
        current = ""
        for word in words:
            while len(word) > width:
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:width])
                word = word[width:]

            candidate = f"{current} {word}" if current else word
            if len(candidate) > width:
                lines.append(current)
                current = word
            else:
                current = candidate

        if current:
            lines.append(current)
        return lines

    @classmethod
    def _report_line_groups(cls, statistics, metadata):
        context = {str(key).casefold(): value for key, value in metadata.items()}
        stats_context = {str(key).casefold(): value for key, value in statistics.items()}

        def context_value(*keys):
            for key in keys:
                if key in context and context[key] not in (None, "", [], {}):
                    return context[key]
                if key in stats_context and stats_context[key] not in (None, "", [], {}):
                    return stats_context[key]
            return "non specificato"

        groups = [[
            "PROJECT PHOENIX AI",
            "PERFORMANCE REPORT",
            f"Creato: {datetime.now().astimezone().isoformat(timespec='seconds')}",
            "",
            f"Modalita: {context_value('mode', 'modalita')}",
            f"Periodo: {context_value('period', 'date_range', 'intervallo')}",
            f"Universo: {context_value('universe', 'symbols', 'simboli')}",
            f"Limiti: {context_value('limits', 'risk_limits', 'limiti')}",
            "",
        ]]
        for key, value in statistics.items():
            groups.append(cls._wrap(f"{key}: {value}", cls.WRAP_AT))
        return groups

    @classmethod
    def _report_lines(cls, statistics, metadata):
        return [
            line
            for group in cls._report_line_groups(statistics, metadata)
            for line in group
        ]

    @classmethod
    def _paginate_report(cls, groups):
        pages = [[]]
        for group in groups:
            if len(group) > cls.LINES_PER_PAGE:
                if pages[-1]:
                    pages.append([])
                for start in range(0, len(group), cls.LINES_PER_PAGE):
                    pages.append(group[start:start + cls.LINES_PER_PAGE])
                continue
            if len(pages[-1]) + len(group) > cls.LINES_PER_PAGE:
                pages.append([])
            pages[-1].extend(group)
        return [page for page in pages if page] or [[]]

    @staticmethod
    def _pdf_text_line(text):
        # The built-in Helvetica font uses WinAnsiEncoding. Hex strings avoid
        # PDF literal-string escaping problems for punctuation and backslashes.
        encoded = str(text).encode("cp1252", errors="replace")
        return b"<" + encoded.hex().upper().encode("ascii") + b"> Tj\n"

    @classmethod
    def _page_content(cls, lines):
        content = [
            b"BT\n",
            b"/F1 10 Tf\n",
            f"{cls.LEFT_MARGIN} {cls.TOP_POSITION} Td\n".encode("ascii"),
            f"{cls.LINE_HEIGHT} TL\n".encode("ascii"),
        ]
        for index, line in enumerate(lines):
            if index:
                content.append(b"T*\n")
            content.append(cls._pdf_text_line(line))
        content.append(b"ET\n")
        return b"".join(content)

    @staticmethod
    def _object(number, body):
        return f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"

    @classmethod
    def _document_bytes(cls, statistics, metadata):
        groups = cls._report_line_groups(statistics, metadata)
        pages = cls._paginate_report(groups)

        catalog_id = 1
        pages_id = 2
        font_id = 3
        first_page_id = 4
        objects = {
            catalog_id: b"<< /Type /Catalog /Pages 2 0 R >>",
            pages_id: (
                f"<< /Type /Pages /Kids ["
                f"{' '.join(f'{first_page_id + 2 * i} 0 R' for i in range(len(pages)))}"
                f"] /Count {len(pages)} >>"
            ).encode("ascii"),
            font_id: (
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                b"/Encoding /WinAnsiEncoding >>"
            ),
        }

        for index, page_lines in enumerate(pages):
            page_id = first_page_id + 2 * index
            content_id = page_id + 1
            stream = cls._page_content(page_lines)
            objects[page_id] = (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 {cls.PAGE_WIDTH} {cls.PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
            objects[content_id] = (
                f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                + stream
                + b"endstream"
            )

        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0] * (max(objects) + 1)
        for number in sorted(objects):
            offsets[number] = len(output)
            output.extend(cls._object(number, objects[number]))

        xref_offset = len(output)
        output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
        output.extend(b"0000000000 65535 f \n")
        for offset in offsets[1:]:
            output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        output.extend(
            f"trailer\n<< /Size {len(offsets)} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )
        return bytes(output)

    def render(self, statistics, metadata=None):
        if not isinstance(statistics, dict):
            raise TypeError("statistics deve essere un dizionario.")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise TypeError("metadata deve essere un dizionario.")

        return self._document_bytes(statistics, metadata)

    def export(self, filename, statistics, metadata=None):
        pdf_bytes = self.render(statistics, metadata)

        output_path = Path(filename)
        output_path.write_bytes(pdf_bytes)

        Logger.success(f"Report PDF salvato: {output_path}")
        return str(output_path)
