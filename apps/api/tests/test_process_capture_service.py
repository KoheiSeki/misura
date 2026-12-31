import inspect
from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4, uuid7

import pytest
from embedding_helpers import one_hot
from profile_helpers import FakeProfileRepository, as_profile_repository
from sqlalchemy.ext.asyncio import AsyncSession

from misura.ai.classification import (
    CAPTURE_QUESTION_VERSION,
    CLARIFICATION_FALLBACK_TEXT,
    ClarificationProviderError,
    Classification,
    ClassificationTimeoutError,
)
from misura.ai.embedding import (
    CAPTURE_EMBED_DIMENSIONS,
    CAPTURE_EMBED_VERSION,
    Embedding,
)
from misura.ai.fake_clarification import FakeClarificationGenerator
from misura.ai.fake_classifier import FakeCaptureClassifier
from misura.ai.fake_embedder import CAPTURE_EMBED_FAKE_MODEL, FakeTextEmbedder
from misura.ai.scenario_details import ScenarioDetails
from misura.ai.tokens import tokenize_text
from misura.modules.captures.analysis import (
    CaptureAnalysis,
    CaptureAnalyzer,
    CaptureProcessingInput,
)
from misura.modules.captures.constants import (
    CAPTURE_MESSAGE_ROLE_ASSISTANT,
    CAPTURE_MESSAGE_ROLE_USER,
    CAPTURE_SCENARIO_STATUS_PROPOSED,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_FAILED,
    CAPTURE_STATUS_ON_HOLD,
    CAPTURE_STATUS_PENDING,
    CAPTURE_STATUS_PROCESSING,
    CAPTURE_TERMS_TOKENIZER_VERSION,
)
from misura.modules.captures.conversation import ConversationTurn
from misura.modules.captures.policies import (
    CAPTURE_ROUTE_POLICY_VERSION,
    CAPTURE_SCENARIO_POLICY_VERSION,
    ScenarioProposal,
    propose_capture_scenario,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.captures.search import Tokenizer
from misura.modules.captures.service import CaptureService
from misura.modules.captures.types import (
    Capture,
)

# 2026-11-10 15:00 JST
NOW = datetime(2026, 11, 10, 6, 0, tzinfo=UTC)
_TOMORROW_AT_NINE = ScenarioDetails(due_date=date(2026, 11, 11), due_time=time(9, 0))

# urgency_score が渡されなかったことを、範囲外で保存しない None と区別する
_NOT_PASSED = Decimal("-1")


class FakeProcessCaptureRepository:
    def __init__(
        self,
        capture: Capture | None,
        *,
        allow_start: bool = True,
        fail_processing: bool = False,
        has_embedding: bool = False,
        lose_completion: bool = False,
        conversation: list[ConversationTurn] | None = None,
    ) -> None:
        self.lose_completion = lose_completion
        self.conversation = conversation or []
        self.conversation_lookups: list[UUID] = []
        self.capture = capture
        self.allow_start = allow_start
        self.fail_processing = fail_processing
        self.has_embedding = has_embedding
        self.urgency_scores: list[Decimal | None] = []
        self.transitions: list[tuple[str, str]] = []
        self.classifications: list[dict[str, object]] = []
        self.scenario: ScenarioProposal | None = None
        self.embedding: Embedding | None = None
        self.embedding_lookups: list[tuple[UUID, str]] = []
        self.saved_terms: list[dict[str, object]] = []
        self.holds: list[dict[str, object]] = []

    async def hold_capture(
        self, *, capture_id: UUID, processing_generation: int, until: datetime, outbox_id: UUID
    ) -> bool:
        del outbox_id
        self.holds.append(
            {
                "capture_id": capture_id,
                "processing_generation": processing_generation,
                "until": until,
            }
        )
        return True

    async def save_capture_terms(
        self,
        user_id: UUID,
        *,
        capture_id: UUID,
        tokenizer_version: str,
        term_counts: dict[str, int],
    ) -> bool:
        # 語の表は、完了した行だけを数える(N)。呼ばれた時点の status を残して、完了のあとに
        # 書いたことを、テストで確かめる
        self.saved_terms.append(
            {
                "user_id": user_id,
                "capture_id": capture_id,
                "tokenizer_version": tokenizer_version,
                "term_counts": term_counts,
                "status_at_call": None if self.capture is None else self.capture.status,
            }
        )
        return True

    async def has_same_content_embedding(
        self, user_id: UUID, *, capture_id: UUID, text: str
    ) -> bool:
        del user_id
        self.embedding_lookups.append((capture_id, text))
        return self.has_embedding

    async def get_by_capture_id(self, capture_id: UUID) -> Capture | None:
        if self.capture is None or self.capture.id != capture_id:
            return None
        return self.capture

    async def list_conversation(self, capture_id: UUID) -> list[ConversationTurn]:
        self.conversation_lookups.append(capture_id)
        return self.conversation

    async def update_processing_status(
        self,
        *,
        capture_id: UUID,
        processing_generation: int,
        expected_statuses: Collection[str],
        status: str,
    ) -> bool:
        if CAPTURE_STATUS_PENDING in expected_statuses and not self.allow_start:
            # 別の job に先に取られた状況。取ろうとした遷移だけを残す
            self.transitions.append((CAPTURE_STATUS_PENDING, status))
            return False
        if (
            self.capture is None
            or self.capture.id != capture_id
            or self.capture.processing_generation != processing_generation
            or self.capture.status not in expected_statuses
        ):
            return False
        # 実際に動いた遷移(行の元の状態から、新しい状態へ)だけを残す
        self.transitions.append((self.capture.status, status))
        self.capture = replace(self.capture, status=status)
        return True

    async def complete_capture_classification(
        self,
        *,
        capture_id: UUID,
        processing_generation: int,
        category: str,
        route: str,
        urgency: str,
        confidence: Decimal,
        policy_version: str,
        question_version: str,
        clarification_text: str | None = None,
        urgency_score: Decimal | None = _NOT_PASSED,
        scenario: ScenarioProposal | None = None,
        embedding: Embedding | None = None,
    ) -> Capture | None:
        if self.fail_processing:
            raise RuntimeError("temporary processing failure")
        if self.lose_completion:
            # 別の job が先に世代を進めた、などで、この job の完了が採用されなかった場合
            return None
        if (
            self.capture is None
            or self.capture.id != capture_id
            or self.capture.processing_generation != processing_generation
            or self.capture.status != CAPTURE_STATUS_PROCESSING
        ):
            return None
        self.classifications.append(
            {
                "category": category,
                "route": route,
                "urgency": urgency,
                "confidence": confidence,
                "policy_version": policy_version,
                "question_version": question_version,
                "clarification_text": clarification_text,
            }
        )
        self.capture = replace(
            self.capture,
            status=CAPTURE_STATUS_COMPLETED,
            category=category,
            route=route,
            urgency=urgency,
            confidence=confidence,
            policy_version=policy_version,
            question_version=question_version,
            processed_at=datetime.now(UTC),
            clarification_text=clarification_text,
        )
        self.urgency_scores.append(urgency_score)
        self.scenario = scenario
        self.embedding = embedding
        return self.capture


class RecordingEmbedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed_text(self, text: str) -> Embedding:
        self.texts.append(text)
        return await FakeTextEmbedder().embed_text(text)


class RecordingClassifier:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def classify_capture(self, text: str, *, question_version: str) -> Classification:
        self.texts.append(text)
        return Classification(
            category="shopping",
            confidence=Decimal("0.9"),
            urgency_score=0.5,
            question_version=question_version,
        )


class ScriptedClassifier:
    def __init__(self, result: Classification | Exception) -> None:
        self._result = result

    async def classify_capture(self, text: str, *, question_version: str) -> Classification:
        del text, question_version
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class ScriptedGenerator:
    def __init__(self, result: str | Exception) -> None:
        self._result = result

    async def generate_clarification(self, text: str, *, category: str) -> str:
        del text, category
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def _low_confidence_classifier() -> ScriptedClassifier:
    return ScriptedClassifier(
        Classification(
            category="shopping",
            confidence=Decimal("0.69"),
            urgency_score=0.5,
            question_version=CAPTURE_QUESTION_VERSION,
        )
    )


def _capture(
    *,
    status: str = CAPTURE_STATUS_PENDING,
    generation: int = 1,
    raw_text: str = "牛乳を買う",
    created_at: datetime | None = None,
) -> Capture:
    now = created_at or datetime.now(UTC)
    return Capture(
        id=uuid7(),
        user_id=uuid4(),
        raw_text=raw_text,
        status=status,
        idempotency_key=str(uuid4()),
        request_hash="a" * 64,
        processing_generation=generation,
        category=None,
        route=None,
        urgency=None,
        confidence=None,
        policy_version=None,
        question_version=None,
        processed_at=None,
        clarification_text=None,
        created_at=now,
        updated_at=now,
    )


def _parts(
    repository: FakeProcessCaptureRepository,
    classifier: RecordingClassifier | ScriptedClassifier | FakeCaptureClassifier | None = None,
    generator: ScriptedGenerator | FakeClarificationGenerator | None = None,
    embedder: RecordingEmbedder | FakeTextEmbedder | None = None,
    profiles: FakeProfileRepository | None = None,
    *,
    clock: Callable[[], datetime] | None = None,
    tokenize: Tokenizer | None = None,
    details: ScenarioDetails | None = None,
) -> tuple[CaptureService, CaptureAnalyzer]:
    """job と同じ部品の組(DB を使うサービスと、DB を使わない解析器)を作る。"""

    embedder = embedder or FakeTextEmbedder()
    extra: dict[str, Callable[[], datetime] | Tokenizer] = {}
    if clock is not None:
        extra["clock"] = clock
    if tokenize is not None:
        extra["tokenize"] = tokenize
    service = CaptureService(
        cast(AsyncSession, None),
        cast(CaptureRepository, repository),
        as_profile_repository(profiles or FakeProfileRepository()),
        **extra,
    )
    analyzer = CaptureAnalyzer(
        classifier=classifier or FakeCaptureClassifier(),
        generator=generator or FakeClarificationGenerator(),
        embedder=embedder,
        extractor=StubExtractor(details),
    )
    return service, analyzer


class StubExtractor:
    def __init__(self, details: ScenarioDetails | None = None) -> None:
        self._details = details or ScenarioDetails()

    async def extract(self, text: str, *, category: str) -> ScenarioDetails:
        del text, category
        return self._details


class _Pipeline:
    """job が行う claim、analyze、complete の順を、1 つにした試験用の入口。

    処理の中身(分類、確認質問、シナリオ、embedding、語の保存)の試験を、
    トランザクションを分けたあとも、そのまま使うための入口。分け方そのものの試験は、
    `claim_capture` などを直接呼ぶ。
    """

    def __init__(self, service: CaptureService, analyzer: CaptureAnalyzer) -> None:
        self.service = service
        self.analyzer = analyzer

    async def process_capture(self, capture_id: UUID, processing_generation: int) -> None:
        claimed = await self.service.claim_capture(capture_id, processing_generation)
        if claimed is None:
            return
        analysis = await self.analyzer.analyze(claimed)
        await self.service.complete_capture(claimed, analysis)

    async def mark_processing_failed(self, capture_id: UUID, processing_generation: int) -> None:
        await self.service.mark_processing_failed(capture_id, processing_generation)


def _service(
    repository: FakeProcessCaptureRepository,
    classifier: RecordingClassifier | ScriptedClassifier | FakeCaptureClassifier | None = None,
    generator: ScriptedGenerator | FakeClarificationGenerator | None = None,
    embedder: RecordingEmbedder | FakeTextEmbedder | None = None,
    profiles: FakeProfileRepository | None = None,
    *,
    clock: Callable[[], datetime] | None = None,
    tokenize: Tokenizer | None = None,
    details: ScenarioDetails | None = None,
) -> _Pipeline:
    service, analyzer = _parts(
        repository,
        classifier,
        generator,
        embedder,
        profiles,
        clock=clock,
        tokenize=tokenize,
        details=details,
    )
    return _Pipeline(service, analyzer)


@pytest.mark.asyncio
async def test_process_capture_saves_classification_when_completed() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)
    classifier = RecordingClassifier()

    await _service(repository, classifier).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.capture.category == "shopping"
    assert repository.capture.route == "shopping"
    assert repository.capture.urgency == "normal"
    assert repository.capture.confidence == Decimal("0.9")
    assert repository.capture.policy_version == CAPTURE_ROUTE_POLICY_VERSION
    assert repository.capture.question_version == CAPTURE_QUESTION_VERSION
    assert repository.capture.processed_at is not None
    assert classifier.texts == ["牛乳を買う"]
    assert repository.transitions == [
        (CAPTURE_STATUS_PENDING, CAPTURE_STATUS_PROCESSING),
    ]


@pytest.mark.asyncio
async def test_process_capture_keeps_low_confidence_category_and_clarifies_route() -> None:
    capture = _capture(raw_text="境界未満の牛乳")
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.category == "shopping"
    assert repository.capture.route == "clarify"
    assert repository.capture.confidence == Decimal("0.69")
    assert repository.capture.clarification_text == "それはいつ買いますか？"  # noqa: RUF001
    assert repository.scenario is None


@pytest.mark.asyncio
async def test_process_capture_does_not_generate_clarification_for_high_confidence() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    await _service(
        repository,
        RecordingClassifier(),
        ScriptedGenerator(AssertionError("聞き返しを作ろうとした")),
    ).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.route == "shopping"
    assert repository.capture.clarification_text is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw_text", "route", "amount"),
    [
        ("牛乳を買う", "shopping", None),
        ("明日の 9 時に起こして", "reminder", None),
        ("ランチ 1200 円", "expense", 1200),
    ],
)
async def test_process_capture_proposes_scenario_for_confirmed_routes(
    raw_text: str,
    route: str,
    amount: int | None,
) -> None:
    capture = _capture(raw_text=raw_text)
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository, details=ScenarioDetails(amount=1200)).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.capture.route == route
    assert repository.scenario is not None
    assert repository.scenario.status == CAPTURE_SCENARIO_STATUS_PROPOSED
    assert repository.scenario.title == raw_text
    assert repository.scenario.amount == amount


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw_text", "route"),
    [
        ("あとで読む記事", "note"),
        ("今日どうだった", "chat"),
    ],
)
async def test_process_capture_does_not_propose_scenario_for_note_or_chat(
    raw_text: str,
    route: str,
) -> None:
    capture = _capture(raw_text=raw_text)
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.capture.route == route
    assert repository.scenario is None


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["timeout", "rate_limit"])
async def test_process_capture_reraises_clarification_provider_error(source: str) -> None:
    assert source in {"timeout", "rate_limit"}
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    with pytest.raises(ClarificationProviderError):
        await _service(
            repository,
            _low_confidence_classifier(),
            ScriptedGenerator(ClarificationProviderError()),
        ).process_capture(capture.id, 1)

    assert repository.classifications == []
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_PROCESSING


@pytest.mark.asyncio
@pytest.mark.parametrize("output", ["", "あ" * 501])
async def test_process_capture_stores_fallback_for_invalid_clarification(output: str) -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    await _service(
        repository,
        _low_confidence_classifier(),
        ScriptedGenerator(output),
    ).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.capture.route == "clarify"
    assert repository.capture.category == "shopping"
    assert repository.capture.confidence == Decimal("0.69")
    assert repository.capture.clarification_text == CLARIFICATION_FALLBACK_TEXT


@pytest.mark.asyncio
async def test_process_capture_keeps_clarification_at_max_length() -> None:
    question = "あ" * 500
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    await _service(
        repository,
        _low_confidence_classifier(),
        ScriptedGenerator(question),
    ).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.capture.clarification_text == question


@pytest.mark.asyncio
async def test_process_capture_reraises_classification_timeout() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)
    classifier = ScriptedClassifier(ClassificationTimeoutError())

    with pytest.raises(ClassificationTimeoutError):
        await _service(repository, classifier).process_capture(capture.id, 1)

    assert repository.classifications == []
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_PROCESSING


@pytest.mark.asyncio
async def test_process_capture_completes_invalid_schema_as_clarification() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)
    classifier = ScriptedClassifier(
        Classification(
            category="unknown",
            confidence=Decimal("0.9"),
            urgency_score=0.5,
            question_version=CAPTURE_QUESTION_VERSION,
        )
    )

    await _service(repository, classifier).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.capture.category == "chat"
    assert repository.capture.route == "clarify"
    assert repository.capture.confidence == Decimal("0")
    assert repository.capture.question_version == CAPTURE_QUESTION_VERSION


@pytest.mark.asyncio
async def test_process_capture_stops_when_pending_claim_fails() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, allow_start=False)
    classifier = RecordingClassifier()

    await _service(repository, classifier).process_capture(capture.id, 1)

    assert classifier.texts == []
    assert repository.classifications == []
    assert repository.transitions == [(CAPTURE_STATUS_PENDING, CAPTURE_STATUS_PROCESSING)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("capture", "processing_generation"),
    [
        (None, 1),
        (_capture(generation=2), 1),
        (_capture(status=CAPTURE_STATUS_COMPLETED), 1),
        (_capture(status=CAPTURE_STATUS_FAILED), 1),
    ],
)
async def test_process_capture_ignores_inapplicable_job(
    capture: Capture | None, processing_generation: int
) -> None:
    repository = FakeProcessCaptureRepository(capture)
    classifier = RecordingClassifier()
    capture_id = capture.id if capture is not None else uuid7()

    await _service(repository, classifier).process_capture(capture_id, processing_generation)

    assert classifier.texts == []
    assert repository.classifications == []
    assert repository.transitions == []


@pytest.mark.asyncio
async def test_process_capture_reraises_processing_failure() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, fail_processing=True)

    with pytest.raises(RuntimeError, match="temporary processing failure"):
        await _service(repository).process_capture(capture.id, 1)

    assert repository.classifications == []
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_PROCESSING
    assert repository.transitions == [
        (CAPTURE_STATUS_PENDING, CAPTURE_STATUS_PROCESSING),
    ]


@pytest.mark.asyncio
async def test_mark_processing_failed_transitions_processing_to_failed() -> None:
    capture = _capture(status=CAPTURE_STATUS_PROCESSING)
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository).mark_processing_failed(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_FAILED
    assert (CAPTURE_STATUS_PROCESSING, CAPTURE_STATUS_FAILED) in repository.transitions


@pytest.mark.asyncio
async def test_mark_processing_failed_also_fails_a_capture_that_was_never_claimed() -> None:
    # 最後の試行で、claim の書き込み自体が失敗した場合。行は pending のまま。
    # failed にしないと、回復の対象にならず、利用者も再試行できないまま残る
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository).mark_processing_failed(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_FAILED
    assert (CAPTURE_STATUS_PENDING, CAPTURE_STATUS_FAILED) in repository.transitions


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [CAPTURE_STATUS_PENDING, CAPTURE_STATUS_PROCESSING])
async def test_mark_processing_failed_does_not_overwrite_newer_generation(status: str) -> None:
    capture = _capture(status=status, generation=2)
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository).mark_processing_failed(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == status


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [CAPTURE_STATUS_COMPLETED, CAPTURE_STATUS_FAILED])
async def test_mark_processing_failed_does_not_touch_a_finished_capture(status: str) -> None:
    capture = _capture(status=status)
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository).mark_processing_failed(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == status


# --- トランザクションを分けたあとの、claim、analyze、complete、release ---


def _input(**overrides: object) -> CaptureProcessingInput:
    values: dict[str, object] = {
        "capture_id": uuid7(),
        "user_id": uuid4(),
        "raw_text": "牛乳を買う",
        "processing_generation": 1,
        "timezone": "Asia/Tokyo",
        "has_same_content_embedding": False,
        "created_at": NOW,
    }
    values.update(overrides)
    return CaptureProcessingInput(**values)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_claim_capture_moves_pending_to_processing_and_returns_the_input() -> None:
    capture = _capture(raw_text="牛乳を買う")
    repository = FakeProcessCaptureRepository(capture, has_embedding=True)
    profiles = FakeProfileRepository("America/New_York")
    service, _ = _parts(repository, profiles=profiles)

    claimed = await service.claim_capture(capture.id, 1)

    assert claimed == CaptureProcessingInput(
        capture_id=capture.id,
        user_id=capture.user_id,
        raw_text="牛乳を買う",
        processing_generation=1,
        timezone="America/New_York",
        has_same_content_embedding=True,
        created_at=capture.created_at,
    )
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_PROCESSING
    assert repository.transitions == [(CAPTURE_STATUS_PENDING, CAPTURE_STATUS_PROCESSING)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "capture",
    [
        None,
        _capture(generation=2),
        _capture(status=CAPTURE_STATUS_PROCESSING),
        _capture(status=CAPTURE_STATUS_COMPLETED),
        _capture(status=CAPTURE_STATUS_FAILED),
    ],
)
async def test_claim_capture_returns_none_when_the_job_does_not_apply(
    capture: Capture | None,
) -> None:
    repository = FakeProcessCaptureRepository(capture)
    capture_id = capture.id if capture is not None else uuid7()
    service, _ = _parts(repository)

    assert await service.claim_capture(capture_id, 1) is None


@pytest.mark.asyncio
async def test_claim_capture_resumes_a_capture_on_hold() -> None:
    # 翌月の job が、止めていた記録を引き受ける
    capture = _capture(status=CAPTURE_STATUS_ON_HOLD, generation=2)
    repository = FakeProcessCaptureRepository(capture)
    service, _ = _parts(repository)

    claimed = await service.claim_capture(capture.id, 2)

    assert claimed is not None
    assert repository.transitions == [(CAPTURE_STATUS_ON_HOLD, CAPTURE_STATUS_PROCESSING)]


@pytest.mark.asyncio
async def test_hold_capture_holds_the_claimed_generation_until_the_given_time() -> None:
    repository = FakeProcessCaptureRepository(_capture())
    service, _ = _parts(repository)
    claimed = _input(processing_generation=3)

    await service.hold_capture(claimed, until=NOW)

    assert repository.holds == [
        {"capture_id": claimed.capture_id, "processing_generation": 3, "until": NOW}
    ]


@pytest.mark.asyncio
async def test_claim_capture_reads_nothing_more_when_the_claim_is_lost() -> None:
    # 重複した job は、claim に負けたら、AI の入力を読まずに戻る
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, allow_start=False)
    profiles = FakeProfileRepository()
    service, _ = _parts(repository, profiles=profiles)

    assert await service.claim_capture(capture.id, 1) is None

    assert profiles.lookups == []
    assert repository.embedding_lookups == []
    assert repository.conversation_lookups == []


@pytest.mark.asyncio
async def test_claim_capture_puts_the_conversation_in_the_input_in_order() -> None:
    capture = _capture(raw_text="牛乳")
    turns = [
        ConversationTurn(role=CAPTURE_MESSAGE_ROLE_ASSISTANT, body="買いますか。", created_at=NOW),
        ConversationTurn(role=CAPTURE_MESSAGE_ROLE_USER, body="買い物に入れて", created_at=NOW),
    ]
    repository = FakeProcessCaptureRepository(capture, conversation=turns)
    service, _ = _parts(repository)

    claimed = await service.claim_capture(capture.id, 1)

    assert claimed is not None
    assert claimed.conversation == tuple(turns)
    assert claimed.raw_text == "牛乳"
    assert repository.conversation_lookups == [capture.id]


def test_the_analyzer_does_not_depend_on_the_database() -> None:
    # AI の呼び出しの間に、DB を使えないことを、作りで保証する(リポジトリも session も受け取らない)
    parameters = set(inspect.signature(CaptureAnalyzer.__init__).parameters)

    assert not parameters & {"session", "repository", "profiles"}
    assert {"classifier", "generator", "embedder", "extractor"} <= parameters


@pytest.mark.asyncio
async def test_the_analyzer_returns_the_analysis_for_the_input() -> None:
    analyzer = CaptureAnalyzer(
        classifier=RecordingClassifier(),
        generator=FakeClarificationGenerator(),
        embedder=FakeTextEmbedder(),
        extractor=StubExtractor(_TOMORROW_AT_NINE),
    )

    analysis = await analyzer.analyze(_input())

    assert isinstance(analysis, CaptureAnalysis)
    assert analysis.category == "shopping"
    assert analysis.route == "shopping"
    assert analysis.confidence == Decimal("0.9")
    assert analysis.embedding is not None
    assert analysis.embedding.vector == one_hot(0)


@pytest.mark.asyncio
async def test_the_analyzer_skips_the_embedding_when_the_content_already_has_one() -> None:
    embedder = RecordingEmbedder()
    analyzer = CaptureAnalyzer(
        classifier=RecordingClassifier(),
        generator=FakeClarificationGenerator(),
        embedder=embedder,
        extractor=StubExtractor(),
    )

    analysis = await analyzer.analyze(_input(has_same_content_embedding=True))

    assert analysis.embedding is None
    assert embedder.texts == []


@pytest.mark.asyncio
async def test_the_analyzer_uses_the_timezone_of_the_input_for_a_reminder() -> None:
    analyzer = CaptureAnalyzer(
        classifier=FakeCaptureClassifier(),
        generator=FakeClarificationGenerator(),
        embedder=FakeTextEmbedder(),
        extractor=StubExtractor(_TOMORROW_AT_NINE),
    )

    analysis = await analyzer.analyze(
        _input(raw_text="明日の 9 時に起こして", timezone="Asia/Tokyo")
    )

    assert analysis.route == "reminder"
    assert analysis.scenario is not None
    assert analysis.scenario.due_at == datetime(2026, 11, 11, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_complete_capture_saves_the_result_and_reports_success() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)
    service, analyzer = _parts(repository, tokenize=tokenize_text)
    claimed = await service.claim_capture(capture.id, 1)
    assert claimed is not None
    analysis = await analyzer.analyze(claimed)

    completed = await service.complete_capture(claimed, analysis)

    assert completed is True
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert len(repository.saved_terms) == 1


@pytest.mark.asyncio
async def test_complete_capture_reports_failure_and_saves_nothing_when_the_result_is_stale() -> (
    None
):
    # 遅れて動いた job が、回復で世代が進んだあとに、結果を書こうとした場合
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, lose_completion=True)
    service, analyzer = _parts(repository, tokenize=tokenize_text)
    claimed = await service.claim_capture(capture.id, 1)
    assert claimed is not None
    analysis = await analyzer.analyze(claimed)

    completed = await service.complete_capture(claimed, analysis)

    assert completed is False
    assert repository.saved_terms == []


@pytest.mark.asyncio
async def test_release_for_retry_moves_processing_back_to_pending_in_the_same_generation() -> None:
    capture = _capture(status=CAPTURE_STATUS_PROCESSING, generation=3)
    repository = FakeProcessCaptureRepository(capture)
    service, _ = _parts(repository)

    await service.release_for_retry(capture.id, 3)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_PENDING
    assert repository.capture.processing_generation == 3
    assert repository.transitions[-1] == (CAPTURE_STATUS_PROCESSING, CAPTURE_STATUS_PENDING)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "generation"),
    [
        (CAPTURE_STATUS_PROCESSING, 2),
        (CAPTURE_STATUS_COMPLETED, 1),
        (CAPTURE_STATUS_FAILED, 1),
    ],
)
async def test_release_for_retry_does_not_touch_a_row_it_does_not_own(
    status: str, generation: int
) -> None:
    capture = _capture(status=status, generation=generation)
    repository = FakeProcessCaptureRepository(capture)
    service, _ = _parts(repository)

    await service.release_for_retry(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == status
    assert repository.capture.processing_generation == generation


def _proposal() -> ScenarioProposal:
    proposal = propose_capture_scenario(
        route="reminder",
        raw_text="明日の 9 時に起こして",
        details=_TOMORROW_AT_NINE,
        written_at=NOW,
        timezone="Asia/Tokyo",
    )
    assert proposal is not None
    return proposal


async def _complete(
    repository: FakeProcessCaptureRepository,
    capture: Capture,
    *,
    processing_generation: int = 1,
    scenario: ScenarioProposal | None,
) -> Capture | None:
    return await repository.complete_capture_classification(
        capture_id=capture.id,
        processing_generation=processing_generation,
        category="reminder",
        route="reminder",
        urgency="normal",
        confidence=Decimal("0.9"),
        policy_version=CAPTURE_ROUTE_POLICY_VERSION,
        question_version=CAPTURE_QUESTION_VERSION,
        clarification_text=None,
        scenario=scenario,
    )


@pytest.mark.asyncio
async def test_complete_capture_stores_proposed_scenario_for_same_generation() -> None:
    capture = _capture(status=CAPTURE_STATUS_PROCESSING)
    repository = FakeProcessCaptureRepository(capture)
    proposal = _proposal()

    completed = await _complete(repository, capture, scenario=proposal)

    assert completed is not None
    scenario = repository.scenario
    assert scenario is not None
    assert scenario == proposal
    assert scenario.status == CAPTURE_SCENARIO_STATUS_PROPOSED
    assert scenario.policy_version == CAPTURE_SCENARIO_POLICY_VERSION


@pytest.mark.asyncio
async def test_complete_capture_does_not_store_scenario_for_other_generation() -> None:
    capture = _capture(status=CAPTURE_STATUS_PROCESSING)
    repository = FakeProcessCaptureRepository(capture)

    completed = await _complete(repository, capture, processing_generation=2, scenario=_proposal())

    assert completed is None
    assert repository.scenario is None
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_PROCESSING


@pytest.mark.asyncio
async def test_complete_capture_without_scenario_leaves_it_empty() -> None:
    capture = _capture(status=CAPTURE_STATUS_PROCESSING)
    repository = FakeProcessCaptureRepository(capture)

    completed = await _complete(repository, capture, scenario=None)

    assert completed is not None
    assert repository.scenario is None
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED


@pytest.mark.asyncio
async def test_process_capture_embeds_the_text_once_when_completed() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)
    embedder = RecordingEmbedder()

    await _service(repository, embedder=embedder).process_capture(capture.id, 1)

    assert embedder.texts == ["牛乳を買う"]
    assert repository.embedding_lookups == [(capture.id, "牛乳を買う")]
    assert repository.embedding is not None
    assert repository.embedding.vector == one_hot(0)
    assert repository.embedding.model == CAPTURE_EMBED_FAKE_MODEL
    assert repository.embedding.dimensions == CAPTURE_EMBED_DIMENSIONS
    assert repository.embedding.version == CAPTURE_EMBED_VERSION


@pytest.mark.asyncio
async def test_process_capture_does_not_embed_the_same_content_again() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, has_embedding=True)
    embedder = RecordingEmbedder()

    await _service(repository, embedder=embedder).process_capture(capture.id, 1)

    assert embedder.texts == []
    assert repository.embedding is None
    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED


@pytest.mark.asyncio
async def test_process_capture_does_not_embed_blank_text() -> None:
    capture = _capture(raw_text="   ")
    repository = FakeProcessCaptureRepository(capture)
    embedder = RecordingEmbedder()

    await _service(repository, embedder=embedder).process_capture(capture.id, 1)

    assert embedder.texts == []
    assert repository.embedding is None


@pytest.mark.asyncio
async def test_reminder_saves_due_at_and_urgency_score() -> None:
    capture = _capture(raw_text="明日の 9 時に起こして", created_at=NOW)
    repository = FakeProcessCaptureRepository(capture)
    profiles = FakeProfileRepository("Asia/Tokyo")

    await _service(repository, profiles=profiles, details=_TOMORROW_AT_NINE).process_capture(
        capture.id, 1
    )

    assert repository.capture is not None
    assert repository.capture.route == "reminder"
    assert profiles.lookups == [capture.user_id]
    assert repository.urgency_scores == [Decimal("0.50")]
    assert repository.scenario is not None
    assert repository.scenario.due_at == datetime(2026, 11, 11, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_non_reminder_reads_the_timezone_once_at_claim_and_does_not_use_it() -> None:
    # タイムゾーンは、AI の処理の前(claim)に、常に 1 回読む。AI の処理は、DB を使わないため
    capture = _capture(raw_text="牛乳を買う")
    repository = FakeProcessCaptureRepository(capture)
    profiles = FakeProfileRepository()

    await _service(repository, profiles=profiles, clock=lambda: NOW).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.route == "shopping"
    assert profiles.lookups == [capture.user_id]
    assert repository.scenario is not None
    assert repository.scenario.due_at is None


@pytest.mark.asyncio
async def test_out_of_range_urgency_score_is_saved_as_null() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)
    classifier = ScriptedClassifier(
        Classification(
            category="shopping",
            confidence=Decimal("0.9"),
            urgency_score=1.5,
            question_version=CAPTURE_QUESTION_VERSION,
        )
    )

    await _service(repository, classifier).process_capture(capture.id, 1)

    assert repository.capture is not None
    assert repository.capture.status == CAPTURE_STATUS_COMPLETED
    assert repository.urgency_scores == [None]


@pytest.mark.asyncio
async def test_process_capture_saves_the_terms_after_completing() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository, tokenize=tokenize_text).process_capture(capture.id, 1)

    assert repository.saved_terms == [
        {
            "user_id": capture.user_id,
            "capture_id": capture.id,
            "tokenizer_version": CAPTURE_TERMS_TOKENIZER_VERSION,
            "term_counts": {"牛乳": 1, "を": 1, "買": 1, "う": 1},
            # 語の表は、完了した行だけを数える。完了の前に書くと、完了できなかった行が N に入る
            "status_at_call": CAPTURE_STATUS_COMPLETED,
        }
    ]


@pytest.mark.asyncio
async def test_process_capture_saves_the_terms_with_the_given_tokenizer() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository, tokenize=str.split).process_capture(capture.id, 1)

    assert repository.saved_terms[0]["term_counts"] == {"牛乳を買う": 1}


@pytest.mark.asyncio
async def test_process_capture_saves_the_terms_even_when_the_embedding_exists() -> None:
    # embedding は、同じ本文なら作り直さない。語は、それと無関係に、毎回確かめて書く
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, has_embedding=True)

    await _service(repository, tokenize=tokenize_text).process_capture(capture.id, 1)

    assert repository.embedding is None
    assert len(repository.saved_terms) == 1


@pytest.mark.asyncio
async def test_process_capture_saves_an_empty_term_set_for_a_text_without_terms() -> None:
    # 記号だけの本文も、完了した行。語の表に行が無いと、idf の分母 N から落ちてしまう
    capture = _capture(raw_text="!!!")
    repository = FakeProcessCaptureRepository(capture)

    await _service(repository, tokenize=tokenize_text).process_capture(capture.id, 1)

    assert [saved["term_counts"] for saved in repository.saved_terms] == [{}]


@pytest.mark.asyncio
async def test_process_capture_does_not_save_the_terms_when_the_completion_is_lost() -> None:
    # 完了が採用されなかった行(世代が進んだなど)は、まだ完了していない。その行の語を書くと、
    # 完了していない行が、idf の分母 N に入ってしまう
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, lose_completion=True)

    await _service(repository, tokenize=tokenize_text).process_capture(capture.id, 1)

    assert repository.saved_terms == []


@pytest.mark.asyncio
async def test_process_capture_does_not_save_the_terms_when_completing_fails() -> None:
    capture = _capture()
    repository = FakeProcessCaptureRepository(capture, fail_processing=True)

    with pytest.raises(RuntimeError, match="temporary processing failure"):
        await _service(repository, tokenize=tokenize_text).process_capture(capture.id, 1)

    assert repository.saved_terms == []
