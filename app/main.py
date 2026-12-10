"""Web API + web page. Run with:  uvicorn app.main:app --reload"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import __version__
from app.assistant import Assistant
from app.config import Settings
from app.llm import make_client
from app.loaders import DocumentError
from app.storage import make_storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC_DIR = Path(__file__).parent / "static"


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=10)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    assistant = Assistant(settings, make_storage(settings), make_client(settings))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        assistant.load_existing()
        yield

    app = FastAPI(
        title="Doc Q&A Assistant",
        description="Upload documents and ask questions about them (RAG).",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.assistant = assistant
    max_bytes = settings.max_upload_mb * 1024 * 1024

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    def health() -> dict:
        """Used by Docker, Jenkins and the deploy script to check the app is up."""
        return {
            "status": "ok",
            "version": __version__,
            "build": settings.app_version,
            "documents": len(assistant.list_documents()),
            "chunks": assistant.chunk_count,
            "storage": settings.storage_backend,
            "llm": settings.llm_provider,
        }

    @app.get("/api/documents")
    def list_documents() -> list[dict]:
        return [asdict(doc) for doc in assistant.list_documents()]

    # Plain `def` (not `async def`): FastAPI runs these in a thread pool, so slow PDF
    # parsing or a slow LLM call doesn't freeze the server for everyone else.
    @app.post("/api/documents", status_code=201)
    def upload_document(file: Annotated[UploadFile, File()]) -> dict:
        data = file.file.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB")
        if not data:
            raise HTTPException(400, "File is empty")
        try:
            return asdict(assistant.add_document(file.filename or "", data))
        except DocumentError as exc:
            status = 415 if "Unsupported file type" in str(exc) else 400
            raise HTTPException(status, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/documents/{name}")
    def delete_document(name: str) -> dict:
        try:
            deleted = assistant.delete_document(name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not deleted:
            raise HTTPException(404, f"No document named '{name}'")
        return {"deleted": name}

    @app.post("/api/ask")
    def ask(request: AskRequest) -> dict:
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "Question can't be blank")
        return asdict(assistant.ask(question, request.top_k))

    return app


app = create_app()
