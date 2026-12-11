"""Text extraction from uploaded documents (PDF, Word, Excel, plain text).

Extraction is local: no document leaves the machine except as text the model reads in a turn. Scanned PDFs
without a text layer yield no text (OCR is not built); the result says so instead of pretending.
"""

from __future__ import annotations

from pathlib import Path

TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log", ".xml", ".html", ".htm", ".tsv", ".yaml", ".yml"}
DOC_SUFFIXES = {".pdf", ".docx", ".xlsx"}
SUPPORTED = TEXT_SUFFIXES | DOC_SUFFIXES
MAX_CHARS = 400_000


class ExtractionError(Exception):
    pass


def extract_text(path: Path, max_chars: int = MAX_CHARS) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            text = _pdf(path, max_chars)
        elif suffix == ".docx":
            text = _docx(path)
        elif suffix == ".xlsx":
            text = _xlsx(path, max_chars)
        elif suffix in TEXT_SUFFIXES:
            text = path.read_bytes()[: max_chars * 4].decode("utf-8", errors="replace")
        else:
            raise ExtractionError(f"unsupported file type {suffix or '(none)'}")
    except ExtractionError:
        raise
    except Exception as e:  # corrupt or encrypted files raise many library-specific errors
        raise ExtractionError(f"could not read {path.name}: {type(e).__name__}: {e}") from e
    if len(text) > max_chars:
        text = text[:max_chars] + "\n[truncated]"
    return text


def _pdf(path: Path, max_chars: int) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        raise ExtractionError("the PDF is password-protected")
    parts, total = [], 0
    for i, page in enumerate(reader.pages, start=1):
        t = (page.extract_text() or "").strip()
        parts.append(f"--- page {i} ---\n{t}")
        total += len(t)
        if total > max_chars:
            break
    if total == 0:
        return f"[{len(reader.pages)} page(s), but no text layer: this looks like a scanned PDF. OCR is not built.]"
    return "\n\n".join(parts)


def _docx(path: Path) -> str:
    import docx

    d = docx.Document(str(path))
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    for ti, table in enumerate(d.tables, start=1):
        lines.append(f"--- table {ti} ---")
        for row in table.rows:
            lines.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(lines)


def _xlsx(path: Path, max_chars: int) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    lines, total = [], 0
    try:
        for ws in wb.worksheets:
            lines.append(f"--- sheet {ws.title} ---")
            for row in ws.iter_rows(values_only=True):
                if all(v is None for v in row):
                    continue
                line = " | ".join("" if v is None else str(v) for v in row)
                lines.append(line)
                total += len(line)
                if total > max_chars:
                    return "\n".join(lines)
    finally:
        wb.close()
    return "\n".join(lines)
