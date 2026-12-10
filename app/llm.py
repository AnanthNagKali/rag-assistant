"""Talk to a large language model (LLM) to write the final answer.

Gemini, Groq, Ollama and OpenAI all accept the same "chat completions" request,
so this one small client works with any of them. Only the base URL, key and model change.
"""

from __future__ import annotations

import logging
import textwrap
import time
from collections.abc import Callable

import requests

from app.config import LLM_PRESETS, Settings
from app.retriever import Highlight, SearchResult

log = logging.getLogger(__name__)

NOT_FOUND_MESSAGE = "I couldn't find anything about that in your documents."

SYSTEM_PROMPT = (
    "You answer questions using ONLY the numbered context passages from the user's documents. "
    "If the passages don't contain the answer, reply exactly: "
    f'"{NOT_FOUND_MESSAGE}" '
    "Cite the passages you used with their numbers, like [1] or [2]. "
    "Be concise and don't invent facts."
)

# Temporary problems on the provider's side: worth waiting a moment and trying again.
#   429 = too many requests (rate limit), 500/502/504 = server error, 503 = overloaded
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

# Plain-English hints for the errors beginners hit most, shown in the app's warning.
STATUS_HINTS = {
    400: "the request was rejected; check LLM_MODEL",
    401: "the API key was rejected; check LLM_API_KEY",
    403: "the API key isn't allowed to use this model; check LLM_API_KEY",
    404: "model not found; check LLM_MODEL",
    429: "rate limit or free-tier quota reached; wait a minute",
    500: "the provider had an internal error",
    502: "the provider had a gateway error",
    503: "the model is overloaded right now; try again soon or use a lighter model",
    504: "the provider timed out",
}

MAX_WAIT_SECONDS = 10.0

# Words that mark speech, image, embedding or safety models, which can't answer chat questions.
NON_CHAT_WORDS = ("whisper", "tts", "embed", "guard", "image", "imagen", "veo", "audio", "orpheus")


class LLMError(RuntimeError):
    """The model could not be reached or returned something unexpected."""


class RetryableLLMError(LLMError):
    """A temporary failure (overloaded, rate limited, network blip) that may work if retried."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _label(result: SearchResult) -> str:
    page = f", page {result.chunk.page}" if result.chunk.page else ""
    return f"{result.chunk.source}{page}"


def build_messages(question: str, results: list[SearchResult]) -> list[dict[str, str]]:
    """The 'augmented' part of RAG: put the retrieved passages into the prompt."""
    context = "\n\n".join(
        f"[{number}] (from {_label(result)})\n{result.chunk.text}"
        for number, result in enumerate(results, start=1)
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Context passages:\n\n{context}\n\nQuestion: {question}"},
    ]


def _retry_after_seconds(response) -> float | None:
    """Some providers say how long to wait in a Retry-After header (in seconds)."""
    value = getattr(response, "headers", {}).get("Retry-After")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


class ChatClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: int = 60,
        temperature: float | None = None,
        session: requests.Session | None = None,
        max_retries: int = 2,
        backoff_seconds: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.url = self.base_url + "/chat/completions"
        self.model = model
        self._api_key = api_key
        self.timeout = timeout
        self.temperature = temperature
        self._session = session or requests.Session()
        self.max_retries = max_retries  # extra attempts after the first one
        self.backoff_seconds = backoff_seconds  # wait 2s, then 4s, ... (exponential backoff)
        self._sleep = sleep  # tests pass a fake sleep so they run instantly

    def complete(self, messages: list[dict[str, str]]) -> str:
        """Send the chat request, retrying temporary failures with exponential backoff."""
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload: dict = {"model": self.model, "messages": messages}
        if self.temperature is not None:
            payload["temperature"] = self.temperature

        attempt = 0
        while True:
            try:
                return self._send_once(payload, headers)
            except RetryableLLMError as exc:
                if attempt >= self.max_retries:
                    tries = attempt + 1
                    raise LLMError(f"{exc} (gave up after {tries} attempts)") from exc
                wait = exc.retry_after or self.backoff_seconds * (2**attempt)
                wait = min(wait, MAX_WAIT_SECONDS)
                log.warning("LLM attempt %d failed (%s); retrying in %.0fs", attempt + 1, exc, wait)
                self._sleep(wait)
                attempt += 1

    def _send_once(self, payload: dict, headers: dict[str, str]) -> str:
        try:
            response = self._session.post(
                self.url, json=payload, headers=headers, timeout=self.timeout
            )
        except requests.ConnectionError as exc:
            raise RetryableLLMError(f"Could not reach the model at {self.url}: {exc}") from exc
        except requests.Timeout as exc:
            # Not retried: we already waited the full timeout once.
            raise LLMError(f"The model took longer than {self.timeout}s to answer") from exc
        except requests.RequestException as exc:
            raise LLMError(f"Could not reach the model at {self.url}: {exc}") from exc

        status = response.status_code
        if status != 200:
            hint = STATUS_HINTS.get(status, "unexpected error")
            message = f"Model returned HTTP {status} ({hint}): {response.text[:200]}"
            if status == 404:
                # Providers retire models regularly. Say which ones this key can use instead.
                models = self.available_models()
                if models:
                    message += (
                        f" Models your key can use: {', '.join(models[:10])}."
                        " Set LLM_MODEL in .env to one of them."
                    )
            if status in RETRYABLE_STATUS:
                raise RetryableLLMError(message, retry_after=_retry_after_seconds(response))
            raise LLMError(message)  # e.g. a wrong key or model name: retrying won't help

        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("Model returned an unexpected response format") from exc
        if not content or not content.strip():
            raise LLMError("Model returned an empty answer")
        return content.strip()

    def available_models(self) -> list[str]:
        """Ask the provider which chat models this key can use (the OpenAI-style GET /models).

        Returns an empty list if the provider doesn't support it or the call fails.
        """
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            response = self._session.get(f"{self.base_url}/models", headers=headers, timeout=10)
            if response.status_code != 200:
                return []
            ids = [item["id"] for item in response.json()["data"]]
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            return []
        names = {name.removeprefix("models/") for name in ids if isinstance(name, str)}
        return sorted(n for n in names if not any(word in n.lower() for word in NON_CHAT_WORDS))


def make_client(settings: Settings) -> ChatClient | None:
    """Build a client from settings, or None when LLM_PROVIDER=none."""
    if settings.llm_provider == "none":
        return None
    preset = LLM_PRESETS.get(settings.llm_provider, {})
    base_url = settings.llm_base_url or preset.get("base_url", "")
    model = settings.llm_model or preset.get("model", "")
    if not base_url or not model:
        raise ValueError("LLM_PROVIDER=custom needs both LLM_BASE_URL and LLM_MODEL")
    return ChatClient(
        base_url=base_url,
        model=model,
        api_key=settings.llm_api_key,
        timeout=settings.llm_timeout_seconds,
        temperature=settings.llm_temperature,
    )


def extractive_answer(
    results: list[SearchResult], highlights: list[Highlight] | None = None, max_passages: int = 2
) -> str:
    """Answer without an LLM (no model set, or the model failed).

    Shows the best matching sentences if we have them, otherwise the best passages.
    """
    if not results:
        return NOT_FOUND_MESSAGE
    if highlights:
        lines = ["Most relevant sentences from your documents:", ""]
        lines += [f"- {h.sentence} [{h.passage}]" for h in highlights]
        return "\n".join(lines)
    lines = ["Here are the most relevant passages from your documents:"]
    for number, result in enumerate(results[:max_passages], start=1):
        snippet = textwrap.shorten(result.chunk.text, width=500, placeholder=" ...")
        lines.append(f"\n[{number}] {snippet}")
    return "\n".join(lines)
