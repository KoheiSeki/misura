"""capture の処理が、短いトランザクションに分かれていることを、本物の DB で確かめる。

job(`process_capture_job`)を、本物の `session_scope()` と DB で動かし、AI の部品だけを、
状況を観察する偽物に替える。データは commit して残すので、試験の最後に、行を消す。
"""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib import import_module
from uuid import UUID, uuid4, uuid7

import pytest
from arq import Retry
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker

from misura.ai.classification import Classification
from misura.ai.fake_clarification import FakeClarificationGenerator
from misura.ai.fake_embedder import FakeTextEmbedder
from misura.ai.fake_scenario_details import FakeScenarioDetailsExtractor
from misura.core.config import get_settings
from misura.db.engine import dispose_engine, get_engine
from misura.jobs.recover_stalled_work import STALLED_AFTER, recover_stalled_work
from misura.modules.captures.constants import (
    CAPTURE_PROCESSING_REQUESTED,
    CAPTURE_STATUS_COMPLETED,
    CAPTURE_STATUS_ON_HOLD,
    CAPTURE_STATUS_PENDING,
    CAPTURE_STATUS_PROCESSING,
)
from misura.modules.captures.repository import CaptureRepository
from misura.modules.outbox.repository import OutboxRepository

job_module = import_module("misura.jobs.process_capture_job")


class WorkerDied(BaseException):
    """worker が、AI の呼び出しの最中に、突然いなくなったことを表す。

    `Exception` ではないので、job の失敗の処理(release や retry)には、捕まらない。
    プロセスが落ちて、何も後始末をしない状況の代わり。
    """


class ObservingClassifier:
    """分類の呼び出しの最中に、DB の状況を観察して、決まった結果を返す分類器。"""

    def __init__(self, observe=None, *, die: bool = False) -> None:
        self._observe = observe
        self._die = die
        self.observations: list[object] = []

    async def classify_capture(self, text: str, *, question_version: str) -> Classification:
        if self._observe is not None:
            self.observations.append(await self._observe())
        if self._die:
            raise WorkerDied
        return Classification(
            category="shopping",
            confidence=Decimal("0.9"),
            urgency_score=0.5,
            question_version=question_version,
        )


@pytest.fixture
async def capture_row() -> AsyncGenerator[tuple[UUID, UUID]]:
    """commit 済みの、pending の Capture を 1 件作り、試験のあとで消す。"""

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
            await session.execute(
                text("DELETE FROM app.outbox_events WHERE aggregate_id = :id"), {"id": capture_id}
            )
            await session.execute(
                text("DELETE FROM app.captures WHERE id = :id"), {"id": capture_id}
            )
            await session.execute(text("DELETE FROM auth.users WHERE id = :id"), {"id": user_id})
            await session.commit()
        await dispose_engine()


async def _status(capture_id: UUID) -> tuple[str, int]:
    """別の接続から、今の状態と世代を読む(commit 済みの値だけが見える)。"""

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        row = (
            await session.execute(
                text("SELECT status, processing_generation FROM app.captures WHERE id = :id"),
                {"id": capture_id},
            )
        ).one()
        return row[0], row[1]


async def _age(capture_id: UUID) -> None:
    """止まってから、回復の基準(`STALLED_AFTER`)より長くたった状態にする。"""

    minutes = int(STALLED_AFTER / timedelta(minutes=1)) + 1
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        # 行ロックを握る job があると、待ち続けずに、失敗させる(今の実装では、ここで待つ)
        await session.execute(text("SET LOCAL lock_timeout = '2s'"))
        await session.execute(
            text(
                "UPDATE app.captures "
                "SET updated_at = now() - make_interval(mins => :m) WHERE id = :id"
            ),
            {"m": minutes, "id": capture_id},
        )
        await session.commit()


def _use(monkeypatch: pytest.MonkeyPatch, classifier: ObservingClassifier) -> None:
    replacements = {
        "build_capture_classifier": classifier,
        "build_clarification_generator": FakeClarificationGenerator(),
        "build_scenario_details_extractor": FakeScenarioDetailsExtractor(),
        "build_text_embedder": FakeTextEmbedder(),
    }
    for name, replacement in replacements.items():
        # 記録係は受け取るだけで使わない
        monkeypatch.setattr(job_module, name, lambda *_args, _part=replacement, **_kwargs: _part)


@pytest.mark.integration
async def test_a_capture_is_visible_as_processing_while_the_classifier_runs(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    _, capture_id = capture_row
    classifier = ObservingClassifier(lambda: _status(capture_id))
    _use(monkeypatch, classifier)

    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)

    # 分類の最中に、別の接続から processing が見える(claim は、AI の前に commit 済み)
    assert classifier.observations == [(CAPTURE_STATUS_PROCESSING, 1)]
    assert await _status(capture_id) == (CAPTURE_STATUS_COMPLETED, 1)


@pytest.mark.integration
async def test_no_database_connection_is_held_while_the_ai_call_runs(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    _, capture_id = capture_row

    async def borrowed_connections() -> int:
        return get_engine().pool.checkedout()  # type: ignore[attr-defined]

    classifier = ObservingClassifier(borrowed_connections)
    _use(monkeypatch, classifier)

    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)

    assert classifier.observations == [0]


@pytest.mark.integration
async def test_a_worker_that_dies_during_the_ai_call_leaves_the_capture_processing(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    _, capture_id = capture_row
    _use(monkeypatch, ObservingClassifier(die=True))

    with pytest.raises(WorkerDied):
        await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)

    # 落ちても、claim は commit 済み。processing が、他から見える(回復が拾える)
    assert await _status(capture_id) == (CAPTURE_STATUS_PROCESSING, 1)


@pytest.mark.integration
async def test_recover_stalled_work_requeues_a_capture_left_processing_by_a_dead_worker(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    _, capture_id = capture_row
    _use(monkeypatch, ObservingClassifier(die=True))
    with pytest.raises(WorkerDied):
        await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)
    await _age(capture_id)

    await recover_stalled_work({})

    assert await _status(capture_id) == (CAPTURE_STATUS_PENDING, 2)
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        generations = (
            (
                await session.execute(
                    text(
                        "SELECT processing_generation FROM app.outbox_events "
                        "WHERE aggregate_id = :id AND event_type = :type "
                        "ORDER BY processing_generation"
                    ),
                    {"id": capture_id, "type": CAPTURE_PROCESSING_REQUESTED},
                )
            )
            .scalars()
            .all()
        )
    # 作ったときの世代 1 の予約と、回復が足した世代 2 の予約
    assert list(generations) == [1, 2]


@pytest.mark.integration
async def test_the_requeued_capture_is_processed_by_the_next_job(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    # Redis が空になって、元の job が失われた筋書き。回復が足した予約の job だけが、処理を進める
    _, capture_id = capture_row
    _use(monkeypatch, ObservingClassifier(die=True))
    with pytest.raises(WorkerDied):
        await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)
    await _age(capture_id)
    await recover_stalled_work({})
    _use(monkeypatch, ObservingClassifier())

    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=2)

    assert await _status(capture_id) == (CAPTURE_STATUS_COMPLETED, 2)


@pytest.mark.integration
async def test_a_stale_job_does_not_overwrite_a_newer_generation(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    # 遅れて動いていた job の AI の呼び出しの最中に、回復が世代を進めた場合
    _, capture_id = capture_row

    async def recover_during_the_ai_call() -> None:
        await _age(capture_id)
        await recover_stalled_work({})

    classifier = ObservingClassifier(recover_during_the_ai_call)
    _use(monkeypatch, classifier)

    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)

    # 古い世代の結果は捨てられ、行は、回復が戻した pending(世代 2)のまま
    assert await _status(capture_id) == (CAPTURE_STATUS_PENDING, 2)


@pytest.mark.integration
async def test_a_failed_attempt_leaves_the_capture_pending_for_the_retry(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    _, capture_id = capture_row

    class FailingClassifier(ObservingClassifier):
        async def classify_capture(self, text: str, *, question_version: str) -> Classification:
            raise RuntimeError("provider failed")

    _use(monkeypatch, FailingClassifier())
    monkeypatch.setattr(job_module, "retry_delay", lambda attempt: 0.0)

    with pytest.raises(Retry):
        await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)

    # release で、同じ世代の pending に戻っている。arq の再試行が、また claim できる
    assert await _status(capture_id) == (CAPTURE_STATUS_PENDING, 1)
    _use(monkeypatch, ObservingClassifier())
    await job_module.process_capture_job({"job_try": 2}, capture_id, processing_generation=1)
    assert await _status(capture_id) == (CAPTURE_STATUS_COMPLETED, 1)


async def _use_up_the_month(user_id: UUID) -> None:
    """今月の上限ちょうどまで、AI を呼んだことにする。"""

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO app.ai_usage_events "
                "(id, user_id, operation, model, outcome, trace_id) "
                "SELECT gen_random_uuid(), :user_id, 'classify', 'test', 'succeeded', :trace_id "
                "FROM generate_series(1, :count)"
            ),
            {
                "user_id": user_id,
                "trace_id": "a" * 32,
                "count": get_settings().ai_monthly_call_limit,
            },
        )
        await session.commit()


async def _start_a_new_month(user_id: UUID) -> None:
    """使用量を先々月に移して、今月はまだ 1 回も呼んでいない状態にする。"""

    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        await session.execute(
            text(
                "UPDATE app.ai_usage_events SET created_at = created_at - interval '2 months' "
                "WHERE user_id = :user_id"
            ),
            {"user_id": user_id},
        )
        await session.commit()


@pytest.mark.integration
async def test_a_capture_is_put_on_hold_until_the_next_month_at_the_limit(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    user_id, capture_id = capture_row
    await _use_up_the_month(user_id)
    classifier = ObservingClassifier(lambda: _status(capture_id))
    _use(monkeypatch, classifier)

    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)

    assert classifier.observations == []
    assert await _status(capture_id) == (CAPTURE_STATUS_ON_HOLD, 2)
    factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with factory() as session:
        available_at, next_month = (
            await session.execute(
                text(
                    "SELECT o.available_at, "
                    "(date_trunc('month', now() AT TIME ZONE p.timezone) + interval '1 month') "
                    "AT TIME ZONE p.timezone "
                    "FROM app.outbox_events o JOIN app.profiles p USING (user_id) "
                    "WHERE o.aggregate_id = :id AND o.processing_generation = 2"
                ),
                {"id": capture_id},
            )
        ).one()
        deliverable = await OutboxRepository(session).list_pending_outbox_events(limit=1000)
    assert available_at == next_month
    assert available_at > datetime.now(UTC)
    # relay は、翌月まで、この予約を拾わない
    assert (capture_id, 2) not in [
        (event.aggregate_id, event.processing_generation) for event in deliverable
    ]


@pytest.mark.integration
async def test_a_capture_on_hold_is_processed_by_the_job_of_the_next_month(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    user_id, capture_id = capture_row
    await _use_up_the_month(user_id)
    _use(monkeypatch, ObservingClassifier())
    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)
    await _start_a_new_month(user_id)

    # 止める前の世代の job が重複して届いても、何もしない
    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)
    assert await _status(capture_id) == (CAPTURE_STATUS_ON_HOLD, 2)

    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=2)
    assert await _status(capture_id) == (CAPTURE_STATUS_COMPLETED, 2)


@pytest.mark.integration
async def test_recover_stalled_work_leaves_a_capture_on_hold(
    monkeypatch: pytest.MonkeyPatch, capture_row: tuple[UUID, UUID]
) -> None:
    # 回復が動かすと、翌月を待たずに AI を呼ぶ
    user_id, capture_id = capture_row
    await _use_up_the_month(user_id)
    _use(monkeypatch, ObservingClassifier())
    await job_module.process_capture_job({"job_try": 1}, capture_id, processing_generation=1)
    await _age(capture_id)

    await recover_stalled_work({})

    assert await _status(capture_id) == (CAPTURE_STATUS_ON_HOLD, 2)
