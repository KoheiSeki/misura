from decimal import Decimal
from types import SimpleNamespace

import pytest
from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError
from pydantic import SecretStr

from misura.ai.classification import CallUsage, Classification, ClassificationTimeoutError
from misura.ai.llm_classifier import (
    CompletionResult,
    LlmCaptureClassifier,
    SdkClassificationClient,
)

_QUESTION_VERSION = "capture-classify-v1"


class _Timeout(APITimeoutError):
    def __init__(self) -> None:
        Exception.__init__(self, "timeout")


class _Connection(APIConnectionError):
    def __init__(self) -> None:
        Exception.__init__(self, "connection")


class _RateLimit(RateLimitError):
    def __init__(self) -> None:
        Exception.__init__(self, "rate limit")


class _ServerError(InternalServerError):
    def __init__(self) -> None:
        Exception.__init__(self, "server error")


class _FakeModelClient:
    """決まった応答を返す client。受け取った本文を残す。"""

    def __init__(self, result: CompletionResult | Exception) -> None:
        self._result = result
        self.texts: list[str] = []

    async def complete_json(self, *, text: str) -> CompletionResult:
        self.texts.append(text)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class _FakeAsyncOpenAI:
    """AsyncOpenAI の代わり。作ったときの引数と、create の引数を残す。"""

    def __init__(
        self,
        *,
        content: str | None = None,
        usage: object | None = None,
        error: Exception | None = None,
    ) -> None:
        self._content = content
        self._usage = usage
        self._error = error
        self.init_kwargs: dict[str, object] = {}
        self.create_kwargs: dict[str, object] = {}

    def __call__(self, **kwargs: object) -> _FakeAsyncOpenAI:
        self.init_kwargs = kwargs
        return self

    @property
    def chat(self) -> _FakeAsyncOpenAI:
        return self

    @property
    def completions(self) -> _FakeAsyncOpenAI:
        return self

    async def create(self, **kwargs: object) -> object:
        self.create_kwargs = kwargs
        if self._error is not None:
            raise self._error
        message = SimpleNamespace(content=self._content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=self._usage)


def _settings(*, api_key: str = "secret-key", base_url: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        open_ai_api_key=SecretStr(api_key),
        open_ai_base_url=base_url,
        open_ai_model="settings-model",
        open_ai_timeout_seconds=12.5,
    )


def _patch_sdk(monkeypatch: pytest.MonkeyPatch, fake: _FakeAsyncOpenAI, **settings: str) -> None:
    monkeypatch.setattr("misura.ai.llm_classifier.AsyncOpenAI", fake)
    monkeypatch.setattr("misura.ai.llm_classifier.get_settings", lambda: _settings(**settings))


def _completion(
    content: str, *, input_tokens: int | None = 120, output_tokens: int | None = 15
) -> CompletionResult:
    return CompletionResult(content=content, input_tokens=input_tokens, output_tokens=output_tokens)


async def test_reads_a_valid_json_output() -> None:
    client = _FakeModelClient(
        _completion('{"category":"shopping","confidence":0.82,"urgency":0.3}')
    )

    result = await LlmCaptureClassifier(client).classify_capture(
        "牛乳を買う", question_version=_QUESTION_VERSION
    )

    assert client.texts == ["牛乳を買う"]
    assert result == Classification(
        category="shopping",
        confidence=Decimal("0.82"),
        urgency_score=0.3,
        question_version=_QUESTION_VERSION,
        usage=CallUsage(input_tokens=120, output_tokens=15),
    )


async def test_keeps_a_category_outside_the_allowed_list_as_it_is() -> None:
    # 許可されていない category を直すのは、本番と同じ normalize_classification の役目。
    # 分類器が直してしまうと、評価で invalid output として数えられない
    client = _FakeModelClient(_completion('{"category":"learning","confidence":0.7,"urgency":0}'))

    result = await LlmCaptureClassifier(client).classify_capture(
        "英単語を覚える", question_version=_QUESTION_VERSION
    )

    assert result.category == "learning"
    assert result.confidence == Decimal("0.7")


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        '{"category":"shopping"}',
        '{"category":"shopping","confidence":1.5,"urgency":0.2}',
        '{"category":"shopping","confidence":0.8,"urgency":-0.1}',
        '{"category":1,"confidence":0.8,"urgency":0.2}',
        "",
    ],
    ids=["not_json", "missing_fields", "confidence_over_1", "negative_urgency", "number", "empty"],
)
async def test_invalid_output_becomes_unknown_and_keeps_the_usage(content: str) -> None:
    client = _FakeModelClient(_completion(content))

    result = await LlmCaptureClassifier(client).classify_capture(
        "牛乳を買う", question_version=_QUESTION_VERSION
    )

    assert result.category == "unknown"
    assert result.confidence == Decimal("0")
    assert result.urgency_score == 0.0
    assert result.question_version == _QUESTION_VERSION
    # 読めない出力でも、トークンは使っている
    assert result.usage == CallUsage(input_tokens=120, output_tokens=15)


async def test_ignores_extra_fields_in_the_output() -> None:
    client = _FakeModelClient(
        _completion('{"category":"note","confidence":0.6,"urgency":0.1,"reason":"保管する情報"}')
    )

    result = await LlmCaptureClassifier(client).classify_capture(
        "記事を後で読む", question_version=_QUESTION_VERSION
    )

    assert result.category == "note"


async def test_records_tokens() -> None:
    client = _FakeModelClient(
        _completion('{"category":"chat","confidence":0.9,"urgency":0}', input_tokens=120)
    )

    result = await LlmCaptureClassifier(client).classify_capture(
        "いい天気", question_version=_QUESTION_VERSION
    )

    assert result.usage == CallUsage(input_tokens=120, output_tokens=15)


async def test_missing_usage_from_a_local_server_does_not_crash() -> None:
    client = _FakeModelClient(
        _completion(
            '{"category":"expense","confidence":0.75,"urgency":0.2}',
            input_tokens=None,
            output_tokens=None,
        )
    )

    result = await LlmCaptureClassifier(client).classify_capture(
        "ランチ 1200 円", question_version=_QUESTION_VERSION
    )

    assert result.category == "expense"
    # 報告されないトークン数は、0 にせず None のまま残す
    assert result.usage == CallUsage(input_tokens=None, output_tokens=None)


async def test_reraises_a_classification_timeout() -> None:
    client = _FakeModelClient(ClassificationTimeoutError())

    with pytest.raises(ClassificationTimeoutError):
        await LlmCaptureClassifier(client).classify_capture(
            "牛乳を買う", question_version=_QUESTION_VERSION
        )


@pytest.mark.parametrize(
    "error",
    [_Timeout(), _Connection(), _RateLimit(), _ServerError()],
    ids=["timeout", "connection", "rate_limit", "server_error"],
)
async def test_provider_failures_become_classification_timeout(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _patch_sdk(monkeypatch, _FakeAsyncOpenAI(error=error))

    with pytest.raises(ClassificationTimeoutError):
        await SdkClassificationClient().complete_json(text="牛乳を買う")


async def test_sdk_client_does_not_map_non_transient_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_sdk(monkeypatch, _FakeAsyncOpenAI(error=RuntimeError("bad request")))

    with pytest.raises(RuntimeError, match="bad request"):
        await SdkClassificationClient().complete_json(text="牛乳を買う")


async def test_sdk_client_sends_temperature_zero_and_json_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeAsyncOpenAI(content="{}")
    _patch_sdk(monkeypatch, fake)

    await SdkClassificationClient(model="given-model").complete_json(text="牛乳を買う")

    assert fake.create_kwargs["temperature"] == 0
    assert fake.create_kwargs["response_format"] == {"type": "json_object"}
    assert fake.create_kwargs["model"] == "given-model"
    messages = list(fake.create_kwargs["messages"])  # type: ignore[call-overload]
    assert [message["role"] for message in messages] == ["system", "user"]
    # json_object モードは、プロンプトに JSON の語が無いと API が拒否する
    assert "JSON" in str(messages[0]["content"])
    assert messages[1]["content"] == "牛乳を買う"
    assert fake.init_kwargs["max_retries"] == 0
    assert fake.init_kwargs["timeout"] == 12.5


async def test_sdk_client_falls_back_to_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeAsyncOpenAI(content="{}")
    _patch_sdk(monkeypatch, fake, base_url="https://api.example.com/v1")

    await SdkClassificationClient().complete_json(text="牛乳を買う")

    assert fake.create_kwargs["model"] == "settings-model"
    assert fake.init_kwargs["base_url"] == "https://api.example.com/v1"
    assert fake.init_kwargs["api_key"] == "secret-key"


async def test_sdk_client_prefers_the_given_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeAsyncOpenAI(content="{}")
    _patch_sdk(monkeypatch, fake, base_url="https://api.example.com/v1")

    await SdkClassificationClient(base_url="http://localhost:8080/v1").complete_json(text="x")

    assert fake.init_kwargs["base_url"] == "http://localhost:8080/v1"


async def test_sdk_client_sends_a_placeholder_key_to_a_local_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 手元のサーバーはキーを見ない。空のキーをそのまま SDK に渡さず、決まった文字列にする
    fake = _FakeAsyncOpenAI(content="{}")
    _patch_sdk(monkeypatch, fake, api_key="")

    await SdkClassificationClient(base_url="http://localhost:8080/v1").complete_json(text="x")

    assert fake.init_kwargs["api_key"] == "local"


async def test_sdk_client_returns_the_content_and_the_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeAsyncOpenAI(
        content='{"category":"chat"}',
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=15),
    )
    _patch_sdk(monkeypatch, fake)

    result = await SdkClassificationClient().complete_json(text="x")

    assert result == CompletionResult(
        content='{"category":"chat"}', input_tokens=120, output_tokens=15
    )


async def test_sdk_client_returns_none_tokens_without_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeAsyncOpenAI(content=None, usage=None)
    _patch_sdk(monkeypatch, fake)

    result = await SdkClassificationClient().complete_json(text="x")

    # 本文が無いときは空の文字列。読めない出力として、分類器が unknown にする
    assert result == CompletionResult(content="", input_tokens=None, output_tokens=None)
