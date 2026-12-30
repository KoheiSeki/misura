from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import uuid4, uuid7

import pytest

from misura.ai.classification import Classification
from misura.ai.embedding import Embedding
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.scenario_details import ScenarioDetails
from misura.modules.captures.analysis import CaptureAnalyzer, CaptureProcessingInput
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
)
from misura.modules.captures.conversation import (
    ConversationTurn,
    build_conversation_text,
    build_scenario_details_text,
)
from misura.modules.captures.policies import SCENARIO_DETAILS_QUESTIONS

_RAW = "牛乳"
# 2026-12-28(月)09:00 JST
_AT = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
_QUESTION = "牛乳を、買い物のリストに入れますか。"


class _Classifier:
    def __init__(self, *, category: str = "note", confidence: str = "0.5") -> None:
        self.category = category
        self.confidence = Decimal(confidence)
        self.texts: list[str] = []

    async def classify_capture(self, text: str, *, question_version: str) -> Classification:
        self.texts.append(text)
        return Classification(
            category=self.category,
            confidence=self.confidence,
            urgency_score=0.5,
            question_version=question_version,
        )


class _Generator:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def generate_clarification(self, text: str, *, category: str) -> str:
        del category
        self.texts.append(text)
        return "どの店で買いますか。"


class _Embedder:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self._inner = FakeTextEmbedder()

    async def embed_text(self, text: str) -> Embedding:
        self.texts.append(text)
        return await self._inner.embed_text(text)


class _Extractor:
    def __init__(self, details: ScenarioDetails | None = None) -> None:
        self._details = details or ScenarioDetails()
        self.calls: list[tuple[str, str]] = []

    async def extract(self, text: str, *, category: str) -> ScenarioDetails:
        self.calls.append((text, category))
        return self._details


def _turn(role: str, body: str) -> ConversationTurn:
    return ConversationTurn(role=role, body=body, created_at=_AT)


def _conversation(questions: int) -> tuple[ConversationTurn, ...]:
    turns: list[ConversationTurn] = []
    for number in range(1, questions + 1):
        turns.append(_turn(CAPTURE_MESSAGE_ROLE_ASSISTANT, f"{_QUESTION}{number}"))
        turns.append(_turn(CAPTURE_MESSAGE_ROLE_USER, f"返信{number}"))
    return tuple(turns)


def _input(conversation: tuple[ConversationTurn, ...] = ()) -> CaptureProcessingInput:
    return CaptureProcessingInput(
        capture_id=uuid7(),
        user_id=uuid4(),
        raw_text=_RAW,
        processing_generation=2,
        timezone="Asia/Tokyo",
        has_same_content_embedding=False,
        created_at=_AT,
        conversation=conversation,
    )


def _analyzer(
    classifier: _Classifier,
    generator: _Generator,
    embedder: _Embedder,
    extractor: _Extractor | None = None,
) -> CaptureAnalyzer:
    return CaptureAnalyzer(
        classifier=classifier,
        generator=generator,
        embedder=embedder,
        extractor=extractor or _Extractor(),
    )


def test_the_input_has_no_conversation_by_default() -> None:
    plain = CaptureProcessingInput(
        capture_id=uuid7(),
        user_id=uuid4(),
        raw_text=_RAW,
        processing_generation=1,
        timezone="Asia/Tokyo",
        has_same_content_embedding=False,
        created_at=_AT,
    )

    assert plain.conversation == ()


@pytest.mark.asyncio
async def test_without_a_conversation_the_raw_text_goes_to_the_ai_unchanged() -> None:
    classifier, generator, embedder = _Classifier(), _Generator(), _Embedder()

    await _analyzer(classifier, generator, embedder).analyze(_input())

    assert classifier.texts == [_RAW]
    assert generator.texts == [_RAW]


@pytest.mark.asyncio
async def test_with_a_conversation_the_classifier_and_the_generator_read_the_whole_thread() -> None:
    conversation = _conversation(1)
    classifier, generator, embedder = _Classifier(), _Generator(), _Embedder()

    await _analyzer(classifier, generator, embedder).analyze(_input(conversation))

    expected = build_conversation_text(_RAW, conversation)
    assert classifier.texts == [expected]
    assert generator.texts == [expected]


@pytest.mark.asyncio
async def test_the_embedding_is_made_from_the_raw_text_only() -> None:
    classifier, generator, embedder = _Classifier(), _Generator(), _Embedder()

    await _analyzer(classifier, generator, embedder).analyze(_input(_conversation(1)))

    assert embedder.texts == [_RAW]


@pytest.mark.asyncio
async def test_a_confident_answer_settles_the_route_and_asks_nothing() -> None:
    classifier = _Classifier(category="shopping", confidence="0.9")
    generator = _Generator()

    analysis = await _analyzer(classifier, generator, _Embedder()).analyze(_input(_conversation(1)))

    assert analysis.route == "shopping"
    assert analysis.clarification_text is None
    assert generator.texts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("questions", [1, 2])
async def test_an_unsure_answer_asks_again_while_under_the_limit(questions: int) -> None:
    generator = _Generator()

    analysis = await _analyzer(_Classifier(), generator, _Embedder()).analyze(
        _input(_conversation(questions))
    )

    assert analysis.route == "clarify"
    assert analysis.clarification_text == "どの店で買いますか。"
    assert len(generator.texts) == 1


@pytest.mark.asyncio
async def test_after_the_third_question_it_stays_unsure_and_asks_nothing_more() -> None:
    generator = _Generator()

    analysis = await _analyzer(_Classifier(), generator, _Embedder()).analyze(
        _input(_conversation(3))
    )

    assert analysis.route == "clarify"
    assert analysis.clarification_text is None
    assert generator.texts == []


@pytest.mark.asyncio
async def test_the_due_of_a_reminder_is_read_from_the_dated_thread() -> None:
    conversation = _conversation(1)
    extractor = _Extractor(ScenarioDetails(due_date=date(2027, 1, 1), due_time=time(10, 0)))
    classifier = _Classifier(category="reminder", confidence="0.9")

    analysis = await _analyzer(classifier, _Generator(), _Embedder(), extractor).analyze(
        _input(conversation)
    )

    text = build_scenario_details_text(_RAW, conversation, created_at=_AT, timezone="Asia/Tokyo")
    assert extractor.calls == [(text, "reminder")]
    assert analysis.scenario is not None
    assert analysis.scenario.due_at == datetime(2027, 1, 1, 1, 0, tzinfo=UTC)
    assert analysis.scenario.title == _RAW


@pytest.mark.asyncio
async def test_the_amount_of_an_expense_is_read() -> None:
    extractor = _Extractor(ScenarioDetails(amount=1800))
    classifier = _Classifier(category="expense", confidence="0.9")

    analysis = await _analyzer(classifier, _Generator(), _Embedder(), extractor).analyze(_input())

    assert [category for _, category in extractor.calls] == ["expense"]
    assert analysis.scenario is not None
    assert analysis.scenario.amount == 1800


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category", "confidence"),
    [("shopping", "0.9"), ("note", "0.9"), ("chat", "0.9"), ("reminder", "0.5")],
)
async def test_the_details_are_not_read_when_they_are_not_used(
    category: str, confidence: str
) -> None:
    extractor = _Extractor()
    classifier = _Classifier(category=category, confidence=confidence)

    await _analyzer(classifier, _Generator(), _Embedder(), extractor).analyze(_input())

    assert extractor.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["reminder", "expense"])
@pytest.mark.parametrize("questions", [0, 2])
async def test_a_missing_value_is_asked_before_the_scenario_is_made(
    category: str, questions: int
) -> None:
    generator = _Generator()
    classifier = _Classifier(category=category, confidence="0.9")
    extractor = _Extractor(ScenarioDetails(should_ask=True))

    analysis = await _analyzer(classifier, generator, _Embedder(), extractor).analyze(
        _input(_conversation(questions))
    )

    assert analysis.category == category
    assert analysis.route == "clarify"
    assert analysis.clarification_text == SCENARIO_DETAILS_QUESTIONS[category]
    assert analysis.scenario is None
    assert generator.texts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["reminder", "expense"])
async def test_after_the_third_question_the_scenario_is_made_without_the_value(
    category: str,
) -> None:
    classifier = _Classifier(category=category, confidence="0.9")
    extractor = _Extractor(ScenarioDetails(should_ask=True))

    analysis = await _analyzer(classifier, _Generator(), _Embedder(), extractor).analyze(
        _input(_conversation(3))
    )

    assert analysis.route == category
    assert analysis.clarification_text is None
    assert analysis.scenario is not None
    assert analysis.scenario.due_at is None
    assert analysis.scenario.amount is None


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["reminder", "expense"])
async def test_a_scenario_that_needs_no_value_is_made_without_asking(category: str) -> None:
    classifier = _Classifier(category=category, confidence="0.9")
    extractor = _Extractor(ScenarioDetails(should_ask=False))

    analysis = await _analyzer(classifier, _Generator(), _Embedder(), extractor).analyze(_input())

    assert analysis.route == category
    assert analysis.clarification_text is None
    assert analysis.scenario is not None
    assert analysis.scenario.due_at is None


@pytest.mark.asyncio
async def test_a_note_is_not_asked_for_an_amount() -> None:
    extractor = _Extractor(ScenarioDetails(should_ask=True))
    classifier = _Classifier(category="note", confidence="0.9")

    analysis = await _analyzer(classifier, _Generator(), _Embedder(), extractor).analyze(_input())

    assert analysis.route == "note"
    assert analysis.clarification_text is None
    assert extractor.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", ["reminder", "expense"])
@pytest.mark.parametrize("unsure", ["reminder", "expense", "chat"])
async def test_an_unsure_reply_to_a_details_question_keeps_the_asked_category(
    asked: str, unsure: str
) -> None:
    generator = _Generator()
    classifier = _Classifier(category=unsure, confidence="0.47")
    extractor = _Extractor(ScenarioDetails(should_ask=False))
    conversation = (
        _turn(CAPTURE_MESSAGE_ROLE_ASSISTANT, SCENARIO_DETAILS_QUESTIONS[asked]),
        _turn(CAPTURE_MESSAGE_ROLE_USER, "まだ分からない"),
    )

    analysis = await _analyzer(classifier, generator, _Embedder(), extractor).analyze(
        _input(conversation)
    )

    assert analysis.category == asked
    assert analysis.route == asked
    assert analysis.clarification_text is None
    assert analysis.scenario is not None
    assert [category for _, category in extractor.calls] == [asked]
    assert generator.texts == []


@pytest.mark.asyncio
async def test_a_sure_reply_to_a_details_question_changes_the_category() -> None:
    classifier = _Classifier(category="note", confidence="0.8")
    conversation = (
        _turn(CAPTURE_MESSAGE_ROLE_ASSISTANT, SCENARIO_DETAILS_QUESTIONS["expense"]),
        _turn(CAPTURE_MESSAGE_ROLE_USER, "メモ"),
    )

    analysis = await _analyzer(classifier, _Generator(), _Embedder()).analyze(_input(conversation))

    assert analysis.category == "note"
    assert analysis.route == "note"
    assert analysis.scenario is None


@pytest.mark.asyncio
async def test_only_the_last_question_keeps_the_asked_category() -> None:
    generator = _Generator()
    classifier = _Classifier(category="chat", confidence="0.47")
    conversation = (
        _turn(CAPTURE_MESSAGE_ROLE_ASSISTANT, SCENARIO_DETAILS_QUESTIONS["reminder"]),
        _turn(CAPTURE_MESSAGE_ROLE_USER, "やっぱり違う"),
        _turn(CAPTURE_MESSAGE_ROLE_ASSISTANT, _QUESTION),
        _turn(CAPTURE_MESSAGE_ROLE_USER, "うーん"),
    )

    analysis = await _analyzer(classifier, generator, _Embedder()).analyze(_input(conversation))

    assert analysis.route == "clarify"
    assert len(generator.texts) == 1
