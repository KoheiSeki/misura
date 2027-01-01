"""AI の呼び出しが、決めた項目だけで LangSmith に送られることを確かめる。network は使わない。"""

from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
import test_ai_usage as ai_calls
from fastapi import FastAPI
from langsmith import Client
from pydantic import ValidationError

from misura.ai import tracing
from misura.ai.usage import track_ai_call
from misura.api import main as api_main
from misura.core.config import Settings, get_settings
from misura.core.correlation import bind_correlation
from misura.jobs import main as jobs_main

_TEXT = "金曜の10時に歯医者"
_TRACE_ID = "a" * 32

Configure = Callable[..., list[dict[str, Any]]]


@pytest.fixture
def configure(monkeypatch: pytest.MonkeyPatch) -> Iterator[Configure]:
    """設定を変えて送信を始め、SDK に渡した内容が溜まる list を返す。"""

    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(Client, "create_run", lambda _self, **run: sent.append(run))
    monkeypatch.setattr(tracing, "_client", None)

    def start(**env: str) -> list[dict[str, Any]]:
        for name, value in {"LANGSMITH_API_KEY": "test-key", "RELEASE": "abc1234", **env}.items():
            monkeypatch.setenv(f"MISURA_{name}", value)
        get_settings.cache_clear()
        tracing.configure_ai_tracing()
        return sent

    yield start

    if tracing._client is not None:
        tracing._client.close(timeout=0)
    get_settings.cache_clear()


async def _call_ai(*, error: Exception | None = None) -> None:
    async with track_ai_call(None, operation="clarify", model="test-llm", input_text=_TEXT) as call:
        if error is not None:
            raise error
        call.input_tokens = 200
        call.output_tokens = 30
        call.output_text = "何時ですか"


async def test_a_call_is_sent_without_the_text_by_default(configure: Configure) -> None:
    sent = configure(ENVIRONMENT="production")
    bind_correlation(request_id="request-1", trace_id=_TRACE_ID)

    await _call_ai()

    (run,) = sent
    assert (run["name"], run["run_type"]) == ("clarify", "llm")
    assert run["session_name"] == "misura-production"
    assert run["end_time"] >= run["start_time"]
    assert run.get("error") is None
    metadata = run["extra"]["metadata"]
    assert metadata["ls_model_name"] == "test-llm"
    assert metadata["usage_metadata"] == {"input_tokens": 200, "output_tokens": 30}
    assert metadata["release"] == "abc1234"
    # ログと Sentry のエラーを、同じ ID で引ける
    assert (metadata["requestId"], metadata["traceId"]) == ("request-1", _TRACE_ID)
    assert (run["inputs"], run["outputs"]) == ({}, {})
    assert _TEXT not in str(run)


async def test_the_text_is_sent_when_it_is_turned_on(configure: Configure) -> None:
    sent = configure(ENVIRONMENT="local", LANGSMITH_SEND_CONTENT="true")

    await _call_ai()

    assert sent[0]["inputs"] == {"text": _TEXT}
    assert sent[0]["outputs"] == {"text": "何時ですか"}


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_the_text_cannot_be_turned_on_outside_the_local_environment(environment: str) -> None:
    with pytest.raises(ValidationError, match="MISURA_LANGSMITH_SEND_CONTENT"):
        Settings(environment=environment, langsmith_send_content=True)


async def test_a_failure_is_sent_with_only_the_type_of_the_error(configure: Configure) -> None:
    sent = configure()

    # 提供元の例外の文には、送った本文が入り得る
    with pytest.raises(RuntimeError):
        await _call_ai(error=RuntimeError(f"invalid input: {_TEXT}"))

    assert sent[0]["error"] == "RuntimeError"
    assert _TEXT not in str(sent[0])


async def test_nothing_is_sent_without_an_api_key(configure: Configure) -> None:
    sent = configure(LANGSMITH_API_KEY="")

    await _call_ai()

    assert sent == []


async def test_a_problem_with_the_trace_does_not_stop_the_ai(
    configure: Configure, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("langsmith is broken")

    configure()
    monkeypatch.setattr(Client, "create_run", broken)

    await _call_ai()


@pytest.mark.parametrize(("call", "operation"), ai_calls._LLM_CASES + ai_calls._EMBED_CASES)
async def test_every_openai_call_is_traced(
    configure: Configure, monkeypatch: pytest.MonkeyPatch, call: ai_calls._Call, operation: str
) -> None:
    sent = configure(ENVIRONMENT="local", LANGSMITH_SEND_CONTENT="true")
    ai_calls._use_sdk(monkeypatch, usage=SimpleNamespace(prompt_tokens=200, completion_tokens=30))

    await call(ai_calls._Recorder())

    (run,) = sent
    assert run["name"] == operation
    assert run["inputs"]["text"]
    if operation.startswith("embed_"):
        # ベクトルは、見ても役に立たず、大きいので送らない
        assert (run["run_type"], run["outputs"]) == ("embedding", {"text": None})
    else:
        assert (run["run_type"], run["outputs"]) == ("llm", {"text": "{}"})


@pytest.mark.parametrize(("call", "operation"), ai_calls._LLM_CASES)
async def test_the_traced_text_is_what_the_ai_received(
    configure: Configure, monkeypatch: pytest.MonkeyPatch, call: ai_calls._Call, operation: str
) -> None:
    sent = configure(ENVIRONMENT="local", LANGSMITH_SEND_CONTENT="true")
    ai_calls._use_sdk(monkeypatch)
    requests: list[dict[str, Any]] = []
    complete = ai_calls._FakeOpenAI._complete

    async def capture(self: ai_calls._FakeOpenAI, **kwargs: Any) -> object:
        requests.append(kwargs)
        return await complete(self, **kwargs)

    monkeypatch.setattr(ai_calls._FakeOpenAI, "_complete", capture)

    await call(ai_calls._Recorder())

    (user_message,) = [m for m in requests[0]["messages"] if m["role"] == "user"]
    assert sent[0]["inputs"] == {"text": user_message["content"]}


async def test_a_jev_call_is_traced(configure: Configure, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = configure(ENVIRONMENT="local", LANGSMITH_SEND_CONTENT="true")
    ai_calls._use_sdk(monkeypatch)
    monkeypatch.setattr(
        ai_calls.jev_classifier,
        "AsyncTypeSafeClient",
        lambda **_kwargs: ai_calls._FakeJev(error=None),
    )

    classifier = ai_calls.factory.build_capture_classifier()
    await classifier.classify_capture(_TEXT, question_version="test")

    assert sent[0]["name"] == "classify"
    assert sent[0]["inputs"] == {"text": _TEXT}
    assert sent[0]["outputs"]["text"]


async def test_the_api_and_the_worker_send_the_rest_before_they_stop(
    configure: Configure, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure()
    closed: list[object] = []
    monkeypatch.setattr(Client, "close", lambda self, timeout=None: closed.append(timeout))
    monkeypatch.setattr(api_main, "get_engine", lambda: None)
    monkeypatch.setattr(jobs_main, "get_engine", lambda: None)
    monkeypatch.setattr(jobs_main, "configure_logging", lambda **_kwargs: None)

    async with api_main.lifespan(FastAPI()):
        assert tracing._client is not None
    assert tracing._client is None

    await jobs_main.startup({})
    assert tracing._client is not None
    await jobs_main.shutdown({})
    assert tracing._client is None

    # LangSmith が応答しなくても、終了を待たせ続けない
    assert len(closed) == 2
    assert None not in closed
