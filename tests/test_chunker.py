import pytest

from app.chunker import chunk_sections, split_text
from app.loaders import Section


def test_short_text_is_one_chunk():
    assert split_text("one two three", chunk_size=10, overlap=2) == ["one two three"]


def test_empty_text_gives_no_chunks():
    assert split_text("   \n  ") == []


def test_chunks_overlap_by_the_requested_number_of_words():
    words = [f"w{i}" for i in range(25)]
    chunks = split_text(" ".join(words), chunk_size=10, overlap=3)

    assert chunks[0].split() == words[0:10]
    assert chunks[1].split()[:3] == words[7:10]  # last 3 words of chunk 1 start chunk 2
    assert chunks[-1].split()[-1] == "w24"  # nothing is lost at the end


def test_no_tiny_duplicate_chunk_at_the_end():
    chunks = split_text(" ".join(f"w{i}" for i in range(10)), chunk_size=10, overlap=3)
    assert len(chunks) == 1


@pytest.mark.parametrize("size, overlap", [(10, 10), (10, 12), (0, 0), (10, -1)])
def test_invalid_sizes_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        split_text("some words here", chunk_size=size, overlap=overlap)


def test_chunk_sections_keeps_source_and_page():
    sections = [Section("alpha beta gamma", page=1), Section("delta epsilon", page=2)]
    chunks = chunk_sections("notes.pdf", sections, chunk_size=50, overlap=5)

    assert [(c.source, c.page, c.chunk_id) for c in chunks] == [
        ("notes.pdf", 1, 0),
        ("notes.pdf", 2, 1),
    ]
