"""AI を呼ぶ部品が、呼び出しごとに、使用量を記録係へ渡すことを確かめる。"""

from collections.abc import Awaitable, Callable
from types import SimpleNamespace

import pytest
from openai import APITimeoutError
from pydantic import SecretStr
from typesafe_sdk import TypeSafeAPITimeoutError

from misura.ai import (
    factory,
    jev_classifier,
    llm_clarification,
    llm_review_summary,
    llm_scenario_details,
    provider_embedder,
)
from misura.ai.classification import ClarificationProviderError
from misura.ai.embedding import CAPTURE_EMBED_DIMENSIONS, EmbeddingProviderError
from misura.ai.jev_classifier import JEV_MODEL
from misura.ai.review_summary import ReviewProviderError, WeeklyReviewInput
from misura.ai.scenario_details import ScenarioDetailsProviderError
from misura.ai.usage import AiCall, AiCallRecorder, track_ai_call
from misura.modules.digests.content import WeeklyStats

_REVIEW = WeeklyReviewInput(
    stats=WeeklyStats(captured_count=5, done_count=3, open_count=2, overdue_count=1),
    done_titles=["牛乳を買う"],
)
_SETTINGS = SimpleNamespace(
    jev_api_key=SecretStr("test-key"),
    open_ai_api_key=SecretStr("test-key"),
    open_ai_base_url="",
    open_ai_model="test-llm",
    open_ai_embedding_api_key=SecretStr("test-key"),
    open_ai_embedding_base_url="",
    open_ai_embedding_model="test-embedding",
    open_ai_timeout_seconds=30.0,
)


class _Timeout(APITimeoutError):
    def __init__(self) -> None:
        Exception.__init__(self, "timeout")


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[AiCall] = []

    async def record(self, call: AiCall) -> None:
        self.calls.append(call)


class _FakeOpenAI:
    """チャットと embedding の両方を受ける SDK の代わり。"""

    def __init__(self, *, usage: object | None, error: Exception | None) -> None:
        self._usage = usage
        self._error = error
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._complete))
        self.embeddings = SimpleNamespace(create=self._embed)

    async def __aenter__(self) -> _FakeOpenAI:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def _complete(self, **_kwargs: object) -> object:
        if self._error is not None:
            raise self._error
        message = SimpleNamespace(content="{}")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=self._usage)

    async def _embed(self, **_kwargs: object) -> object:
        if self._error is not None:
            raise self._error
        vector = [0.5] * CAPTURE_EMBED_DIMENSIONS
        return SimpleNamespace(data=[SimpleNamespace(embedding=vector)], usage=self._usage)


class _FakeJev:
    def __init__(self, *, error: Exception | None) -> None:
        self._error = error

    async def __aenter__(self) -> _FakeJev:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def system_one(self, **_kwargs: object) -> object:
        if self._error is not None:
            raise self._error
        return SimpleNamespace(
            choices={}, scores={}, usage=SimpleNamespace(input_tokens=120, output_tokens=12)
        )


def _use_sdk(
    monkeypatch: pytest.MonkeyPatch,
    *,
    usage: object | None = None,
    error: Exception | None = None,
) -> None:
    for module in (llm_clarification, llm_review_summary, llm_scenario_details, provider_embedder):
        monkeypatch.setattr(module, "get_settings", lambda: _SETTINGS)
        monkeypatch.setattr(
            module, "AsyncOpenAI", lambda **_kwargs: _FakeOpenAI(usage=usage, error=error)
        )
    monkeypatch.setattr(factory, "get_settings", lambda: _SETTINGS)
    monkeypatch.setattr(jev_classifier, "get_settings", lambda: _SETTINGS)


async def _clarify(recorder: AiCallRecorder) -> object:
    generator = factory.build_clarification_generator(recorder)
    return await generator.generate_clarification("牛乳", category="shopping")


async def _extract(recorder: AiCallRecorder) -> object:
    extractor = factory.build_scenario_details_extractor(recorder)
    return await extractor.extract("ランチ 1800円", category="expense")


async def _summarize(recorder: AiCallRecorder) -> object:
    return await factory.build_review_summarizer(recorder).summarize_week(_REVIEW)


async def _embed_document(recorder: AiCallRecorder) -> object:
    embedder = factory.build_text_embedder(recorder, operation="embed_document")
    return await embedder.embed_text("牛乳")


async def _embed_query(recorder: AiCallRecorder) -> object:
    embedder = factory.build_text_embedder(recorder, operation="embed_query")
    return await embedder.embed_text("牛乳")


_LLM_CASES = [
    pytest.param(_clarify, "clarify", id="clarify"),
    pytest.param(_extract, "extract_details", id="extract_details"),
    pytest.param(_summarize, "review_summary", id="review_summary"),
]
_EMBED_CASES = [
    pytest.param(_embed_document, "embed_document", id="embed_document"),
    pytest.param(_embed_query, "embed_query", id="embed_query"),
]
_PROVIDER_ERRORS = (
    ClarificationProviderError,
    EmbeddingProviderError,
    ReviewProviderError,
    ScenarioDetailsProviderError,
)
_Call = Callable[[AiCallRecorder], Awaitable[object]]


@pytest.mark.asyncio
@pytest.mark.parametrize(("call", "operation"), _LLM_CASES)
async def test_an_llm_call_is_recorded_with_its_tokens(
    monkeypatch: pytest.MonkeyPatch, call: _Call, operation: str
) -> None:
    _use_sdk(monkeypatch, usage=SimpleNamespace(prompt_tokens=200, completion_tokens=30))
    recorder = _Recorder()

    await call(recorder)

    # 応答の JSON が壊れていても、API は応答したので、成功として残す
    assert [
        (c.operation, c.model, c.outcome, c.input_tokens, c.output_tokens) for c in recorder.calls
    ] == [(operation, "test-llm", "succeeded", 200, 30)]


@pytest.mark.asyncio
@pytest.mark.parametrize(("call", "operation"), _EMBED_CASES)
async def test_an_embedding_call_is_recorded_without_output_tokens(
    monkeypatch: pytest.MonkeyPatch, call: _Call, operation: str
) -> None:
    _use_sdk(monkeypatch, usage=SimpleNamespace(prompt_tokens=8, total_tokens=8))
    recorder = _Recorder()

    await call(recorder)

    assert [
        (c.operation, c.model, c.outcome, c.input_tokens, c.output_tokens) for c in recorder.calls
    ] == [(operation, "test-embedding", "succeeded", 8, None)]


@pytest.mark.asyncio
@pytest.mark.parametrize(("call", "operation"), _LLM_CASES + _EMBED_CASES)
async def test_a_failed_call_is_recorded_and_the_error_goes_on(
    monkeypatch: pytest.MonkeyPatch, call: _Call, operation: str
) -> None:
    _use_sdk(monkeypatch, error=_Timeout())
    recorder = _Recorder()

    # 例外の種類の変換は、今までどおり
    with pytest.raises(_PROVIDER_ERRORS):
        await call(recorder)

    assert [(c.operation, c.outcome, c.input_tokens, c.output_tokens) for c in recorder.calls] == [
        (operation, "failed", None, None)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(("call", "operation"), _LLM_CASES + _EMBED_CASES)
async def test_a_response_without_usage_keeps_the_tokens_unknown(
    monkeypatch: pytest.MonkeyPatch, call: _Call, operation: str
) -> None:
    _use_sdk(monkeypatch, usage=None)
    recorder = _Recorder()

    await call(recorder)

    assert [(c.operation, c.outcome, c.input_tokens, c.output_tokens) for c in recorder.calls] == [
        (operation, "succeeded", None, None)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "outcome", "tokens"),
    [(None, "succeeded", (120, 12)), (TypeSafeAPITimeoutError(1.0), "failed", (None, None))],
    ids=["succeeded", "failed"],
)
async def test_a_jev_call_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None,
    outcome: str,
    tokens: tuple[int | None, int | None],
) -> None:
    _use_sdk(monkeypatch)
    monkeypatch.setattr(
        jev_classifier, "AsyncTypeSafeClient", lambda **_kwargs: _FakeJev(error=error)
    )
    recorder = _Recorder()
    classifier = factory.build_capture_classifier(recorder)

    try:
        await classifier.classify_capture("牛乳", question_version="test")
    except Exception:
        assert error is not None

    assert [
        (c.operation, c.model, c.outcome, c.input_tokens, c.output_tokens) for c in recorder.calls
    ] == [("classify", JEV_MODEL, outcome, *tokens)]


@pytest.mark.asyncio
async def test_a_call_without_a_recorder_only_runs() -> None:
    # 評価は、記録係を渡さずに、同じ部品を使う
    async with track_ai_call(
        None, operation="clarify", model="test-llm", input_text="牛乳"
    ) as call:
        call.input_tokens = 1
