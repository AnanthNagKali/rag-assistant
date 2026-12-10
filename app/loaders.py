"""Turn uploaded files (PDF, Word, text, Markdown) into plain text."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import docx
from pypdf import PdfReader
from pypdf.errors import PdfReadError

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


class DocumentError(ValueError):
    """The file can't be used (wrong type, unreadable, or has no text)."""


@dataclass
class Section:
    """A piece of a document. PDFs give one section per page so answers can cite pages."""

    text: str
    page: int | None = None


def load_document(filename: str, data: bytes) -> list[Section]:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise DocumentError(f"Unsupported file type '{extension or 'none'}'. Use one of: {allowed}")

    if extension == ".pdf":
        sections = _load_pdf(data)
    elif extension == ".docx":
        sections = _load_docx(data)
    else:
        sections = _load_text(data)

    if not sections:
        raise DocumentError(
            f"No readable text found in '{filename}'. Scanned PDFs (images of text) need OCR first."
        )
    return sections


def _load_pdf(data: bytes) -> list[Section]:
    try:
        reader = PdfReader(io.BytesIO(data))
        sections = []
        for page_number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                sections.append(Section(text=text, page=page_number))
        return sections
    except (PdfReadError, ValueError, KeyError) as exc:
        raise DocumentError(f"Could not read PDF: {exc}") from exc


def _load_docx(data: bytes) -> list[Section]:
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises several unrelated error types
        raise DocumentError(f"Could not read Word file: {exc}") from exc

    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return [Section(text="\n".join(parts))] if parts else []


def _load_text(data: bytes) -> list[Section]:
    text = data.decode("utf-8-sig", errors="replace")
    return [Section(text=text)] if text.strip() else []
