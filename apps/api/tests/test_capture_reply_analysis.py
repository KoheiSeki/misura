from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4, uuid7

import pytest

from misura.ai.classification import Classification
from misura.ai.embedding import Embedding
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.modules.captures.analysis import CaptureAnalyzer, CaptureProcessingInput
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
)
from misura.modules.captures.conversation import ConversationTurn, build_conversation_text

_RAW = "牛乳"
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


def _turn(role: str, body: str) -> ConversationTurn:
    return ConversationTurn(role=role, body=body)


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
        created_at=datetime(2026, 12, 28, 0, 0, tzinfo=UTC),
        conversation=conversation,
    )


def _analyzer(
    classifier: _Classifier, generator: _Generator, embedder: _Embedder
) -> CaptureAnalyzer:
    return CaptureAnalyzer(classifier=classifier, generator=generator, embedder=embedder)


def test_the_input_has_no_conversation_by_default() -> None:
    plain = CaptureProcessingInput(
        capture_id=uuid7(),
        user_id=uuid4(),
        raw_text=_RAW,
        processing_generation=1,
        timezone="Asia/Tokyo",
        has_same_content_embedding=False,
        created_at=datetime(2026, 12, 28, 0, 0, tzinfo=UTC),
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
