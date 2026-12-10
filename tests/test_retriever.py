from app.chunker import Chunk
from app.retriever import TfidfRetriever, split_sentences, tokenize


def make_chunks(*texts: str) -> list[Chunk]:
    return [Chunk(text=t, source="doc.txt", page=None, chunk_id=i) for i, t in enumerate(texts)]


def test_most_relevant_chunk_comes_first():
    retriever = TfidfRetriever()
    retriever.build(
        make_chunks(
            "New employees receive 15 paid vacation days per year.",
            "Mileage is reimbursed at 55 cents per kilometre.",
            "Store staff cannot work remotely.",
        )
    )
    results = retriever.search("how many vacation days do I get", top_k=3)

    assert results[0].chunk.text.startswith("New employees receive 15")
    assert results[0].score > 0
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)


def test_tokenize_drops_stop_words_and_stems():
    assert tokenize("The batteries are COVERED for 3 years") == ["batteri", "cover", "year"]


def test_different_word_forms_still_match():
    retriever = TfidfRetriever()
    retriever.build(
        make_chunks(
            "E-bike batteries are covered for 3 years or 800 charge cycles.",
            "Frames carry a lifetime guarantee for the original owner.",
        )
    )
    results = retriever.search("how long does battery coverage last", top_k=1)
    assert results[0].chunk.text.startswith("E-bike batteries")


def test_top_k_limits_results():
    retriever = TfidfRetriever()
    retriever.build(make_chunks("apple pie", "apple juice", "apple tart", "apple cake"))
    assert len(retriever.search("apple", top_k=2)) == 2


def test_min_score_filters_unrelated_chunks():
    retriever = TfidfRetriever()
    retriever.build(make_chunks("bicycle warranty terms", "coffee brewing guide"))
    results = retriever.search("bicycle warranty", top_k=5, min_score=0.01)
    assert [r.chunk.text for r in results] == ["bicycle warranty terms"]


def test_empty_index_and_blank_query():
    retriever = TfidfRetriever()
    assert retriever.search("anything") == []
    retriever.build(make_chunks("some content"))
    assert retriever.search("   ") == []


def test_stop_word_only_documents_do_not_crash():
    retriever = TfidfRetriever()
    retriever.build(make_chunks("the and of", "a an the"))
    assert retriever.size == 2
    assert isinstance(retriever.search("the"), list)


def test_split_sentences_drops_headings_and_fragments():
    text = "## Vacation New hires get 15 days. Ok. After three years it is 20 days!"
    assert split_sentences(text) == [
        "Vacation New hires get 15 days.",
        "After three years it is 20 days!",
    ]


def test_best_sentences_picks_the_matching_sentence():
    retriever = TfidfRetriever()
    retriever.build(
        make_chunks(
            "Stores open at 9 a.m. New employees receive 15 paid vacation days per year. "
            "Schedules are posted on Thursday.",
            "Mileage is reimbursed at 55 cents per kilometre. Meals are covered up to $60.",
        )
    )
    results = retriever.search("vacation days for new employees", top_k=2)
    highlights = retriever.best_sentences("vacation days for new employees", results)

    assert highlights[0].sentence == "New employees receive 15 paid vacation days per year."
    assert highlights[0].passage == 1
    assert all(h.score > 0 for h in highlights)


def test_best_sentences_skips_questions():
    retriever = TfidfRetriever()
    retriever.build(
        make_chunks("How long is the battery warranty? The battery warranty is 3 years.")
    )
    results = retriever.search("battery warranty")
    sentences = [h.sentence for h in retriever.best_sentences("battery warranty", results)]
    assert sentences == ["The battery warranty is 3 years."]


def test_best_sentences_with_nothing_to_score():
    retriever = TfidfRetriever()
    assert retriever.best_sentences("anything", []) == []


def test_rebuilding_with_nothing_clears_the_index():
    retriever = TfidfRetriever()
    retriever.build(make_chunks("hello world"))
    retriever.build([])
    assert retriever.size == 0
    assert retriever.search("hello") == []
