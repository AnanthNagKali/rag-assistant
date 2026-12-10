"""Split long text into small overlapping chunks.

Why chunk? Retrieval works best on short passages: a question matches a paragraph,
not a whole 40-page PDF. The overlap stops an answer from being cut in half at a
chunk boundary.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.loaders import Section


@dataclass(frozen=True)
class Chunk:
    text: str
    source: str  # file name
    page: int | None  # PDF page number, if known
    chunk_id: int  # position within the file


def split_text(text: str, chunk_size: int = 200, overlap: int = 40) -> list[str]:
    """Split text into chunks of `chunk_size` words, each sharing `overlap` words with the last."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be >= 0 and smaller than chunk_size")

    words = text.split()
    if not words:
        return []

    step = chunk_size - overlap
    chunks = []
    for start in range(0, len(words), step):
        chunks.append(" ".join(words[start : start + chunk_size]))
        if start + chunk_size >= len(words):
            break
    return chunks


def chunk_sections(
    source: str, sections: list[Section], chunk_size: int = 200, overlap: int = 40
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in sections:
        for piece in split_text(section.text, chunk_size, overlap):
            chunks.append(Chunk(text=piece, source=source, page=section.page, chunk_id=len(chunks)))
    return chunks
