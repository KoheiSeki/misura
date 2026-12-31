"""AI の使用量が、処理の成否と別に DB に残ることを、本物の DB で確かめる。"""

from collections.abc import AsyncGenerator
from importlib import import_module
from uuid import UUID, uuid4, uuid7

import pytest
from arq import Retry
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker

from misura.ai.classification import Classification, ClassificationTimeoutError
from misura.ai.fake_clarification import FakeClarificationGenerator
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.fake_scenario_details import FakeScenarioDetailsExtractor
from misura.ai.usage import AiCall, AiCallRecorder
from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.modules.captures.repository import CaptureRepository
from misura.modules.usage.recorder import DbAiCallRecorder

job_module = import_module("misura.jobs.process_capture_job")

_CALL = AiCall(
    operation="classify", model="test", outcome="succeeded", input_tokens=120, output_tokens=12
)


@pytest.fixture
async def capture_row() -> AsyncGenerator[tuple[UUID, UUID]]:
    """commit 済みの、pending の Capture を 1 件作り、試験のあとで利用者ごと消す。"""

    if not get_settings().database_url:
        pytest.skip("MISURA_DATABASE_URL is not configured")
    user_id, capture_id = uuid4(), uuid7()
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    try:
        async with factory() as session:
            await session.execute(text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user_id})
            await CaptureRepository(session).create_capture(
                user_id,
                capture_id=capture_id,
                raw_text="牛乳を買う",
                idempotency_key=str(uuid4()),
                request_hash="a" * 64,
                outbox_id=uuid7(),
            )
            await session.commit()
    except OperationalError:
        await dispose_engine()
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")
    try:
        yield user_id, capture_id
    finally:
        async with factory() as session:
            for statement in (
                "DELETE FROM app.outbox_events WHERE user_id = :id",
                "DELETE FROM app.captures WHERE user_id = :id",
                "DELETE FROM auth.users WHERE id = :id",
            ):
                await session.execute(text(statement), {"id": user_id})
            await session.commit()
        await dispose_engine()


async def _events(user_id: UUID) -> list[tuple[object, ...]]:
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        rows = await session.execute(
            text(
                "SELECT capture_id, processing_generation, operation, model, outcome, "
                "input_tokens, output_tokens, request_id, trace_id "
                "FROM app.ai_usage_events WHERE user_id = :id ORDER BY created_at"
            ),
            {"id": user_id},
        )
        return [tuple(row) for row in rows]


@pytest.mark.integration
async def test_the_call_stays_recorded_when_the_job_fails(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    user_id, capture_id = capture_row

    class _FailingClassifier:
        def __init__(self, recorder: AiCallRecorder) -> None:
            self._recorder = recorder

        async def classify_capture(self, text: str, *, question_version: str) -> Classification:
            del text, question_version
            await self._recorder.record(_CALL)
            raise ClassificationTimeoutError()

    monkeypatch.setattr(job_module, "build_capture_classifier", _FailingClassifier)
    for name, part in {
        "build_clarification_generator": FakeClarificationGenerator(),
        "build_scenario_details_extractor": FakeScenarioDetailsExtractor(),
        "build_text_embedder": FakeTextEmbedder(),
    }.items():
        monkeypatch.setattr(job_module, name, lambda *_args, _part=part, **_kwargs: _part)
    trace_id = "b" * 32

    with pytest.raises(Retry):
        await job_module.process_capture_job(
            {"job_try": 1}, capture_id, 1, request_id="request-1", trace_id=trace_id
        )

    assert await _events(user_id) == [
        (capture_id, 1, "classify", "test", "succeeded", 120, 12, "request-1", trace_id)
    ]


@pytest.mark.integration
async def test_the_usage_stays_after_the_capture_is_deleted(
    capture_row: tuple[UUID, UUID],
) -> None:
    user_id, capture_id = capture_row
    await DbAiCallRecorder(user_id, capture_id=capture_id, processing_generation=1).record(_CALL)

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        await session.execute(text("DELETE FROM app.captures WHERE id = :id"), {"id": capture_id})
        await session.commit()

    (event,) = await _events(user_id)
    assert event[:3] == (None, 1, "classify")


@pytest.mark.integration
async def test_a_failure_to_save_the_usage_does_not_stop_the_caller(
    capture_row: tuple[UUID, UUID],
) -> None:
    user_id, _ = capture_row
    unknown_user = uuid4()

    await DbAiCallRecorder(unknown_user).record(_CALL)

    assert await _events(unknown_user) == []
    # 失敗のあとも、次の記録は書ける
    await DbAiCallRecorder(user_id).record(_CALL)
    assert len(await _events(user_id)) == 1
