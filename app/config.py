"""Application settings.

Every setting comes from an environment variable, so the same Docker image can run
on your laptop, in Jenkins and on EC2 with different configuration and no code changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Ready-made settings for popular LLM providers. All of them speak the OpenAI
# "chat completions" format, so a single small client (app/llm.py) works with every one.
LLM_PRESETS: dict[str, dict[str, str]] = {
    # Google Gemini - free tier, key from https://aistudio.google.com
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-flash-latest",
    },
    # Groq - free tier, key from https://console.groq.com/keys
    # (Groq retired its Llama 3.x models in Aug 2026; gpt-oss-120b is its recommended replacement.)
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
    },
    # Ollama - runs open models on your own computer, no key needed (https://ollama.com)
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.2",
    },
}

VALID_PROVIDERS = {"none", "custom", *LLM_PRESETS}
VALID_STORAGE = {"local", "s3"}


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    return int(value) if value else default


def _env_float(name: str, default: float | None) -> float | None:
    value = _env(name)
    return float(value) if value else default


@dataclass
class Settings:
    # Where uploaded files live when STORAGE_BACKEND=local
    data_dir: Path = Path("data")

    # "local" (a folder) or "s3" (an AWS S3 bucket)
    storage_backend: str = "local"
    s3_bucket: str = ""
    s3_prefix: str = "documents/"
    aws_region: str = ""

    # "none" = no AI model, return the best matching passages instead.
    # "gemini", "groq", "ollama" = use a preset. "custom" = set LLM_BASE_URL yourself.
    llm_provider: str = "none"
    llm_api_key: str = field(default="", repr=False)  # repr=False keeps the key out of logs
    llm_base_url: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = 60
    llm_temperature: float | None = None

    # Retrieval tuning
    chunk_size_words: int = 200
    chunk_overlap_words: int = 40
    top_k: int = 4
    min_score: float = 0.02

    max_upload_mb: int = 10
    app_version: str = "dev"

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.storage_backend = self.storage_backend.lower()
        self.llm_provider = self.llm_provider.lower()
        if self.storage_backend not in VALID_STORAGE:
            raise ValueError(f"STORAGE_BACKEND must be one of {sorted(VALID_STORAGE)}")
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if self.llm_provider not in VALID_PROVIDERS:
            raise ValueError(f"LLM_PROVIDER must be one of {sorted(VALID_PROVIDERS)}")
        if self.chunk_overlap_words >= self.chunk_size_words:
            raise ValueError("CHUNK_OVERLAP_WORDS must be smaller than CHUNK_SIZE_WORDS")

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(_env("DATA_DIR", "data")),
            storage_backend=_env("STORAGE_BACKEND", "local"),
            s3_bucket=_env("S3_BUCKET"),
            s3_prefix=_env("S3_PREFIX", "documents/"),
            aws_region=_env("AWS_REGION") or _env("AWS_DEFAULT_REGION"),
            llm_provider=_env("LLM_PROVIDER", "none"),
            llm_api_key=_env("LLM_API_KEY"),
            llm_base_url=_env("LLM_BASE_URL"),
            llm_model=_env("LLM_MODEL"),
            llm_timeout_seconds=_env_int("LLM_TIMEOUT_SECONDS", 60),
            llm_temperature=_env_float("LLM_TEMPERATURE", None),
            chunk_size_words=_env_int("CHUNK_SIZE_WORDS", 200),
            chunk_overlap_words=_env_int("CHUNK_OVERLAP_WORDS", 40),
            top_k=_env_int("TOP_K", 4),
            min_score=_env_float("MIN_SCORE", 0.02) or 0.0,
            max_upload_mb=_env_int("MAX_UPLOAD_MB", 10),
            app_version=_env("APP_VERSION", "dev"),
        )
