"""The RAG pipeline in one place: store -> read -> chunk -> index -> retrieve -> generate."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from app.chunker import Chunk, chunk_sections
from app.config import Settings
from app.llm import ChatClient, LLMError, build_messages, extractive_answer
from app.loaders import DocumentError, load_document
from app.retriever import SearchResult, TfidfRetriever
from app.storage import Storage, safe_filename

log = logging.getLogger(__name__)


@dataclass
class DocumentInfo:
    name: str
    chunks: int


@dataclass
class Source:
    source: str
    page: int | None
    score: float
    text: str


@dataclass
class Answer:
    answer: str
    # "llm" = written by the model, "extractive" = passages shown because no model is set,
    # "fallback" = the model failed so passages are shown, "no_match" = nothing relevant found
    mode: str
    sources: list[Source] = field(default_factory=list)
    warning: str | None = None


class Assistant:
    def __init__(self, settings: Settings, storage: Storage, llm: ChatClient | None) -> None:
        self.settings = settings
        self.storage = storage
        self.llm = llm
        self._retriever = TfidfRetriever()
        self._chunks_by_doc: dict[str, list[Chunk]] = {}
        self._lock = threading.Lock()

    # ---------- documents ----------

    def _parse(self, name: str, data: bytes) -> list[Chunk]:
        sections = load_document(name, data)
        chunks = chunk_sections(
            name, sections, self.settings.chunk_size_words, self.settings.chunk_overlap_words
        )
        if not chunks:
            raise DocumentError(f"No readable text found in '{name}'")
        return chunks

    def _rebuild_index(self) -> None:
        all_chunks = [c for doc in sorted(self._chunks_by_doc) for c in self._chunks_by_doc[doc]]
        self._retriever.build(all_chunks)

    def load_existing(self) -> None:
        """At start-up, re-read every stored file, so uploads survive a restart or redeploy."""
        with self._lock:
            for name in self.storage.list_names():
                try:
                    self._chunks_by_doc[name] = self._parse(name, self.storage.read(name))
                except Exception as exc:  # one bad file must not stop the app from starting
                    log.warning("Skipping %s: %s", name, exc)
            self._rebuild_index()
        log.info(
            "Loaded %d documents (%d chunks) from %s",
            len(self._chunks_by_doc),
            self._retriever.size,
            self.storage.description,
        )

    def add_document(self, filename: str, data: bytes) -> DocumentInfo:
        name = safe_filename(filename)
        chunks = self._parse(name, data)  # parse first, so unreadable files are never stored
        with self._lock:
            self.storage.save(name, data)
            self._chunks_by_doc[name] = chunks
            self._rebuild_index()
        log.info("Indexed %s (%d chunks)", name, len(chunks))
        return DocumentInfo(name=name, chunks=len(chunks))

    def delete_document(self, filename: str) -> bool:
        name = safe_filename(filename)
        with self._lock:
            deleted = self.storage.delete(name)
            if self._chunks_by_doc.pop(name, None) is not None:
                deleted = True
                self._rebuild_index()
        return deleted

    def list_documents(self) -> list[DocumentInfo]:
        return [
            DocumentInfo(name=name, chunks=len(chunks))
            for name, chunks in sorted(self._chunks_by_doc.items())
        ]

    @property
    def chunk_count(self) -> int:
        return self._retriever.size

    # ---------- questions ----------

    def ask(self, question: str, top_k: int | None = None) -> Answer:
        results = self._retriever.search(
            question, top_k=top_k or self.settings.top_k, min_score=self.settings.min_score
        )
        sources = [_to_source(r) for r in results]

        if not results:  # don't spend an API call when there is nothing to ground the answer in
            return Answer(answer=extractive_answer([]), mode="no_match")

        if self.llm is None:
            highlights = self._retriever.best_sentences(question, results)
            return Answer(
                answer=extractive_answer(results, highlights), mode="extractive", sources=sources
            )

        try:
            text = self.llm.complete(build_messages(question, results))
            return Answer(answer=text, mode="llm", sources=sources)
        except LLMError as exc:
            log.warning("LLM call failed, falling back to passages: %s", exc)
            highlights = self._retriever.best_sentences(question, results)
            return Answer(
                answer=extractive_answer(results, highlights),
                mode="fallback",
                sources=sources,
                warning=f"The AI model could not be used ({exc}). Showing passages instead.",
            )


def _to_source(result: SearchResult) -> Source:
    return Source(
        source=result.chunk.source,
        page=result.chunk.page,
        score=round(result.score, 4),
        text=result.chunk.text,
    )
