import pytest

from app.loaders import DocumentError, load_document


def test_text_file():
    sections = load_document("notes.txt", b"Hello there")
    assert sections[0].text == "Hello there"
    assert sections[0].page is None


def test_markdown_with_byte_order_mark():
    sections = load_document("README.md", "﻿# Title\nBody".encode())
    assert sections[0].text.startswith("# Title")


def test_pdf_keeps_page_numbers(sample_pdf_bytes):
    sections = load_document("sample.pdf", sample_pdf_bytes)
    assert [s.page for s in sections] == [1, 2]
    assert "Quillton" in sections[0].text
    assert "Glimmer Coast" in sections[1].text


def test_docx_reads_paragraphs_and_tables(sample_docx_bytes):
    text = load_document("report.docx", sample_docx_bytes)[0].text
    assert "Party platter sales grew 12 percent" in text
    assert "Region | Ontario" in text


def test_extension_check_is_case_insensitive(sample_pdf_bytes):
    assert load_document("SAMPLE.PDF", sample_pdf_bytes)


def test_unsupported_type():
    with pytest.raises(DocumentError, match="Unsupported file type"):
        load_document("photo.jpg", b"\xff\xd8\xff")


def test_blank_file_has_no_text():
    with pytest.raises(DocumentError, match="No readable text"):
        load_document("empty.txt", b"   \n ")


def test_corrupt_pdf():
    with pytest.raises(DocumentError):
        load_document("broken.pdf", b"this is not really a pdf")


def test_corrupt_docx():
    with pytest.raises(DocumentError, match="Could not read Word file"):
        load_document("broken.docx", b"not a zip file")
