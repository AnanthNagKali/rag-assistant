"""Find the chunks most relevant to a question.

This uses TF-IDF + cosine similarity (scikit-learn):
  * Each chunk is split into words, stop words ("the", "is") are dropped, and every word
    is stemmed so different forms match: "batteries" -> "batteri", "covered" -> "cover".
  * TF-IDF turns every chunk into a vector of word weights. Words that are frequent in
    one chunk but rare across all chunks get high weight ("warranty", "refund").
  * The question is turned into a vector the same way.
  * Cosine similarity scores how closely each chunk's vector points in the same
    direction as the question's. Highest scores = most relevant chunks.

Trade-off: TF-IDF matches keywords, not meaning ("car" won't match "vehicle").
Dense embeddings fix that but need a bigger model or an API. TF-IDF is free, fast,
needs no network and runs comfortably on a 1 GB EC2 free-tier instance.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass

import numpy as np
import snowballstemmer
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from app.chunker import Chunk

_WORD = re.compile(r"\b\w\w+\b")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_MARKDOWN_HEADING = re.compile(r"#+\s*")
_thread_local = threading.local()  # stemmer objects aren't thread-safe, so one per thread


def _stem(words: list[str]) -> list[str]:
    stemmer = getattr(_thread_local, "stemmer", None)
    if stemmer is None:
        stemmer = _thread_local.stemmer = snowballstemmer.stemmer("english")
    return stemmer.stemWords(words)


def tokenize(text: str) -> list[str]:
    """'Batteries are covered for 3 years' -> ['batteri', 'cover', 'year']"""
    return _stem([w for w in _WORD.findall(text.lower()) if w not in ENGLISH_STOP_WORDS])


def tokenize_keep_stop_words(text: str) -> list[str]:
    return _stem(_WORD.findall(text.lower()))


def _make_vectorizer(tokenizer) -> TfidfVectorizer:
    # ngram_range=(1, 2) also scores word pairs, so "frame size" counts as a phrase.
    return TfidfVectorizer(
        tokenizer=tokenizer, token_pattern=None, lowercase=False, ngram_range=(1, 2),
        sublinear_tf=True,
    )  # fmt: skip


@dataclass
class SearchResult:
    chunk: Chunk
    score: float


@dataclass
class Highlight:
    passage: int  # 1-based number of the passage the sentence came from
    sentence: str
    score: float


def split_sentences(text: str) -> list[str]:
    text = _MARKDOWN_HEADING.sub("", text)
    return [s.strip() for s in _SENTENCE_END.split(text) if len(s.split()) >= 3]


class TfidfRetriever:
    def __init__(self) -> None:
        # One tuple, swapped in a single assignment, so a search running in another
        # thread never sees new chunks paired with an old matrix.
        self._state: tuple[list[Chunk], TfidfVectorizer | None, object | None] = ([], None, None)

    @property
    def size(self) -> int:
        return len(self._state[0])

    def build(self, chunks: list[Chunk]) -> None:
        chunks = list(chunks)
        if not chunks:
            self._state = ([], None, None)
            return

        texts = [chunk.text for chunk in chunks]
        vectorizer = _make_vectorizer(tokenize)
        try:
            matrix = vectorizer.fit_transform(texts)
        except ValueError:
            # Every word was a stop word (e.g. a file that only says "the and of").
            # Retry keeping stop words; give up quietly if there is still nothing.
            vectorizer = _make_vectorizer(tokenize_keep_stop_words)
            try:
                matrix = vectorizer.fit_transform(texts)
            except ValueError:
                self._state = (chunks, None, None)
                return
        self._state = (chunks, vectorizer, matrix)

    def search(self, query: str, top_k: int = 4, min_score: float = 0.0) -> list[SearchResult]:
        chunks, vectorizer, matrix = self._state
        if vectorizer is None or matrix is None or not query.strip():
            return []

        query_vector = vectorizer.transform([query])
        # TF-IDF rows are L2-normalised, so the dot product IS the cosine similarity.
        scores = linear_kernel(query_vector, matrix).ravel()
        best_first = np.argsort(scores)[::-1][:top_k]
        return [
            SearchResult(chunk=chunks[i], score=float(scores[i]))
            for i in best_first
            if scores[i] > min_score
        ]

    def best_sentences(
        self, query: str, results: list[SearchResult], max_sentences: int = 3
    ) -> list[Highlight]:
        """Score each sentence of the retrieved passages against the question; keep the best few.

        Used for answers when no LLM is configured, so the reply is a few sentences
        instead of whole passages.
        """
        _, vectorizer, _ = self._state
        if vectorizer is None or not results:
            return []
        candidates = [
            (number, sentence)
            for number, result in enumerate(results, start=1)
            for sentence in split_sentences(result.chunk.text)
            if not sentence.endswith("?")  # FAQ questions match well but answer nothing
        ]
        if not candidates:
            return []
        scores = linear_kernel(
            vectorizer.transform([query]), vectorizer.transform([s for _, s in candidates])
        ).ravel()
        best_first = np.argsort(scores)[::-1][:max_sentences]
        return [
            Highlight(passage=candidates[i][0], sentence=candidates[i][1], score=float(scores[i]))
            for i in best_first
            if scores[i] > 0
        ]
