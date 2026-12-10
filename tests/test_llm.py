import pytest
import requests

from app.assistant import Assistant
from app.chunker import Chunk
from app.config import Settings
from app.llm import (
    NOT_FOUND_MESSAGE,
    ChatClient,
    LLMError,
    build_messages,
    extractive_answer,
    make_client,
)
from app.retriever import Highlight, SearchResult
from app.storage import LocalStorage


class FakeResponse:
    def __init__(self, status_code=200, body=None, text="", headers=None):
        self.status_code = status_code
        self._body = body
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeSession:
    """Stands in for requests.Session so tests never call a real API.

    Give it a list of outcomes (responses or exceptions); each call uses the next one,
    and the last one repeats if there are more calls than outcomes.
    """

    def __init__(self, *outcomes, models_response=None):
        self.outcomes = list(outcomes)
        self.calls = []
        self.models_response = models_response  # what GET /models returns
        self.get_calls = []

    def get(self, url, headers, timeout):
        self.get_calls.append({"url": url, "headers": headers})
        if self.models_response is None:
            raise requests.ConnectionError("no /models endpoint")
        return self.models_response

    def post(self, url, json, headers, timeout):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        outcome = self.outcomes[min(len(self.calls), len(self.outcomes)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeSleep:
    """Records how long the client wanted to wait, without actually waiting."""

    def __init__(self):
        self.waits = []

    def __call__(self, seconds):
        self.waits.append(seconds)


def make_test_client(*outcomes, api_key="", max_retries=2, models_response=None):
    session, sleep = FakeSession(*outcomes, models_response=models_response), FakeSleep()
    client = ChatClient(
        "https://example.com/v1/",
        "test-model",
        api_key=api_key,
        session=session,
        max_retries=max_retries,
        sleep=sleep,
    )
    return client, session, sleep


def result(text, source="handbook.pdf", page=3, score=0.5):
    return SearchResult(Chunk(text=text, source=source, page=page, chunk_id=0), score)


def ok_body(content):
    return {"choices": [{"message": {"content": content}}]}


def ok(content="The answer [1]"):
    return FakeResponse(200, body=ok_body(content))


def overloaded():
    return FakeResponse(503, text='{"error": {"message": "high demand"}}')


# ---------- prompt building ----------


def test_build_messages_numbers_passages_and_names_sources():
    messages = build_messages("What is the policy?", [result("Policy text"), result("More")])
    assert messages[0]["role"] == "system"
    assert "[1] (from handbook.pdf, page 3)\nPolicy text" in messages[1]["content"]
    assert "[2]" in messages[1]["content"]
    assert messages[1]["content"].endswith("Question: What is the policy?")


# ---------- the HTTP client ----------


def test_client_sends_openai_style_request():
    client, session, _ = make_test_client(ok("  The answer [1]  "), api_key="secret")

    assert client.complete([{"role": "user", "content": "hi"}]) == "The answer [1]"
    call = session.calls[0]
    assert call["url"] == "https://example.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer secret"
    assert call["json"]["model"] == "test-model"
    assert "temperature" not in call["json"]  # only sent when configured


def test_client_omits_auth_header_without_key():
    client, session, _ = make_test_client(ok())
    client.complete([])
    assert "Authorization" not in session.calls[0]["headers"]


def test_overloaded_model_is_retried_until_it_works():
    client, session, sleep = make_test_client(overloaded(), overloaded(), ok("Done [1]"))

    assert client.complete([]) == "Done [1]"
    assert len(session.calls) == 3
    assert sleep.waits == [2.0, 4.0]  # exponential backoff: 2s, then 4s


def test_gives_up_after_max_retries_with_a_clear_message():
    client, session, sleep = make_test_client(overloaded())

    with pytest.raises(LLMError) as error:
        client.complete([])
    assert len(session.calls) == 3  # first try + 2 retries
    assert "HTTP 503" in str(error.value)
    assert "overloaded" in str(error.value)
    assert "gave up after 3 attempts" in str(error.value)
    assert sleep.waits == [2.0, 4.0]


@pytest.mark.parametrize("header, expected_wait", [("1", 1.0), ("30", 10.0), ("soon", 2.0)])
def test_retry_after_header_is_used_and_capped(header, expected_wait):
    limited = FakeResponse(429, text="slow down", headers={"Retry-After": header})
    client, _, sleep = make_test_client(limited, ok())

    client.complete([])
    assert sleep.waits == [expected_wait]  # "soon" isn't a number, so normal backoff is used


def test_network_blip_is_retried():
    client, session, _ = make_test_client(requests.ConnectionError("reset"), ok())
    assert client.complete([]) == "The answer [1]"
    assert len(session.calls) == 2


@pytest.mark.parametrize(
    "status, hint",
    [(400, "check LLM_MODEL"), (401, "check LLM_API_KEY"), (404, "model not found")],
)
def test_mistakes_in_settings_are_not_retried(status, hint):
    client, session, sleep = make_test_client(FakeResponse(status, text="nope"))

    with pytest.raises(LLMError, match=hint):
        client.complete([])
    assert len(session.calls) == 1  # retrying a wrong key or model name can't help
    assert sleep.waits == []


def test_retired_model_error_lists_models_the_key_can_use():
    models = FakeResponse(
        200,
        body={
            "data": [
                {"id": "openai/gpt-oss-120b"},
                {"id": "whisper-large-v3"},  # speech model: not useful for chat, hidden
                {"id": "openai/gpt-oss-20b"},
                {"id": "models/gemini-3.1-flash-lite"},  # Gemini style: prefix removed
            ]
        },
    )
    retired = FakeResponse(404, text='{"error": {"code": "model_not_found"}}')
    client, session, _ = make_test_client(retired, api_key="secret", models_response=models)

    with pytest.raises(LLMError) as error:
        client.complete([])
    message = str(error.value)
    assert "Models your key can use: gemini-3.1-flash-lite, openai/gpt-oss-120b, " in message
    assert "openai/gpt-oss-20b. Set LLM_MODEL in .env to one of them." in message
    assert "whisper" not in message
    assert session.get_calls[0]["url"] == "https://example.com/v1/models"
    assert session.get_calls[0]["headers"]["Authorization"] == "Bearer secret"


def test_retired_model_error_still_works_when_model_list_is_unavailable():
    client, _, _ = make_test_client(FakeResponse(404, text="gone"))  # GET /models fails
    with pytest.raises(LLMError) as error:
        client.complete([])
    assert "model not found; check LLM_MODEL" in str(error.value)
    assert "Models your key can use" not in str(error.value)


def test_timeout_is_not_retried():
    client, session, _ = make_test_client(requests.Timeout("too slow"))
    with pytest.raises(LLMError, match="longer than"):
        client.complete([])
    assert len(session.calls) == 1


@pytest.mark.parametrize(
    "response",
    [FakeResponse(200, body={"unexpected": True}), FakeResponse(200, body=ok_body("   "))],
)
def test_bad_answers_raise_llm_error(response):
    client, session, _ = make_test_client(response)
    with pytest.raises(LLMError):
        client.complete([])
    assert len(session.calls) == 1


# ---------- settings ----------


def test_make_client_uses_presets_and_overrides():
    assert make_client(Settings(llm_provider="none")) is None

    gemini = make_client(Settings(llm_provider="gemini", llm_api_key="k"))
    assert gemini.url.startswith("https://generativelanguage.googleapis.com/")

    assert make_client(Settings(llm_provider="groq")).model == "openai/gpt-oss-120b"
    groq = make_client(Settings(llm_provider="groq", llm_model="openai/gpt-oss-20b"))
    assert groq.model == "openai/gpt-oss-20b"


def test_custom_provider_needs_url_and_model():
    with pytest.raises(ValueError):
        make_client(Settings(llm_provider="custom"))


# ---------- answers without a model ----------


def test_extractive_answer():
    assert extractive_answer([]) == NOT_FOUND_MESSAGE
    text = extractive_answer([result("first passage"), result("second"), result("third")])
    assert "[1] first passage" in text and "[2] second" in text and "third" not in text


def test_extractive_answer_prefers_highlighted_sentences():
    highlights = [Highlight(passage=2, sentence="The battery lasts 3 years.", score=0.4)]
    text = extractive_answer([result("passage one"), result("passage two")], highlights)
    assert "- The battery lasts 3 years. [2]" in text
    assert "passage one" not in text


# ---------- the assistant using the model ----------


class BrokenLLM:
    def complete(self, messages):
        raise LLMError("quota exceeded")


class EchoLLM:
    def __init__(self):
        self.messages = None

    def complete(self, messages):
        self.messages = messages
        return "15 days [1]"


def make_assistant(tmp_path, llm):
    settings = Settings(data_dir=tmp_path)
    assistant = Assistant(settings, LocalStorage(tmp_path / "uploads"), llm)
    assistant.add_document("policy.txt", b"New employees receive 15 paid vacation days per year.")
    return assistant


def test_assistant_uses_llm_with_retrieved_context(tmp_path):
    llm = EchoLLM()
    answer = make_assistant(tmp_path, llm).ask("How many vacation days?")
    assert answer.mode == "llm"
    assert answer.answer == "15 days [1]"
    assert "15 paid vacation days" in llm.messages[1]["content"]


def test_assistant_falls_back_when_llm_fails(tmp_path):
    answer = make_assistant(tmp_path, BrokenLLM()).ask("How many vacation days?")
    assert answer.mode == "fallback"
    assert "quota exceeded" in answer.warning
    assert "15 paid vacation days" in answer.answer


def test_assistant_skips_llm_when_nothing_matches(tmp_path):
    llm = EchoLLM()
    answer = make_assistant(tmp_path, llm).ask("zebra migration patterns")
    assert answer.mode == "no_match"
    assert llm.messages is None  # no API call wasted
