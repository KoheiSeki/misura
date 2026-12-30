import json
from datetime import date, time
from types import SimpleNamespace

import pytest
from openai import APITimeoutError, RateLimitError

from misura.ai.fake_scenario_details import FakeScenarioDetailsExtractor
from misura.ai.llm_scenario_details import LlmScenarioDetailsExtractor, SdkScenarioDetailsClient
from misura.ai.metrics import llm_call_count, reset_llm_call
from misura.ai.scenario_details import ScenarioDetails, ScenarioDetailsProviderError


class _Timeout(APITimeoutError):
    def __init__(self) -> None:
        Exception.__init__(self, "timeout")


class _RateLimit(RateLimitError):
    def __init__(self) -> None:
        Exception.__init__(self, "rate limit")


class _ModelClient:
    def __init__(self, result: str | Exception) -> None:
        self._result = result
        self.calls: list[tuple[str, str]] = []

    async def complete_json(self, *, text: str, category: str) -> str:
        self.calls.append((text, category))
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class _AsyncOpenAI:
    def __init__(self, *, result: str | None = None, error: Exception | None = None) -> None:
        self._result = result
        self._error = error
        self.create_kwargs: dict[str, object] = {}
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kwargs: object) -> object:
        self.create_kwargs = kwargs
        if self._error is not None:
            raise self._error
        message = SimpleNamespace(content=self._result)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _use(monkeypatch: pytest.MonkeyPatch, fake: _AsyncOpenAI) -> None:
    monkeypatch.setattr("misura.ai.llm_scenario_details.AsyncOpenAI", lambda **kwargs: fake)


async def _extract(raw: str, category: str = "reminder") -> ScenarioDetails:
    return await LlmScenarioDetailsExtractor(_ModelClient(raw)).extract("本文", category=category)


@pytest.fixture(autouse=True)
def _reset_llm_calls() -> None:
    reset_llm_call()


@pytest.mark.asyncio
async def test_the_day_and_the_time_are_read_from_the_answer() -> None:
    client = _ModelClient('{"date":"2026-11-13","time":"10:00"}')

    details = await LlmScenarioDetailsExtractor(client).extract("本文", category="reminder")

    assert details == ScenarioDetails(due_date=date(2026, 11, 13), due_time=time(10, 0))
    assert client.calls == [("本文", "reminder")]
    assert llm_call_count() == 1


@pytest.mark.asyncio
async def test_the_amount_is_read_from_the_answer() -> None:
    assert await _extract('{"amount":1800}', "expense") == ScenarioDetails(amount=1800)


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["{}", '{"date":null,"time":null}', '{"amount":null,"note":"x"}'])
async def test_missing_values_are_none(raw: str) -> None:
    assert await _extract(raw) == ScenarioDetails()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not-json",
        "[]",
        '{"date":"2026-02-30","time":"10:00"}',
        '{"date":"金曜","time":"10:00"}',
        '{"date":"2026-11-13","time":"25:00"}',
        json.dumps({"amount": -1}),
        json.dumps({"amount": 1.5}),
        json.dumps({"amount": 2_147_483_648}),
    ],
)
async def test_a_broken_answer_gives_nothing_instead_of_a_part_of_it(raw: str) -> None:
    assert await _extract(raw) == ScenarioDetails()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category", "raw", "should_ask"),
    [
        ("reminder", '{"date":null,"time":null,"status":"missing"}', True),
        ("expense", '{"amount":null,"status":"missing"}', True),
        ("reminder", '{"date":null,"time":null,"status":"undecided"}', False),
        ("expense", '{"amount":null,"status":"undecided"}', False),
        ("reminder", '{"date":null,"time":null,"status":"not_needed"}', False),
        ("reminder", '{"date":"2026-11-13","time":null,"status":"missing"}', False),
        ("expense", '{"amount":0,"status":"missing"}', False),
        ("reminder", '{"date":null,"time":null}', False),
        ("reminder", '{"date":null,"time":null,"status":"other"}', False),
        ("reminder", "not-json", False),
    ],
)
async def test_the_user_is_asked_only_when_a_needed_value_is_missing(
    category: str, raw: str, should_ask: bool
) -> None:
    assert (await _extract(raw, category)).should_ask is should_ask


@pytest.mark.asyncio
async def test_a_failed_call_is_raised_so_that_the_job_retries() -> None:
    client = _ModelClient(ScenarioDetailsProviderError())

    with pytest.raises(ScenarioDetailsProviderError):
        await LlmScenarioDetailsExtractor(client).extract("本文", category="reminder")


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_Timeout(), _RateLimit()], ids=["timeout", "rate_limit"])
async def test_the_client_maps_transient_errors(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _use(monkeypatch, _AsyncOpenAI(error=error))

    with pytest.raises(ScenarioDetailsProviderError):
        await SdkScenarioDetailsClient().complete_json(text="本文", category="reminder")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category", "asked", "not_asked", "statuses"),
    [
        ("reminder", '"date"', '"amount"', ("found", "missing", "undecided", "not_needed")),
        ("expense", '"amount"', '"date"', ("found", "missing", "undecided")),
    ],
)
async def test_the_client_asks_only_for_what_the_category_needs(
    monkeypatch: pytest.MonkeyPatch,
    category: str,
    asked: str,
    not_asked: str,
    statuses: tuple[str, ...],
) -> None:
    fake = _AsyncOpenAI(result="{}")
    _use(monkeypatch, fake)

    assert await SdkScenarioDetailsClient().complete_json(text="本文", category=category) == "{}"

    messages = list(fake.create_kwargs["messages"])  # type: ignore[call-overload]
    system, user = (str(message["content"]) for message in messages)
    assert asked in system
    assert not_asked not in system
    assert "JSON" in system
    assert all(status in system for status in statuses)
    assert user == "本文"
    assert fake.create_kwargs["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_the_fake_reads_nothing() -> None:
    details = await FakeScenarioDetailsExtractor().extract("明日の9時", category="reminder")

    assert details == ScenarioDetails()
